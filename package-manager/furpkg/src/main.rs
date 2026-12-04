use chrono::{DateTime, Utc};
use clap::{Parser, Subcommand};
use libfur::repo::{
    repo_client_add, repo_client_check_updates, repo_client_install_or_upgrade,
    repo_client_list_repos, repo_client_search, repo_client_sync, repo_client_system_upgrade,
    run_live_post_upgrade_hooks, SystemUpgradeReport,
};
use libfur::{
    generate_ed25519_keypair, get_package, get_package_files, init_root, install_packages,
    list_packages, load_key_file, open_db, pack_package, recover_root, remove_packages,
    upgrade_packages, verify_installed, verify_package, ArchiveLimits, FurInfo, PackageOpSummary,
    TxOptions, VerifyOptions,
};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

const DEFAULT_PUBKEY_REL_PATH: &str = "etc/furpkg/dev-pkg.pub";
const DEFAULT_PUBKEY_PATH: &str = "/etc/furpkg/dev-pkg.pub";

#[derive(Parser)]
#[command(name = "furpkg", version, about = "Furrbyte Linux native package manager")]
struct Cli {
    /// Override current UTC clock (RFC3339) for deterministic TUF expiration tests
    #[cfg(any(test, feature = "test-clock"))]
    #[arg(long, global = true)]
    now_utc: Option<String>,

    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    /// Pack a verified staging directory and metadata TOML into a deterministic .fur v1 archive
    Pack {
        #[arg(long)]
        staging: PathBuf,
        #[arg(long)]
        metadata: PathBuf,
        #[arg(long)]
        output: PathBuf,
        #[arg(long)]
        sign_key: Option<PathBuf>,
        #[arg(long)]
        allow_privileged_bits: bool,
        #[arg(long)]
        json: bool,
    },
    /// Inspect .fur archive metadata and file inventory
    Inspect {
        archive: PathBuf,
        #[arg(long)]
        allow_unsigned: bool,
        #[arg(long)]
        pubkey: Option<PathBuf>,
        #[arg(long)]
        json: bool,
    },
    /// Cryptographically and structurally verify a .fur archive
    Verify {
        archive: PathBuf,
        #[arg(long)]
        allow_unsigned: bool,
        #[arg(long)]
        pubkey: Option<PathBuf>,
        #[arg(long)]
        allow_privileged_bits: bool,
        #[arg(long)]
        json: bool,
    },
    /// Initialize a target root directory for furpkg state management
    Init {
        #[arg(long)]
        root: PathBuf,
        #[arg(long)]
        allow_live_root: bool,
    },
    /// Install packages by repository name (e.g. 'furpkg install htop btop') or local .fur archive path
    Install {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(required = true)]
        targets: Vec<String>,
        #[arg(long)]
        repo: Option<String>,
        #[arg(long)]
        allow_unsigned: bool,
        #[arg(long)]
        pubkey: Option<PathBuf>,
        #[arg(long)]
        allow_privileged_bits: bool,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Synchronize configured repositories and check for available package updates
    Update {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        repo: Option<String>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Upgrade all outdated system packages from the repo, named packages, or local .fur archives
    Upgrade {
        #[arg(long)]
        root: Option<PathBuf>,
        archives: Vec<String>,
        #[arg(long)]
        repo: Option<String>,
        /// Also install new packages available in the repository that are not installed yet
        #[arg(long)]
        with_new: bool,
        /// Show planned upgrades without downloading or modifying files
        #[arg(long)]
        dry_run: bool,
        #[arg(long)]
        allow_unsigned: bool,
        #[arg(long)]
        pubkey: Option<PathBuf>,
        #[arg(long)]
        allow_privileged_bits: bool,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Upgrade all installed packages AND install newly added packages from the configured repository
    FullUpgrade {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        repo: Option<String>,
        #[arg(long)]
        pubkey: Option<PathBuf>,
        #[arg(long)]
        allow_unsigned: bool,
        #[arg(long)]
        allow_privileged_bits: bool,
        #[arg(long)]
        dry_run: bool,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Search available packages in a synced repository (e.g. 'furpkg search htop')
    Search {
        query: Option<String>,
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        repo: Option<String>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Remove one or more installed packages
    Remove {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(required = true)]
        names: Vec<String>,
        #[arg(long)]
        preserve_modified: bool,
        #[arg(long)]
        force_remove_modified: bool,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// List installed packages in a target root
    List {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Show detailed metadata and owned files for an installed package
    Info {
        #[arg(long)]
        root: Option<PathBuf>,
        name: String,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Verify on-disk hashes, types, and symlinks of installed packages against state.db
    VerifyInstalled {
        #[arg(long)]
        root: Option<PathBuf>,
        name: Option<String>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Recover an interrupted transaction using the write-ahead filesystem journal
    Recover {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Generate a local development Ed25519 keypair outside Git
    Keygen {
        #[arg(long)]
        private_out: PathBuf,
        #[arg(long)]
        public_out: PathBuf,
    },
    /// Pin a TUF repository URL and initial trusted root.json in a target root
    RepoAdd {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        name: String,
        #[arg(long)]
        url: String,
        #[arg(long)]
        trusted_root: PathBuf,
        #[arg(long)]
        allow_live_root: bool,
    },
    /// Sync and cryptographically verify TUF metadata (root/timestamp/snapshot/targets/index)
    RepoSync {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        name: String,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Search verified packages in a synced repository
    RepoSearch {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        name: String,
        query: Option<String>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Fetch, TUF-verify, and install/upgrade packages from a configured repository
    RepoInstall {
        #[arg(long)]
        root: Option<PathBuf>,
        #[arg(long)]
        name: String,
        #[arg(required = true)]
        packages: Vec<String>,
        #[arg(long)]
        upgrade: bool,
        #[arg(long)]
        pubkey: Option<PathBuf>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
}

#[cfg(any(test, feature = "test-clock"))]
fn resolve_now(arg: Option<&str>) -> Result<DateTime<Utc>, String> {
    let env_override = std::env::var("FURPKG_TEST_NOW_UTC").ok();
    let effective = arg.or(env_override.as_deref());
    match effective {
        Some(s) => DateTime::parse_from_rfc3339(s.trim())
            .map(|dt| dt.with_timezone(&Utc))
            .map_err(|e| format!("invalid test clock '{s}': {e}")),
        None => Ok(Utc::now()),
    }
}

#[cfg(not(any(test, feature = "test-clock")))]
fn resolve_now() -> Result<DateTime<Utc>, String> {
    Ok(Utc::now())
}

fn load_pubkey_hex(pubkey: Option<&PathBuf>) -> Result<Option<String>, String> {
    match pubkey {
        Some(p) => {
            let kf = load_key_file(p).map_err(|e| e.to_string())?;
            Ok(Some(kf.key_hex))
        }
        None => Ok(None),
    }
}

/// Default omitted `--root` to `/` (live OS), while preserving fail-closed semantics if `--root /` was explicitly passed.
fn resolve_root(root: Option<PathBuf>, allow_live_root: bool) -> (PathBuf, bool, bool) {
    match root {
        Some(r) => (r, allow_live_root, false),
        None => (PathBuf::from("/"), true, true),
    }
}

fn resolve_pubkey_hex(
    root: &Path,
    pubkey: Option<&PathBuf>,
    allow_unsigned: bool,
    is_default_root: bool,
) -> Result<Option<String>, String> {
    if pubkey.is_some() {
        return load_pubkey_hex(pubkey);
    }
    if allow_unsigned {
        return Ok(None);
    }
    let root_key = root.join(DEFAULT_PUBKEY_REL_PATH);
    if root_key.is_file() {
        let kf = load_key_file(&root_key).map_err(|e| e.to_string())?;
        return Ok(Some(kf.key_hex));
    }
    if is_default_root && Path::new(DEFAULT_PUBKEY_PATH).is_file() {
        let kf = load_key_file(Path::new(DEFAULT_PUBKEY_PATH)).map_err(|e| e.to_string())?;
        return Ok(Some(kf.key_hex));
    }
    Err(format!(
        "no trusted package public key found at {} (pass --pubkey <file> or --allow-unsigned for development)",
        root_key.display()
    ))
}

fn resolve_repo_name(
    root: &Path,
    explicit: Option<&str>,
    allow_live_root: bool,
) -> Result<String, String> {
    if let Some(name) = explicit {
        return Ok(name.to_string());
    }
    let repos = repo_client_list_repos(root, allow_live_root).map_err(|e| e.to_string())?;
    if repos.iter().any(|r| r == "dev") {
        return Ok("dev".to_string());
    }
    repos.into_iter().next().ok_or_else(|| {
        format!(
            "no repositories configured under {}/var/lib/furpkg/repos",
            root.display()
        )
    })
}

fn is_local_archive_arg(arg: &str) -> bool {
    arg.ends_with(".fur") || arg.contains('/') || (cfg!(windows) && arg.contains('\\'))
}

fn format_inspect_signed_status(has_signature: bool, verified_with_pubkey: bool) -> &'static str {
    match (has_signature, verified_with_pubkey) {
        (true, true) => "verified",
        (true, false) => "present (unverified; pass --pubkey to verify)",
        (false, _) => "false",
    }
}

fn print_op_summaries(res: &[PackageOpSummary], json: bool) {
    if json {
        println!("{}", serde_json::to_string_pretty(res).unwrap());
        return;
    }
    for s in res {
        println!(
            "{} {} ({:?} -> {:?}, files={})",
            s.action.to_uppercase(),
            s.package_name,
            s.old_version,
            s.new_version,
            s.files_affected
        );
        for n in &s.config_notices {
            println!("  [CONFIG] {n}");
        }
    }
}

fn print_system_upgrade_report(rep: &SystemUpgradeReport, json: bool) {
    if json {
        println!("{}", serde_json::to_string_pretty(rep).unwrap());
        return;
    }
    println!(
        "SYNCED '{}' (root=v{}, timestamp=v{}, snapshot=v{}, targets=v{}, packages={})",
        rep.sync.repo_name,
        rep.sync.root_version,
        rep.sync.timestamp_version,
        rep.sync.snapshot_version,
        rep.sync.targets_version,
        rep.sync.package_count
    );
    if rep.planned_upgrades.is_empty() && rep.planned_new_installs.is_empty() {
        println!("All installed packages are up to date.");
        return;
    }
    if rep.dry_run {
        println!(
            "Planned upgrades ({}):",
            rep.planned_upgrades.len()
        );
        for u in &rep.planned_upgrades {
            println!("  {}  {} -> {}", u.name, u.installed_version, u.candidate_version);
        }
        if !rep.planned_new_installs.is_empty() {
            println!("Planned new installs ({}):", rep.planned_new_installs.len());
            for np in &rep.planned_new_installs {
                println!("  {}  {}-{}", np.name, np.version, np.release);
            }
        }
        println!("DRY-RUN: no packages downloaded or modified.");
        return;
    }
    print_op_summaries(&rep.operations, false);
    if !rep.post_upgrade_hooks.is_empty() {
        println!("POST-UPGRADE HOOKS: {}", rep.post_upgrade_hooks.join(", "));
    }
}

#[allow(clippy::too_many_arguments)]
fn execute_system_upgrade(
    root: Option<PathBuf>,
    repo: Option<String>,
    pubkey: Option<PathBuf>,
    with_new: bool,
    dry_run: bool,
    allow_unsigned: bool,
    allow_privileged_bits: bool,
    allow_live_root: bool,
    now: DateTime<Utc>,
    json: bool,
) -> Result<(), String> {
    let (root_path, eff_live, is_def) = resolve_root(root, allow_live_root);
    let repo_name = resolve_repo_name(&root_path, repo.as_deref(), eff_live)?;
    let opts = TxOptions {
        allow_live_root: eff_live,
        allow_unsigned,
        verifying_key_hex: resolve_pubkey_hex(&root_path, pubkey.as_ref(), allow_unsigned, is_def)?,
        allow_privileged_bits,
        ..Default::default()
    };
    let rep = repo_client_system_upgrade(&root_path, &repo_name, &opts, now, with_new, dry_run)
        .map_err(|e| e.to_string())?;
    print_system_upgrade_report(&rep, json);
    Ok(())
}

fn run() -> Result<(), String> {
    let cli = Cli::parse();
    if std::env::args().any(|a| a == "--json") {
        libfur::progress::set_progress_enabled(false);
    }
    #[cfg(any(test, feature = "test-clock"))]
    let now = resolve_now(cli.now_utc.as_deref())?;
    #[cfg(not(any(test, feature = "test-clock")))]
    let now = resolve_now()?;
    match cli.command {
        Commands::Pack {
            staging,
            metadata,
            output,
            sign_key,
            allow_privileged_bits,
            json,
        } => {
            let raw_meta = fs::read_to_string(&metadata)
                .map_err(|e| format!("failed reading {}: {e}", metadata.display()))?;
            let info: FurInfo = toml::from_str(&raw_meta)
                .map_err(|e| format!("invalid metadata TOML {}: {e}", metadata.display()))?;
            let sk = match &sign_key {
                Some(p) => Some(load_key_file(p).map_err(|e| e.to_string())?),
                None => None,
            };
            let limits = ArchiveLimits {
                allow_privileged_bits,
                ..Default::default()
            };
            let report = pack_package(&staging, &info, &output, sk.as_ref(), limits)
                .map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&report).unwrap());
            } else {
                println!(
                    "PACKED {} -> {} (files={}, sha256={}, signed={})",
                    report.package_id,
                    report.output_path,
                    report.file_count,
                    report.archive_sha256,
                    report.signed
                );
            }
        }
        Commands::Inspect {
            archive,
            allow_unsigned,
            pubkey,
            json,
        } => {
            let pubkey_hex = load_pubkey_hex(pubkey.as_ref())?;
            let verified_with_pubkey = pubkey_hex.is_some();
            let vopts = VerifyOptions {
                allow_unsigned: allow_unsigned || pubkey_hex.is_none(),
                verifying_key_hex: pubkey_hex,
                allow_privileged_bits: false,
            };
            let pkg = verify_package(&archive, &vopts, ArchiveLimits::default())
                .map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&pkg).unwrap());
            } else {
                println!("Package: {}", pkg.info.package_id());
                println!("License: {}", pkg.info.license);
                println!("Description: {}", pkg.info.description);
                println!("Archive SHA-256: {}", pkg.archive_sha256);
                println!(
                    "Signed: {}",
                    format_inspect_signed_status(pkg.signature.is_some(), verified_with_pubkey)
                );
                println!("Dependencies: {:?}", pkg.info.dependencies);
                println!("Files ({}):", pkg.files.len());
                for f in &pkg.files {
                    println!("  {:?} {} {}", f.entry_type, f.mode, f.path);
                }
            }
        }
        Commands::Verify {
            archive,
            allow_unsigned,
            pubkey,
            allow_privileged_bits,
            json,
        } => {
            let vopts = VerifyOptions {
                allow_unsigned,
                verifying_key_hex: load_pubkey_hex(pubkey.as_ref())?,
                allow_privileged_bits,
            };
            let limits = ArchiveLimits {
                allow_privileged_bits,
                ..Default::default()
            };
            let pkg = verify_package(&archive, &vopts, limits).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&pkg).unwrap());
            } else {
                println!(
                    "VERIFY PASS: {} (files={}, payload={}B, sha256={}, signed={})",
                    pkg.info.package_id(),
                    pkg.files.len(),
                    pkg.total_payload_bytes,
                    pkg.archive_sha256,
                    pkg.signature.is_some()
                );
            }
        }
        Commands::Init {
            root,
            allow_live_root,
        } => {
            let sdir = init_root(&root, allow_live_root).map_err(|e| e.to_string())?;
            println!("INITIALIZED furpkg root at {}", sdir.display());
        }
        Commands::Install {
            root,
            targets,
            repo,
            allow_unsigned,
            pubkey,
            allow_privileged_bits,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, is_def) = resolve_root(root, allow_live_root);
            let local_flags: Vec<bool> = targets.iter().map(|t| is_local_archive_arg(t)).collect();
            let all_local = local_flags.iter().all(|&b| b);
            let any_local = local_flags.iter().any(|&b| b);
            if any_local && !all_local {
                return Err(
                    "cannot mix local .fur archive paths and repository package names in one install command"
                        .to_string(),
                );
            }
            let opts = TxOptions {
                allow_live_root: eff_live,
                allow_unsigned,
                verifying_key_hex: resolve_pubkey_hex(
                    &root_path,
                    pubkey.as_ref(),
                    allow_unsigned,
                    is_def,
                )?,
                allow_privileged_bits,
                preserve_modified: false,
                force_remove_modified: false,
            };
            if all_local {
                let archive_paths: Vec<PathBuf> = targets.iter().map(PathBuf::from).collect();
                let limits = ArchiveLimits {
                    allow_privileged_bits,
                    ..Default::default()
                };
                let res = install_packages(&root_path, &archive_paths, &opts, limits)
                    .map_err(|e| e.to_string())?;
                run_live_post_upgrade_hooks(&root_path, &res).map_err(|e| e.to_string())?;
                if json {
                    println!("{}", serde_json::to_string_pretty(&res).unwrap());
                } else {
                    for s in res {
                        println!(
                            "INSTALLED {} ({:?}, files={})",
                            s.package_name, s.new_version, s.files_affected
                        );
                    }
                }
            } else {
                let repo_name = resolve_repo_name(&root_path, repo.as_deref(), eff_live)?;
                let res = repo_client_install_or_upgrade(
                    &root_path,
                    &repo_name,
                    &targets,
                    &opts,
                    now,
                    true,
                )
                .map_err(|e| e.to_string())?;
                print_op_summaries(&res, json);
            }
        }
        Commands::Update {
            root,
            repo,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let repo_names = match repo {
                Some(r) => vec![r],
                None => repo_client_list_repos(&root_path, eff_live).map_err(|e| e.to_string())?,
            };
            if repo_names.is_empty() {
                return Err(format!(
                    "no repositories configured under {}/var/lib/furpkg/repos",
                    root_path.display()
                ));
            }
            let mut reports = Vec::with_capacity(repo_names.len());
            for rname in &repo_names {
                let rep = repo_client_check_updates(&root_path, rname, now, eff_live)
                    .map_err(|e| e.to_string())?;
                reports.push(rep);
            }
            if json {
                println!("{}", serde_json::to_string_pretty(&reports).unwrap());
            } else {
                for rep in &reports {
                    println!(
                        "SYNCED '{}' (root=v{}, timestamp=v{}, snapshot=v{}, targets=v{}, packages={})",
                        rep.sync.repo_name,
                        rep.sync.root_version,
                        rep.sync.timestamp_version,
                        rep.sync.snapshot_version,
                        rep.sync.targets_version,
                        rep.sync.package_count
                    );
                    if rep.upgradable.is_empty() {
                        println!(
                            "All installed packages are up to date ({} uninstalled packages in repo; run 'furpkg search').",
                            rep.new_in_repo.len()
                        );
                    } else {
                        println!("Upgradable packages ({}):", rep.upgradable.len());
                        for u in &rep.upgradable {
                            println!(
                                "  {}: {} -> {}",
                                u.name, u.installed_version, u.candidate_version
                            );
                        }
                        println!(
                            "Run 'sudo furpkg upgrade' to install available updates ({} uninstalled packages also in repo).",
                            rep.new_in_repo.len()
                        );
                    }
                }
            }
        }
        Commands::Upgrade {
            root,
            archives,
            repo,
            with_new,
            dry_run,
            allow_unsigned,
            pubkey,
            allow_privileged_bits,
            allow_live_root,
            json,
        } => {
            if archives.is_empty() {
                execute_system_upgrade(
                    root,
                    repo,
                    pubkey,
                    with_new,
                    dry_run,
                    allow_unsigned,
                    allow_privileged_bits,
                    allow_live_root,
                    now,
                    json,
                )?;
            } else {
                let (root_path, eff_live, is_def) = resolve_root(root, allow_live_root);
                let local_flags: Vec<bool> =
                    archives.iter().map(|t| is_local_archive_arg(t)).collect();
                let all_local = local_flags.iter().all(|&b| b);
                let any_local = local_flags.iter().any(|&b| b);
                if any_local && !all_local {
                    return Err(
                        "cannot mix local .fur archive paths and repository package names in one upgrade command"
                            .to_string(),
                    );
                }
                let opts = TxOptions {
                    allow_live_root: eff_live,
                    allow_unsigned,
                    verifying_key_hex: resolve_pubkey_hex(
                        &root_path,
                        pubkey.as_ref(),
                        allow_unsigned,
                        is_def,
                    )?,
                    allow_privileged_bits,
                    preserve_modified: false,
                    force_remove_modified: false,
                };
                if all_local {
                    let archive_paths: Vec<PathBuf> = archives.iter().map(PathBuf::from).collect();
                    let limits = ArchiveLimits {
                        allow_privileged_bits,
                        ..Default::default()
                    };
                    let res = upgrade_packages(&root_path, &archive_paths, &opts, limits)
                        .map_err(|e| e.to_string())?;
                    run_live_post_upgrade_hooks(&root_path, &res).map_err(|e| e.to_string())?;
                    print_op_summaries(&res, json);
                } else {
                    let repo_name = resolve_repo_name(&root_path, repo.as_deref(), eff_live)?;
                    let res = repo_client_install_or_upgrade(
                        &root_path,
                        &repo_name,
                        &archives,
                        &opts,
                        now,
                        true,
                    )
                    .map_err(|e| e.to_string())?;
                    print_op_summaries(&res, json);
                }
            }
        }
        Commands::FullUpgrade {
            root,
            repo,
            pubkey,
            allow_unsigned,
            allow_privileged_bits,
            dry_run,
            allow_live_root,
            json,
        } => {
            execute_system_upgrade(
                root,
                repo,
                pubkey,
                true,
                dry_run,
                allow_unsigned,
                allow_privileged_bits,
                allow_live_root,
                now,
                json,
            )?;
        }
        Commands::Search {
            query,
            root,
            repo,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let repo_name = resolve_repo_name(&root_path, repo.as_deref(), eff_live)?;
            let hits = repo_client_search(&root_path, &repo_name, query.as_deref(), eff_live)
                .map_err(|e| format!("{e} (try running 'sudo furpkg update' first)"))?;
            if json {
                println!("{}", serde_json::to_string_pretty(&hits).unwrap());
            } else if hits.is_empty() {
                println!("No matching packages found in repository '{repo_name}'.");
            } else {
                for p in hits {
                    println!(
                        "{}\t{}-{}\t{}\t{}",
                        p.name, p.version, p.release, p.architecture, p.description
                    );
                }
            }
        }
        Commands::Remove {
            root,
            names,
            preserve_modified,
            force_remove_modified,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let opts = TxOptions {
                allow_live_root: eff_live,
                preserve_modified,
                force_remove_modified,
                ..Default::default()
            };
            let res = remove_packages(&root_path, &names, &opts).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&res).unwrap());
            } else {
                for s in res {
                    println!(
                        "REMOVED {} ({:?}, removed_files={}, preserved={})",
                        s.package_name,
                        s.old_version,
                        s.files_affected,
                        s.preserved_files.len()
                    );
                }
            }
        }
        Commands::List {
            root,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let conn = open_db(&root_path, eff_live).map_err(|e| e.to_string())?;
            let pkgs = list_packages(&conn).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&pkgs).unwrap());
            } else {
                for p in pkgs {
                    println!("{}\t{}-{}\t{}", p.name, p.version, p.release, p.architecture);
                }
            }
        }
        Commands::Info {
            root,
            name,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let conn = open_db(&root_path, eff_live).map_err(|e| e.to_string())?;
            let pkg = get_package(&conn, &name)
                .map_err(|e| e.to_string())?
                .ok_or_else(|| format!("package '{name}' is not installed"))?;
            let files = get_package_files(&conn, &name).map_err(|e| e.to_string())?;
            if json {
                let doc = serde_json::json!({ "package": pkg, "files": files });
                println!("{}", serde_json::to_string_pretty(&doc).unwrap());
            } else {
                println!("Package: {}", pkg.package_id());
                println!("License: {}", pkg.license);
                println!("Installed At: {}", pkg.installed_at_utc);
                println!("Archive SHA-256: {}", pkg.archive_sha256);
                println!("Dependencies: {:?}", pkg.dependencies);
                println!("Owned Files: {}", files.len());
            }
        }
        Commands::VerifyInstalled {
            root,
            name,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let rep = verify_installed(&root_path, name.as_deref(), eff_live)
                .map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else if rep.passed {
                println!(
                    "VERIFY-INSTALLED PASS: packages={}, files={}",
                    rep.packages_checked, rep.files_checked
                );
            } else {
                eprintln!(
                    "VERIFY-INSTALLED FAIL: packages={}, files={}, issues={}",
                    rep.packages_checked,
                    rep.files_checked,
                    rep.issues.len()
                );
                for iss in &rep.issues {
                    eprintln!("  [FAIL] {}: {} -> {}", iss.package_name, iss.path, iss.issue);
                }
            }
            if !rep.passed {
                return Err("installed package verification failed".to_string());
            }
        }
        Commands::Recover {
            root,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let rep = recover_root(&root_path, eff_live).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else {
                println!(
                    "RECOVER: recovered={} tx={:?} resolution={}",
                    rep.recovered, rep.tx_id, rep.resolution
                );
            }
        }
        Commands::Keygen {
            private_out,
            public_out,
        } => {
            let kid =
                generate_ed25519_keypair(&private_out, &public_out).map_err(|e| e.to_string())?;
            println!(
                "GENERATED Ed25519 dev keypair key_id={} private={} public={}",
                kid,
                private_out.display(),
                public_out.display()
            );
        }
        Commands::RepoAdd {
            root,
            name,
            url,
            trusted_root,
            allow_live_root,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let cfg = repo_client_add(&root_path, &name, &url, &trusted_root, eff_live)
                .map_err(|e| e.to_string())?;
            println!("ADDED REPO '{}' -> {}", cfg.name, cfg.url);
        }
        Commands::RepoSync {
            root,
            name,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let rep =
                repo_client_sync(&root_path, &name, now, eff_live).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else {
                println!(
                    "SYNCED '{}' (root=v{}, timestamp=v{}, snapshot=v{}, targets=v{}, packages={})",
                    rep.repo_name,
                    rep.root_version,
                    rep.timestamp_version,
                    rep.snapshot_version,
                    rep.targets_version,
                    rep.package_count
                );
            }
        }
        Commands::RepoSearch {
            root,
            name,
            query,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, _) = resolve_root(root, allow_live_root);
            let hits = repo_client_search(&root_path, &name, query.as_deref(), eff_live)
                .map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&hits).unwrap());
            } else {
                for p in hits {
                    println!("{}\t{}-{}\t{}\t{}", p.name, p.version, p.release, p.architecture, p.description);
                }
            }
        }
        Commands::RepoInstall {
            root,
            name,
            packages,
            upgrade,
            pubkey,
            allow_live_root,
            json,
        } => {
            let (root_path, eff_live, is_def) = resolve_root(root, allow_live_root);
            let opts = TxOptions {
                allow_live_root: eff_live,
                verifying_key_hex: resolve_pubkey_hex(&root_path, pubkey.as_ref(), false, is_def)?,
                ..Default::default()
            };
            let res = repo_client_install_or_upgrade(
                &root_path, &name, &packages, &opts, now, upgrade,
            )
            .map_err(|e| e.to_string())?;
            print_op_summaries(&res, json);
        }
    }
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("ERROR: {msg}");
            if msg.contains("Permission denied") {
                eprintln!("HINT: Run with root privileges, e.g. 'sudo furpkg ...'");
            }
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_archive_arg_does_not_shadow_repo_names_in_cwd() {
        // Even if a file named "htop" exists on disk, bare package names are NEVER local archives
        assert!(!is_local_archive_arg("htop"));
        assert!(!is_local_archive_arg("Cargo.toml"));
        assert!(is_local_archive_arg("htop-3.4-1-x86_64.fur"));
        assert!(is_local_archive_arg("./htop"));
        assert!(is_local_archive_arg("/tmp/htop"));
        assert!(is_local_archive_arg("dir/pkg"));
    }

    #[test]
    fn resolve_pubkey_loads_from_explicit_root_and_fails_closed_when_missing() {
        let base = std::env::temp_dir().join(format!("furpkg-test-pk-{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        fs::create_dir_all(&base).unwrap();

        // Missing key without --allow-unsigned must fail closed
        assert!(resolve_pubkey_hex(&base, None, false, false).is_err());
        // Missing key WITH --allow-unsigned returns Ok(None)
        assert_eq!(resolve_pubkey_hex(&base, None, true, false).unwrap(), None);

        // Key inside explicit --root's etc/furpkg/dev-pkg.pub is automatically loaded!
        let priv_p = base.join("priv.key");
        let pub_p = base.join("etc/furpkg/dev-pkg.pub");
        generate_ed25519_keypair(&priv_p, &pub_p).unwrap();
        let expected = load_key_file(&pub_p).unwrap().key_hex;
        let resolved = resolve_pubkey_hex(&base, None, false, false).unwrap();
        assert_eq!(resolved, Some(expected));

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn inspect_signed_status_distinguishes_unverified_from_verified() {
        assert_eq!(format_inspect_signed_status(false, false), "false");
        assert_eq!(format_inspect_signed_status(false, true), "false");
        assert_eq!(
            format_inspect_signed_status(true, false),
            "present (unverified; pass --pubkey to verify)"
        );
        assert_eq!(format_inspect_signed_status(true, true), "verified");
    }
}
