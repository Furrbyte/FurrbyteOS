use clap::{Parser, Subcommand};
use furrbyte_installer::{
    build_install_plan, execute_install, probe_block_device, InstallRequest,
};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

#[derive(Parser)]
#[command(name = "furrbyte-installer", about = "Furrbyte Linux UEFI/LUKS2/Btrfs installer backend")]
struct Cli {
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Inspect a block device (read-only) and print JSON metadata (serial, size, mount status)
    Probe {
        #[arg(long)]
        device: String,
    },
    /// Validate target identity and generate a deterministic JSON install plan (zero disk writes)
    Plan {
        #[arg(long)]
        target_device: String,
        #[arg(long)]
        expect_serial: String,
        #[arg(long)]
        expect_size_bytes: u64,
        #[arg(long, default_value = "furrbyte")]
        hostname: String,
        #[arg(long, default_value = "furuser")]
        username: String,
        #[arg(long, default_value = "UTC")]
        timezone: String,
        #[arg(long, default_value = "en_US.UTF-8")]
        locale: String,
        #[arg(long)]
        packages_dir: PathBuf,
        #[arg(long)]
        pubkey: PathBuf,
        #[arg(long)]
        initramfs: Option<PathBuf>,
        #[arg(long, default_value_t = 512)]
        esp_mib: u64,
        #[arg(long)]
        luks_passphrase: String,
    },
    /// Execute Furrbyte installation (supports --dry-run; destructive mode requires --confirm-destructive-format)
    Install {
        #[arg(long)]
        target_device: String,
        #[arg(long)]
        expect_serial: String,
        #[arg(long)]
        expect_size_bytes: u64,
        #[arg(long, default_value = "furrbyte")]
        hostname: String,
        #[arg(long, default_value = "furuser")]
        username: String,
        #[arg(long, default_value = "furrbyte")]
        user_password: String,
        #[arg(long, default_value = "furrbyte-root")]
        root_password: String,
        #[arg(long)]
        luks_passphrase: String,
        #[arg(long, default_value = "UTC")]
        timezone: String,
        #[arg(long, default_value = "en_US.UTF-8")]
        locale: String,
        #[arg(long)]
        packages_dir: PathBuf,
        #[arg(long)]
        pubkey: PathBuf,
        #[arg(long)]
        initramfs: Option<PathBuf>,
        #[arg(long, default_value_t = 512)]
        esp_mib: u64,
        #[arg(long)]
        dry_run: bool,
        #[arg(long)]
        confirm_destructive_format: bool,
        #[arg(long)]
        report_out: Option<PathBuf>,
    },
}

fn run(cli: Cli) -> Result<String, Box<dyn std::error::Error>> {
    let sys_block = Path::new("/sys/block");
    let proc_mounts = Path::new("/proc/mounts");

    match cli.cmd {
        Cmd::Probe { device } => {
            let info = probe_block_device(&device, sys_block, proc_mounts)?;
            Ok(serde_json::to_string_pretty(&info)?)
        }
        Cmd::Plan {
            target_device,
            expect_serial,
            expect_size_bytes,
            hostname,
            username,
            timezone,
            locale,
            packages_dir,
            pubkey,
            initramfs,
            esp_mib,
            luks_passphrase,
        } => {
            let req = InstallRequest {
                target_device,
                expect_serial,
                expect_size_bytes,
                hostname,
                username,
                user_password: String::new(),
                root_password: String::new(),
                luks_passphrase,
                timezone,
                locale,
                packages_dir,
                pubkey_path: pubkey,
                initramfs_path: initramfs,
                esp_mib,
                dry_run: true,
                confirm_destructive_format: false,
            };
            let plan = build_install_plan(&req, sys_block, proc_mounts)?;
            Ok(serde_json::to_string_pretty(&plan)?)
        }
        Cmd::Install {
            target_device,
            expect_serial,
            expect_size_bytes,
            hostname,
            username,
            user_password,
            root_password,
            luks_passphrase,
            timezone,
            locale,
            packages_dir,
            pubkey,
            initramfs,
            esp_mib,
            dry_run,
            confirm_destructive_format,
            report_out,
        } => {
            let req = InstallRequest {
                target_device,
                expect_serial,
                expect_size_bytes,
                hostname,
                username,
                user_password,
                root_password,
                luks_passphrase,
                timezone,
                locale,
                packages_dir,
                pubkey_path: pubkey,
                initramfs_path: initramfs,
                esp_mib,
                dry_run,
                confirm_destructive_format,
            };
            let report = execute_install(&req, sys_block, proc_mounts)?;
            let json = serde_json::to_string_pretty(&report)?;
            if let Some(p) = report_out {
                std::fs::write(p, format!("{json}\n"))?;
            }
            Ok(json)
        }
    }
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    match run(cli) {
        Ok(out) => {
            println!("{out}");
            ExitCode::SUCCESS
        }
        Err(e) => {
            eprintln!("ERROR: {e}");
            ExitCode::from(2)
        }
    }
}
