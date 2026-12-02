use clap::{Parser, Subcommand};
use libfur::{
    generate_ed25519_keypair, get_package, get_package_files, init_root, install_packages,
    list_packages, load_key_file, open_db, pack_package, recover_root, remove_packages,
    upgrade_packages, verify_installed, verify_package, ArchiveLimits, FurInfo, TxOptions,
    VerifyOptions,
};
use std::fs;
use std::path::PathBuf;
use std::process::ExitCode;

#[derive(Parser)]
#[command(name = "furpkg", version, about = "Furrbyte Linux native package manager")]
struct Cli {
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
    /// Install one or more .fur packages into an initialized root
    Install {
        #[arg(long)]
        root: PathBuf,
        #[arg(required = true)]
        archives: Vec<PathBuf>,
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
    /// Upgrade (or install) one or more .fur packages with config preservation and rollback safety
    Upgrade {
        #[arg(long)]
        root: PathBuf,
        #[arg(required = true)]
        archives: Vec<PathBuf>,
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
    /// Remove one or more installed packages
    Remove {
        #[arg(long)]
        root: PathBuf,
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
        root: PathBuf,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Show detailed metadata and owned files for an installed package
    Info {
        #[arg(long)]
        root: PathBuf,
        name: String,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Verify on-disk hashes, types, and symlinks of installed packages against state.db
    VerifyInstalled {
        #[arg(long)]
        root: PathBuf,
        name: Option<String>,
        #[arg(long)]
        allow_live_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Recover an interrupted transaction using the write-ahead filesystem journal
    Recover {
        #[arg(long)]
        root: PathBuf,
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

fn run() -> Result<(), String> {
    let cli = Cli::parse();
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
            let vopts = VerifyOptions {
                allow_unsigned: allow_unsigned || pubkey.is_none(),
                verifying_key_hex: load_pubkey_hex(pubkey.as_ref())?,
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
                println!("Signed: {}", pkg.signature.is_some());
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
            archives,
            allow_unsigned,
            pubkey,
            allow_privileged_bits,
            allow_live_root,
            json,
        } => {
            let opts = TxOptions {
                allow_live_root,
                allow_unsigned,
                verifying_key_hex: load_pubkey_hex(pubkey.as_ref())?,
                allow_privileged_bits,
                preserve_modified: false,
                force_remove_modified: false,
            };
            let limits = ArchiveLimits {
                allow_privileged_bits,
                ..Default::default()
            };
            let res =
                install_packages(&root, &archives, &opts, limits).map_err(|e| e.to_string())?;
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
        }
        Commands::Upgrade {
            root,
            archives,
            allow_unsigned,
            pubkey,
            allow_privileged_bits,
            allow_live_root,
            json,
        } => {
            let opts = TxOptions {
                allow_live_root,
                allow_unsigned,
                verifying_key_hex: load_pubkey_hex(pubkey.as_ref())?,
                allow_privileged_bits,
                preserve_modified: false,
                force_remove_modified: false,
            };
            let limits = ArchiveLimits {
                allow_privileged_bits,
                ..Default::default()
            };
            let res =
                upgrade_packages(&root, &archives, &opts, limits).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&res).unwrap());
            } else {
                for s in res {
                    println!(
                        "UPGRADED {} ({:?} -> {:?}, files={})",
                        s.package_name, s.old_version, s.new_version, s.files_affected
                    );
                    for n in s.config_notices {
                        println!("  [CONFIG] {n}");
                    }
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
            let opts = TxOptions {
                allow_live_root,
                preserve_modified,
                force_remove_modified,
                ..Default::default()
            };
            let res = remove_packages(&root, &names, &opts).map_err(|e| e.to_string())?;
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
            let conn = open_db(&root, allow_live_root).map_err(|e| e.to_string())?;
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
            let conn = open_db(&root, allow_live_root).map_err(|e| e.to_string())?;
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
            let rep = verify_installed(&root, name.as_deref(), allow_live_root)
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
            let rep = recover_root(&root, allow_live_root).map_err(|e| e.to_string())?;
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
    }
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("ERROR: {msg}");
            ExitCode::from(2)
        }
    }
}
