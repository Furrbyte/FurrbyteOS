use chrono::{DateTime, Utc};
use clap::{Parser, Subcommand};
use libfur::archive::{load_key_file, VerifyOptions};
use libfur::repo::{
    repo_add_packages, repo_init_with_force, repo_refresh, repo_rotate_root, repo_verify_dir,
    RepoRefreshOptions,
};
use std::path::PathBuf;
use std::process::ExitCode;

#[derive(Parser)]
#[command(name = "furrepo", version, about = "Furrbyte Linux TUF v1.0.31 signed repository tool")]
struct Cli {
    /// Override current UTC clock (RFC3339) for deterministic expiration testing
    #[cfg(any(test, feature = "test-clock"))]
    #[arg(long, global = true)]
    now_utc: Option<String>,

    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    /// Initialize a new TUF v1.0.31 repository and generate local role keys outside Git
    Init {
        #[arg(long)]
        repo_dir: PathBuf,
        #[arg(long)]
        key_dir: PathBuf,
        /// Back up and overwrite existing repository metadata and role keys
        #[arg(long)]
        force: bool,
        #[arg(long)]
        json: bool,
    },
    /// Verify and add one or more .fur packages to the repository, publishing metadata atomically
    Add {
        #[arg(long)]
        repo_dir: PathBuf,
        #[arg(long)]
        key_dir: PathBuf,
        #[arg(long = "package", required = true)]
        packages: Vec<PathBuf>,
        #[arg(long)]
        pkg_pubkey: Option<PathBuf>,
        #[arg(long)]
        allow_unsigned_pkg: bool,
        #[arg(long)]
        allow_privileged_bits: bool,
        #[arg(long)]
        json: bool,
    },
    /// Verify repository metadata and all target .fur digests against a trusted root.json
    Verify {
        #[arg(long)]
        repo_dir: PathBuf,
        #[arg(long)]
        trusted_root: PathBuf,
        #[arg(long)]
        json: bool,
    },
    /// Refresh expiring TUF metadata (always bumps timestamp; optionally snapshot/targets/root)
    Refresh {
        #[arg(long)]
        repo_dir: PathBuf,
        #[arg(long)]
        key_dir: PathBuf,
        /// Also bump and re-sign snapshot.json
        #[arg(long)]
        snapshot: bool,
        /// Also bump and re-sign targets.json (implies --snapshot)
        #[arg(long)]
        targets: bool,
        /// Re-sign root.json with the current root key to extend its expiry without rotating keys
        #[arg(long)]
        resign_root: bool,
        #[arg(long)]
        json: bool,
    },
    /// Rotate the repository root Ed25519 key (produces <N+1>.root.json signed by old & new keys)
    RotateRoot {
        #[arg(long)]
        repo_dir: PathBuf,
        #[arg(long)]
        key_dir: PathBuf,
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

fn run() -> Result<(), String> {
    let cli = Cli::parse();
    #[cfg(any(test, feature = "test-clock"))]
    let now = resolve_now(cli.now_utc.as_deref())?;
    #[cfg(not(any(test, feature = "test-clock")))]
    let now = resolve_now()?;

    match cli.command {
        Commands::Init {
            repo_dir,
            key_dir,
            force,
            json,
        } => {
            let rep = repo_init_with_force(&repo_dir, &key_dir, now, force)
                .map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else {
                println!(
                    "INITIALIZED TUF v1.0.31 repo at {} (root=v{}, targets=v{}, snapshot=v{}, timestamp=v{})",
                    rep.repo_dir, rep.root_version, rep.targets_version, rep.snapshot_version, rep.timestamp_version
                );
            }
        }
        Commands::Add {
            repo_dir,
            key_dir,
            packages,
            pkg_pubkey,
            allow_unsigned_pkg,
            allow_privileged_bits,
            json,
        } => {
            let verifying_key_hex = match &pkg_pubkey {
                Some(p) => Some(load_key_file(p).map_err(|e| e.to_string())?.key_hex),
                None => None,
            };
            let vopts = VerifyOptions {
                allow_unsigned: allow_unsigned_pkg,
                verifying_key_hex,
                allow_privileged_bits,
            };
            let rep = repo_add_packages(&repo_dir, &key_dir, &packages, &vopts, now)
                .map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else {
                println!(
                    "PUBLISHED {} (packages={}, targets=v{}, snapshot=v{}, timestamp=v{})",
                    rep.repo_dir,
                    rep.package_count,
                    rep.targets_version,
                    rep.snapshot_version,
                    rep.timestamp_version
                );
            }
        }
        Commands::Verify {
            repo_dir,
            trusted_root,
            json,
        } => {
            let rep =
                repo_verify_dir(&repo_dir, &trusted_root, now).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else {
                println!(
                    "REPO VERIFY PASS: root=v{}, targets=v{}, snapshot=v{}, timestamp=v{}, packages={}",
                    rep.root_version,
                    rep.targets_version,
                    rep.snapshot_version,
                    rep.timestamp_version,
                    rep.package_count
                );
            }
        }
        Commands::Refresh {
            repo_dir,
            key_dir,
            snapshot,
            targets,
            resign_root,
            json,
        } => {
            let opts = RepoRefreshOptions {
                refresh_snapshot: snapshot || targets,
                refresh_targets: targets,
                resign_root,
            };
            let rep = repo_refresh(&repo_dir, &key_dir, opts, now).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else {
                println!(
                    "REFRESHED {} (root=v{}, targets=v{}, snapshot=v{}, timestamp=v{}, packages={})",
                    rep.repo_dir,
                    rep.root_version,
                    rep.targets_version,
                    rep.snapshot_version,
                    rep.timestamp_version,
                    rep.package_count
                );
            }
        }
        Commands::RotateRoot {
            repo_dir,
            key_dir,
            json,
        } => {
            let rep = repo_rotate_root(&repo_dir, &key_dir, now).map_err(|e| e.to_string())?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep).unwrap());
            } else {
                println!(
                    "ROTATED ROOT: {} -> root=v{}",
                    rep.repo_dir, rep.root_version
                );
            }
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
