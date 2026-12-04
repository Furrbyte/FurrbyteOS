pub mod archive;
pub mod db;
pub mod error;
pub mod metadata;
pub mod path;
pub mod planner;
pub mod progress;
pub mod repo;
pub mod triggers;
pub mod tx;
pub mod version;

pub use archive::{
    generate_ed25519_keypair, load_key_file, pack_package, sha256_bytes, sha256_file,
    verify_package, DevKeyFile, PackReport, VerifiedPackage, VerifyOptions,
};
pub use db::{
    get_package, get_package_files, init_root, list_packages, open_db, InstalledPackage, RepoLock,
    RootLock,
};
pub use error::{FurError, FurResult};
pub use metadata::{
    ArchiveLimits, FileEntry, FileEntryType, FurInfo, FurSignature, FUR_SCHEMA_VERSION,
};
pub use tx::{
    install_packages, recover_root, remove_packages, upgrade_packages, verify_installed,
    PackageOpSummary, RecoverReport, TxOptions, VerifyInstalledReport,
};
pub use version::{compare_upstream, DependencySpec, FurVersion};

#[cfg(test)]
mod integration_tests {
    use super::*;
    use std::fs;
    use std::path::Path;
    use tempfile::TempDir;

    fn sample_info(name: &str, version: &str, release: u64) -> FurInfo {
        FurInfo {
            schema_version: FUR_SCHEMA_VERSION,
            name: name.to_string(),
            version: version.to_string(),
            release,
            architecture: "x86_64".to_string(),
            description: format!("Test package {name}"),
            license: "GPL-3.0-or-later".to_string(),
            upstream_url: "https://example.org".to_string(),
            build_source_id: name.to_string(),
            build_epoch: 1744156800,
            dependencies: Vec::new(),
            conflicts: Vec::new(),
            provides: Vec::new(),
            replaces: Vec::new(),
            config_files: Vec::new(),
            triggers: Vec::new(),
        }
    }

    fn write_file_with_mode(path: &Path, content: &[u8], mode: u32) {
        if let Some(p) = path.parent() {
            fs::create_dir_all(p).unwrap();
        }
        fs::write(path, content).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(path, fs::Permissions::from_mode(mode)).unwrap();
        }
        #[cfg(not(unix))]
        {
            let _ = mode;
        }
    }

    #[test]
    fn full_m30_pack_sign_verify_install_check_remove_and_repro() {
        let tmp = TempDir::new().unwrap();
        let staging = tmp.path().join("staging");
        write_file_with_mode(&staging.join("usr/bin/hello"), b"#!/bin/sh\necho hi\n", 0o755);
        write_file_with_mode(&staging.join("usr/share/doc/hello/README"), b"hello world\n", 0o644);
        #[cfg(unix)]
        std::os::unix::fs::symlink("hello", staging.join("usr/bin/hi")).unwrap();

        let priv_key_path = tmp.path().join("dev.key");
        let pub_key_path = tmp.path().join("dev.pub");
        let _kid = generate_ed25519_keypair(&priv_key_path, &pub_key_path).unwrap();
        let sk = load_key_file(&priv_key_path).unwrap();
        let pk = load_key_file(&pub_key_path).unwrap();

        let info = sample_info("hello", "1.0", 1);
        let fur_a = tmp.path().join("hello-a.fur");
        let fur_b = tmp.path().join("hello-b.fur");

        let rep_a = pack_package(&staging, &info, &fur_a, Some(&sk), ArchiveLimits::default()).unwrap();
        let rep_b = pack_package(&staging, &info, &fur_b, Some(&sk), ArchiveLimits::default()).unwrap();
        // Deterministic bit-for-bit identical archives
        assert_eq!(rep_a.archive_sha256, rep_b.archive_sha256);

        // Unsigned mode fails if neither key nor allow_unsigned provided
        assert!(verify_package(&fur_a, &VerifyOptions::default(), ArchiveLimits::default()).is_err());

        // Signed verification passes with right key
        let vopts = VerifyOptions {
            allow_unsigned: false,
            verifying_key_hex: Some(pk.key_hex.clone()),
            allow_privileged_bits: false,
        };
        let verified = verify_package(&fur_a, &vopts, ArchiveLimits::default()).unwrap();
        assert_eq!(verified.info.name, "hello");

        // Tampered archive fails closed
        let mut corrupt_bytes = fs::read(&fur_a).unwrap();
        let last = corrupt_bytes.len() - 5;
        corrupt_bytes[last] ^= 0xFF;
        let bad_fur = tmp.path().join("corrupt.fur");
        fs::write(&bad_fur, corrupt_bytes).unwrap();
        assert!(verify_package(&bad_fur, &vopts, ArchiveLimits::default()).is_err());

        // Init root, install, verify-installed, detect modified file on remove, then remove cleanly
        let root = tmp.path().join("root");
        init_root(&root, false).unwrap();

        let tx_opts = TxOptions {
            verifying_key_hex: Some(pk.key_hex.clone()),
            ..Default::default()
        };
        let res = install_packages(&root, &[fur_a.clone()], &tx_opts, ArchiveLimits::default()).unwrap();
        assert_eq!(res.len(), 1);
        assert!(root.join("usr/bin/hello").is_file());

        let vrep = verify_installed(&root, Some("hello"), false).unwrap();
        assert!(vrep.passed, "unexpected issues: {:?}", vrep.issues);

        // Modify installed file -> verify_installed catches it & remove refuses by default
        fs::write(root.join("usr/share/doc/hello/README"), b"edited by user\n").unwrap();
        let vrep2 = verify_installed(&root, Some("hello"), false).unwrap();
        assert!(!vrep2.passed);
        assert!(matches!(
            remove_packages(&root, &["hello".to_string()], &tx_opts),
            Err(FurError::UserModifiedFile { .. })
        ));

        // Preserve modified removes package cleanly while keeping modified file on disk
        let preserve_opts = TxOptions {
            preserve_modified: true,
            ..tx_opts.clone()
        };
        let rrep = remove_packages(&root, &["hello".to_string()], &preserve_opts).unwrap();
        assert_eq!(rrep[0].preserved_files, vec!["usr/share/doc/hello/README"]);
        assert!(!root.join("usr/bin/hello").exists());
        assert!(root.join("usr/share/doc/hello/README").is_file());
    }

    #[test]
    fn ownership_conflict_and_deps_and_reverse_dep_protection() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path().join("root");
        init_root(&root, false).unwrap();

        let st_base = tmp.path().join("st-base");
        write_file_with_mode(&st_base.join("usr/lib/libbase.so"), b"BASE", 0o755);
        let info_base = sample_info("libbase", "2.0", 1);
        let fur_base = tmp.path().join("libbase.fur");
        pack_package(&st_base, &info_base, &fur_base, None, ArchiveLimits::default()).unwrap();

        let st_app = tmp.path().join("st-app");
        write_file_with_mode(&st_app.join("usr/bin/app"), b"APP", 0o755);
        let mut info_app = sample_info("app", "1.0", 1);
        info_app.dependencies = vec!["libbase >= 2.0".to_string()];
        let fur_app = tmp.path().join("app.fur");
        pack_package(&st_app, &info_app, &fur_app, None, ArchiveLimits::default()).unwrap();

        let dev_opts = TxOptions {
            allow_unsigned: true,
            ..Default::default()
        };

        // Installing app without libbase fails
        assert!(matches!(
            install_packages(&root, &[fur_app.clone()], &dev_opts, ArchiveLimits::default()),
            Err(FurError::DependencyError(_))
        ));

        // Installing both together in reverse order resolves DAG cleanly (libbase then app)
        let summaries = install_packages(
            &root,
            &[fur_app.clone(), fur_base.clone()],
            &dev_opts,
            ArchiveLimits::default(),
        )
        .unwrap();
        assert_eq!(summaries[0].package_name, "libbase");
        assert_eq!(summaries[1].package_name, "app");

        // Removing libbase while app depends on it is blocked
        assert!(matches!(
            remove_packages(&root, &["libbase".to_string()], &dev_opts),
            Err(FurError::DependencyError(_))
        ));

        // Conflict package owning same file is rejected
        let st_clash = tmp.path().join("st-clash");
        write_file_with_mode(&st_clash.join("usr/bin/app"), b"CLASH", 0o755);
        let info_clash = sample_info("clash", "1.0", 1);
        let fur_clash = tmp.path().join("clash.fur");
        pack_package(&st_clash, &info_clash, &fur_clash, None, ArchiveLimits::default()).unwrap();
        assert!(matches!(
            install_packages(&root, &[fur_clash], &dev_opts, ArchiveLimits::default()),
            Err(FurError::OwnershipConflict { .. })
        ));
    }

    #[test]
    fn upgrade_config_preservation_and_crash_recovery() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path().join("root");
        init_root(&root, false).unwrap();

        let st_v1 = tmp.path().join("st-v1");
        write_file_with_mode(&st_v1.join("usr/bin/tool"), b"TOOL_V1", 0o755);
        write_file_with_mode(&st_v1.join("usr/share/tool/old.txt"), b"OLD", 0o644);
        write_file_with_mode(&st_v1.join("etc/tool.conf"), b"mode=v1\n", 0o644);
        let mut info_v1 = sample_info("tool", "1.0", 1);
        info_v1.config_files = vec!["etc/tool.conf".to_string()];
        let fur_v1 = tmp.path().join("tool-1.0.fur");
        pack_package(&st_v1, &info_v1, &fur_v1, None, ArchiveLimits::default()).unwrap();

        let st_v2 = tmp.path().join("st-v2");
        write_file_with_mode(&st_v2.join("usr/bin/tool"), b"TOOL_V2", 0o755);
        write_file_with_mode(&st_v2.join("usr/share/tool/new.txt"), b"NEW", 0o644);
        write_file_with_mode(&st_v2.join("etc/tool.conf"), b"mode=v2\n", 0o644);
        let mut info_v2 = sample_info("tool", "2.0", 1);
        info_v2.config_files = vec!["etc/tool.conf".to_string()];
        let fur_v2 = tmp.path().join("tool-2.0.fur");
        pack_package(&st_v2, &info_v2, &fur_v2, None, ArchiveLimits::default()).unwrap();

        let dev_opts = TxOptions {
            allow_unsigned: true,
            ..Default::default()
        };

        install_packages(&root, &[fur_v1], &dev_opts, ArchiveLimits::default()).unwrap();
        // User edits config file
        fs::write(root.join("etc/tool.conf"), b"mode=user-custom\n").unwrap();

        crate::tx::set_test_fault(Some("after_backup"));
        let interrupted = upgrade_packages(&root, &[fur_v2.clone()], &dev_opts, ArchiveLimits::default());
        crate::tx::set_test_fault(None);
        assert!(matches!(interrupted, Err(FurError::InjectedFault(_))));
        assert!(recover_root(&root, false).unwrap().recovered);
        assert!(!recover_root(&root, false).unwrap().recovered);
        assert_eq!(fs::read(root.join("usr/bin/tool")).unwrap(), b"TOOL_V1");

        // Simulate crash mid-upgrade before DB commit, verify blocked new ops, then recover -> back to v1!
        crate::tx::set_test_fault(Some("before_db_commit"));
        let err = upgrade_packages(&root, &[fur_v2.clone()], &dev_opts, ArchiveLimits::default());
        crate::tx::set_test_fault(None);
        assert!(matches!(err, Err(FurError::InjectedFault(_))));

        // Subsequent op must be blocked until recover
        assert!(matches!(
            upgrade_packages(&root, &[fur_v2.clone()], &dev_opts, ArchiveLimits::default()),
            Err(FurError::IncompleteTransaction { .. })
        ));

        let rec = recover_root(&root, false).unwrap();
        assert!(rec.recovered);
        assert_eq!(fs::read(root.join("usr/bin/tool")).unwrap(), b"TOOL_V1");
        assert_eq!(fs::read(root.join("etc/tool.conf")).unwrap(), b"mode=user-custom\n");
        assert!(root.join("usr/share/tool/old.txt").exists());
        assert!(!root.join("usr/share/tool/new.txt").exists());

        // Clean upgrade now succeeds, preserves user config and writes `.furnew`
        let up = upgrade_packages(&root, &[fur_v2], &dev_opts, ArchiveLimits::default()).unwrap();
        assert_eq!(up[0].new_version.as_deref(), Some("2.0-1"));
        assert_eq!(fs::read(root.join("usr/bin/tool")).unwrap(), b"TOOL_V2");
        assert!(!root.join("usr/share/tool/old.txt").exists());
        assert!(root.join("usr/share/tool/new.txt").is_file());
        assert_eq!(fs::read(root.join("etc/tool.conf")).unwrap(), b"mode=user-custom\n");
        assert_eq!(fs::read(root.join("etc/tool.conf.furnew")).unwrap(), b"mode=v2\n");

        fs::remove_file(root.join("etc/tool.conf.furnew")).unwrap();
        info_v2.release += 1;
        let rebuild = tmp.path().join("tool-2.0-2.fur");
        pack_package(&st_v2, &info_v2, &rebuild, None, ArchiveLimits::default()).unwrap();
        upgrade_packages(&root, &[rebuild], &dev_opts, ArchiveLimits::default()).unwrap();
        assert_eq!(fs::read(root.join("etc/tool.conf")).unwrap(), b"mode=user-custom\n");
        assert!(!root.join("etc/tool.conf.furnew").exists());
    }

    #[test]
    fn batch_rolls_back_prior_packages_and_can_transfer_file_ownership() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path().join("root");
        init_root(&root, false).unwrap();
        let opts = TxOptions { allow_unsigned: true, ..Default::default() };
        let build = |name: &str, version: &str, files: &[(&str, &[u8])]| {
            let stage = tmp.path().join(format!("{name}-{version}"));
            for (path, content) in files {
                write_file_with_mode(&stage.join(path), content, 0o644);
            }
            let mut info = sample_info(name, version, 1);
            if name == "second" { info.config_files.push("etc/second.conf".into()); }
            let package = stage.with_extension("fur");
            pack_package(&stage, &info, &package, None, ArchiveLimits::default()).unwrap();
            package
        };
        let a1 = build("first", "1", &[("usr/share/moved", b"before"), ("usr/share/first", b"old")]);
        let b1 = build("second", "1", &[("etc/second.conf", b"default")]);
        install_packages(&root, &[a1, b1], &opts, ArchiveLimits::default()).unwrap();
        let a2 = build("first", "2", &[("usr/share/first", b"new")]);
        let b2 = build("second", "2", &[("etc/second.conf", b"updated"), ("usr/share/moved", b"after")]);
        fs::write(root.join("etc/second.conf"), b"user").unwrap();
        let conflict = root.join("etc/second.conf.furnew");
        fs::create_dir(&conflict).unwrap();
        let batch = [a2, b2];
        assert!(upgrade_packages(&root, &batch, &opts, ArchiveLimits::default()).is_err());
        assert_eq!(fs::read(root.join("usr/share/first")).unwrap(), b"old");
        assert_eq!(fs::read(root.join("usr/share/moved")).unwrap(), b"before");
        assert!(!recover_root(&root, false).unwrap().recovered);
        let db = open_db(&root, false).unwrap();
        assert_eq!(get_package(&db, "first").unwrap().unwrap().version, "1");
        fs::remove_dir(conflict).unwrap();
        upgrade_packages(&root, &batch, &opts, ArchiveLimits::default()).unwrap();
        assert_eq!(fs::read(root.join("usr/share/moved")).unwrap(), b"after");
        assert!(get_package_files(&db, "second").unwrap().iter().any(|e| e.path == "usr/share/moved"));
        assert!(!get_package_files(&db, "first").unwrap().iter().any(|e| e.path == "usr/share/moved"));
    }

    #[test]
    fn negative_security_checks_and_all_fault_points_and_lock() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path().join("root");

        // 1. Uninitialized root & live root `/` must fail closed
        assert!(matches!(
            open_db(&root, false),
            Err(FurError::RootNotInitialized(_))
        ));
        assert!(matches!(
            init_root(Path::new("/"), false),
            Err(FurError::LiveRootForbidden)
        ));
        init_root(&root, false).unwrap();

        // 2. Concurrent lock protection
        {
            let _lock1 = RootLock::acquire(&root, false).unwrap();
            assert!(matches!(
                RootLock::acquire(&root, false),
                Err(FurError::LockBusy(_))
            ));
        }

        // 3. Privileged setuid mode rejected by default
        #[cfg(unix)]
        {
            let st_suid = tmp.path().join("st-suid");
            write_file_with_mode(&st_suid.join("usr/bin/suid"), b"SUID", 0o4755);
            let info_suid = sample_info("suidpkg", "1.0", 1);
            assert!(matches!(
                pack_package(&st_suid, &info_suid, &tmp.path().join("suid.fur"), None, ArchiveLimits::default()),
                Err(FurError::PrivilegedModeForbidden { .. })
            ));
        }

        // 4. Reserved manager path rejected
        let st_res = tmp.path().join("st-res");
        write_file_with_mode(&st_res.join("var/lib/furpkg/evil"), b"EVIL", 0o644);
        assert!(matches!(
            pack_package(&st_res, &sample_info("evilpkg", "1.0", 1), &tmp.path().join("evil.fur"), None, ArchiveLimits::default()),
            Err(FurError::ReservedPath(_))
        ));

        // 5. Symlink escape inside staging rejected
        #[cfg(unix)]
        {
            let st_esc = tmp.path().join("st-esc");
            fs::create_dir_all(st_esc.join("usr/bin")).unwrap();
            std::os::unix::fs::symlink("../../../etc/shadow", st_esc.join("usr/bin/leak")).unwrap();
            assert!(matches!(
                pack_package(&st_esc, &sample_info("escpkg", "1.0", 1), &tmp.path().join("esc.fur"), None, ArchiveLimits::default()),
                Err(FurError::PathEscape { .. })
            ));
        }

        // 6. Archive size limit enforced
        let st_big = tmp.path().join("st-big");
        write_file_with_mode(&st_big.join("usr/share/big"), &[b'A'; 4096], 0o644);
        let tight = ArchiveLimits {
            max_file_bytes: 1024,
            ..Default::default()
        };
        assert!(matches!(
            pack_package(&st_big, &sample_info("bigpkg", "1.0", 1), &tmp.path().join("big.fur"), None, tight),
            Err(FurError::LimitExceeded(_))
        ));

        // 7. Unknown declarative trigger rejected, allowed trigger accepted
        let mut bad_trig = sample_info("trigpkg", "1.0", 1);
        bad_trig.triggers = vec!["arbitrary-shell".to_string()];
        assert!(matches!(bad_trig.validate(), Err(FurError::InvalidMetadata(_))));

        // 8. Multi-point fault injection on install, upgrade, and remove
        let st1 = tmp.path().join("st-f1");
        write_file_with_mode(&st1.join("usr/bin/f1"), b"F1_V1", 0o755);
        write_file_with_mode(&st1.join("usr/bin/f2"), b"F2_V1", 0o755);
        let mut info1 = sample_info("fp", "1.0", 1);
        info1.triggers = vec!["ldconfig".to_string()];
        let fur1 = tmp.path().join("fp-1.0.fur");
        pack_package(&st1, &info1, &fur1, None, ArchiveLimits::default()).unwrap();

        let dev_opts = TxOptions {
            allow_unsigned: true,
            ..Default::default()
        };

        for fault in ["after_prepare", "mid_apply", "before_db_commit"] {
            crate::tx::set_test_fault(Some(fault));
            let res = install_packages(&root, &[fur1.clone()], &dev_opts, ArchiveLimits::default());
            crate::tx::set_test_fault(None);
            assert!(matches!(res, Err(FurError::InjectedFault(_))), "fault={fault}");

            let rec = recover_root(&root, false).unwrap();
            assert!(rec.recovered);
            assert!(!root.join("usr/bin/f1").exists());
            assert!(!root.join("usr/bin/f2").exists());
            assert!(list_packages(&open_db(&root, false).unwrap()).unwrap().is_empty());
        }

        // Fault after_db_commit rolls forward cleanly
        crate::tx::set_test_fault(Some("after_sqlite_commit"));
        let res = install_packages(&root, &[fur1.clone()], &dev_opts, ArchiveLimits::default());
        crate::tx::set_test_fault(None);
        assert!(matches!(res, Err(FurError::InjectedFault(_))));
        let rec = recover_root(&root, false).unwrap();
        assert!(rec.recovered);
        assert_eq!(rec.previous_state.as_deref(), Some("Applying"));
        assert!(verify_installed(&root, Some("fp"), false).unwrap().passed);

        // Fault mid-remove rolls back cleanly, preserving installed package & files
        crate::tx::set_test_fault(Some("before_db_commit"));
        let res = remove_packages(&root, &["fp".to_string()], &dev_opts);
        crate::tx::set_test_fault(None);
        assert!(matches!(res, Err(FurError::InjectedFault(_))));
        let rec = recover_root(&root, false).unwrap();
        assert!(rec.recovered);
        assert!(verify_installed(&root, Some("fp"), false).unwrap().passed);

        // Clean remove + shared directory check
        let st_peer = tmp.path().join("st-peer");
        write_file_with_mode(&st_peer.join("usr/bin/peer"), b"PEER", 0o755);
        let fur_peer = tmp.path().join("peer-1.0.fur");
        pack_package(&st_peer, &sample_info("peer", "1.0", 1), &fur_peer, None, ArchiveLimits::default()).unwrap();
        install_packages(&root, &[fur_peer], &dev_opts, ArchiveLimits::default()).unwrap();

        remove_packages(&root, &["fp".to_string()], &dev_opts).unwrap();
        assert!(!root.join("usr/bin/f1").exists());
        assert!(root.join("usr/bin").is_dir()); // shared dir preserved for peer!
        assert!(verify_installed(&root, Some("peer"), false).unwrap().passed);
    }

    #[test]
    #[cfg(unix)]
    fn lock_files_enforce_0600_mode_and_tighten_existing_locks() {
        use std::os::unix::fs::PermissionsExt;

        let tmp = TempDir::new().unwrap();
        let root = tmp.path().join("root");
        init_root(&root, false).unwrap();

        // Pre-create a world-readable 0644 lock file (simulating older install)
        let root_lock_path = root.join("var/lib/furpkg/lock");
        fs::write(&root_lock_path, b"").unwrap();
        fs::set_permissions(&root_lock_path, fs::Permissions::from_mode(0o644)).unwrap();

        {
            let _lock = RootLock::acquire(&root, false).unwrap();
            let mode = fs::metadata(&root_lock_path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600, "RootLock must tighten existing lock file to 0600");
        }

        // RepoLock creates 0600 lock file and rejects concurrent acquisition
        let repo_dir = tmp.path().join("repo");
        fs::create_dir_all(&repo_dir).unwrap();
        let repo_lock_path = repo_dir.join(".furrepo.lock");
        {
            let _rlock = RepoLock::acquire(&repo_dir).unwrap();
            let mode = fs::metadata(&repo_lock_path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600, "RepoLock must create lock file with 0600");
            assert!(matches!(
                RepoLock::acquire(&repo_dir),
                Err(FurError::LockBusy(_))
            ));
        }
        // Re-acquiring succeeds after drop
        let _rlock2 = RepoLock::acquire(&repo_dir).unwrap();
    }

    #[test]
    fn protected_system_state_files_never_deleted_or_overwritten_on_upgrade_or_remove() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path().join("root");
        init_root(&root, false).unwrap();
        let dev_opts = TxOptions {
            allow_unsigned: true,
            ..Default::default()
        };

        // 1. Old legacy `shadow` release ships etc/shadow, etc/passwd, etc/machine-id without config_files
        let st_v1 = tmp.path().join("shadow-v1");
        write_file_with_mode(&st_v1.join("usr/bin/passwd"), b"PASSWD_V1", 0o755);
        write_file_with_mode(&st_v1.join("etc/shadow"), b"root:build-default\n", 0o600);
        write_file_with_mode(&st_v1.join("etc/passwd"), b"root:x:0:0::/root:/bin/bash\n", 0o644);
        write_file_with_mode(&st_v1.join("etc/machine-id"), b"build-time-id\n", 0o644);
        write_file_with_mode(&st_v1.join("etc/login.defs"), b"UMASK 022\n", 0o644);
        let mut info_v1 = sample_info("shadow", "4.19.3", 1);
        info_v1.config_files = vec!["etc/login.defs".to_string()];
        let fur_v1 = tmp.path().join("shadow-v1.fur");
        pack_package(&st_v1, &info_v1, &fur_v1, None, ArchiveLimits::default()).unwrap();

        install_packages(&root, &[fur_v1], &dev_opts, ArchiveLimits::default()).unwrap();

        // Simulate installer/user editing account files & machine-id & login.defs
        fs::write(root.join("etc/shadow"), b"root:user-real-hash\nalice:alice-hash\n").unwrap();
        fs::write(
            root.join("etc/passwd"),
            b"root:x:0:0::/root:/bin/bash\nalice:x:1000:1000::/home/alice:/bin/bash\n",
        )
        .unwrap();
        fs::write(root.join("etc/machine-id"), b"unique-host-machine-id\n").unwrap();
        fs::write(root.join("etc/login.defs"), b"HOME_MODE 0700\n").unwrap();

        // 2. Intermediate upgrade that STILL ships etc/shadow & etc/login.defs (even without config_files!)
        // must preserve user's on-disk copies and NOT revert passwords!
        let st_v2 = tmp.path().join("shadow-v2");
        write_file_with_mode(&st_v2.join("usr/bin/passwd"), b"PASSWD_V2", 0o755);
        write_file_with_mode(&st_v2.join("etc/shadow"), b"root:reverted-default\n", 0o600);
        write_file_with_mode(&st_v2.join("etc/passwd"), b"root:x:0:0::/root:/bin/bash\n", 0o644);
        write_file_with_mode(&st_v2.join("etc/machine-id"), b"other-build-id\n", 0o444);
        write_file_with_mode(&st_v2.join("etc/login.defs"), b"UMASK 077\n", 0o644);
        let info_v2 = sample_info("shadow", "4.19.3", 2);
        let fur_v2 = tmp.path().join("shadow-v2.fur");
        pack_package(&st_v2, &info_v2, &fur_v2, None, ArchiveLimits::default()).unwrap();

        let up2 = upgrade_packages(&root, &[fur_v2], &dev_opts, ArchiveLimits::default()).unwrap();
        assert_eq!(
            fs::read(root.join("etc/shadow")).unwrap(),
            b"root:user-real-hash\nalice:alice-hash\n"
        );
        assert_eq!(
            fs::read(root.join("etc/machine-id")).unwrap(),
            b"unique-host-machine-id\n"
        );
        assert_eq!(
            fs::read(root.join("etc/login.defs")).unwrap(),
            b"HOME_MODE 0700\n"
        );
        assert!(up2[0].preserved_files.contains(&"etc/shadow".to_string()));
        assert!(up2[0].preserved_files.contains(&"etc/machine-id".to_string()));
        assert!(up2[0].preserved_files.contains(&"etc/login.defs".to_string()));
        assert!(!up2[0].config_notices.is_empty());

        // 3. Fixed release drops etc/shadow, etc/passwd, etc/machine-id from payload completely ->
        // upgrading must NOT delete them from disk!
        let st_v3 = tmp.path().join("shadow-v3");
        write_file_with_mode(&st_v3.join("usr/bin/passwd"), b"PASSWD_V3", 0o755);
        let info_v3 = sample_info("shadow", "4.19.4", 1);
        let fur_v3 = tmp.path().join("shadow-v3.fur");
        pack_package(&st_v3, &info_v3, &fur_v3, None, ArchiveLimits::default()).unwrap();

        let up3 = upgrade_packages(&root, &[fur_v3], &dev_opts, ArchiveLimits::default()).unwrap();
        assert_eq!(
            fs::read(root.join("etc/shadow")).unwrap(),
            b"root:user-real-hash\nalice:alice-hash\n"
        );
        assert_eq!(
            fs::read(root.join("etc/passwd")).unwrap(),
            b"root:x:0:0::/root:/bin/bash\nalice:x:1000:1000::/home/alice:/bin/bash\n"
        );
        assert_eq!(
            fs::read(root.join("etc/machine-id")).unwrap(),
            b"unique-host-machine-id\n"
        );
        assert!(up3[0].preserved_files.contains(&"etc/shadow".to_string()));
        assert!(up3[0]
            .config_notices
            .iter()
            .any(|n| n.contains("etc/shadow")));

        // 4. Even `remove --force-remove-modified` on a package owning etc/shadow preserves it!
        let root2 = tmp.path().join("root2");
        init_root(&root2, false).unwrap();
        let st_rem = tmp.path().join("rem-shadow");
        write_file_with_mode(&st_rem.join("etc/shadow"), b"root:x\n", 0o600);
        write_file_with_mode(&st_rem.join("usr/bin/dummy"), b"D", 0o755);
        let fur_rem = tmp.path().join("rem-shadow.fur");
        pack_package(
            &st_rem,
            &sample_info("remshadow", "1.0", 1),
            &fur_rem,
            None,
            ArchiveLimits::default(),
        )
        .unwrap();
        install_packages(&root2, &[fur_rem], &dev_opts, ArchiveLimits::default()).unwrap();
        let force_rm_opts = TxOptions {
            allow_unsigned: true,
            force_remove_modified: true,
            ..Default::default()
        };
        let rm_rep = remove_packages(&root2, &["remshadow".to_string()], &force_rm_opts).unwrap();
        assert!(root2.join("etc/shadow").is_file());
        assert!(!root2.join("usr/bin/dummy").exists());
        assert!(rm_rep[0].preserved_files.contains(&"etc/shadow".to_string()));
    }

    #[test]
    fn archive_rejects_oversized_ext_header_and_nonzero_nonregular_before_verification() {
        use std::io::Write;

        let tmp = TempDir::new().unwrap();

        // Helper: compress raw tar bytes with zstd into a .fur file
        let write_zstd_tar = |name: &str, raw_tar: &[u8]| -> std::path::PathBuf {
            let path = tmp.path().join(name);
            let f = fs::File::create(&path).unwrap();
            let mut enc = zstd::stream::write::Encoder::new(f, 3).unwrap();
            enc.write_all(raw_tar).unwrap();
            enc.finish().unwrap();
            path
        };

        // 1. GNU LongName ('L') declaring 128 KiB (> 64 KiB cap)
        let mut long_hdr = tar::Header::new_gnu();
        long_hdr.set_entry_type(tar::EntryType::GNULongName);
        long_hdr.set_path("././@LongLink").unwrap();
        long_hdr.set_size(128 * 1024);
        long_hdr.set_mode(0o644);
        long_hdr.set_cksum();
        let mut raw_long = Vec::new();
        raw_long.extend_from_slice(long_hdr.as_bytes());
        raw_long.extend_from_slice(&vec![b'a'; 128 * 1024]);
        raw_long.extend_from_slice(&[0u8; 1024]);
        let bad_long = write_zstd_tar("oversized-longname.fur", &raw_long);
        let err = verify_package(&bad_long, &VerifyOptions::default(), ArchiveLimits::default())
            .unwrap_err();
        assert!(
            err.to_string().contains("exceeds") || err.to_string().contains("corrupt"),
            "unexpected error: {err}"
        );

        // 2. Non-regular entry (Directory) declaring non-zero payload size (4096 bytes)
        let mut dir_hdr = tar::Header::new_gnu();
        dir_hdr.set_entry_type(tar::EntryType::Directory);
        dir_hdr.set_path("data/usr").unwrap();
        dir_hdr.set_size(4096);
        dir_hdr.set_mode(0o755);
        dir_hdr.set_cksum();
        let mut raw_dir = Vec::new();
        raw_dir.extend_from_slice(dir_hdr.as_bytes());
        raw_dir.extend_from_slice(&vec![0u8; 4096 + 1024]);
        let bad_dir = write_zstd_tar("nonzero-dir.fur", &raw_dir);
        let err = verify_package(&bad_dir, &VerifyOptions::default(), ArchiveLimits::default())
            .unwrap_err();
        assert!(
            err.to_string().contains("non-zero") || err.to_string().contains("corrupt"),
            "unexpected error: {err}"
        );

        // 3. Private key creation is mode 0600 and refuses to overwrite existing key
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let priv_p = tmp.path().join("new.key");
            let pub_p = tmp.path().join("new.pub");
            generate_ed25519_keypair(&priv_p, &pub_p).unwrap();
            let mode = fs::metadata(&priv_p).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600);
            assert!(generate_ed25519_keypair(&priv_p, &pub_p).is_err());
        }
    }
}
