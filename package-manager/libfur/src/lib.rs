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
    get_package, get_package_files, init_root, list_packages, open_db, InstalledPackage, RootLock,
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
}
