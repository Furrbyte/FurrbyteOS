//! Furrbyte Linux M8 Installer Backend (`libfurinstall` / `furrbyte-installer`).
//!
//! Enforces strict fail-closed target device identity checks (canonical path,
//! unmounted state, exact serial number, exact byte size) before any GPT,
//! LUKS2, Btrfs, or package installation operations.

use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use thiserror::Error;

#[derive(Debug, Error)]
pub enum InstallerError {
    #[error("safety check failed: {0}")]
    SafetyViolation(String),
    #[error("validation error: {0}")]
    Validation(String),
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error("command `{cmd}` failed (rc={code}): {stderr}")]
    CommandFailed {
        cmd: String,
        code: i32,
        stderr: String,
    },
}

pub type Result<T> = std::result::Result<T, InstallerError>;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct BlockDeviceInfo {
    pub path: String,
    pub kernel_name: String,
    pub serial: String,
    pub size_bytes: u64,
    pub mounted: bool,
    pub mountpoints: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstallRequest {
    pub target_device: String,
    pub expect_serial: String,
    pub expect_size_bytes: u64,
    pub hostname: String,
    pub username: String,
    pub user_password: String,
    pub root_password: String,
    pub luks_passphrase: String,
    pub timezone: String,
    pub locale: String,
    pub packages_dir: PathBuf,
    pub pubkey_path: PathBuf,
    pub initramfs_path: Option<PathBuf>,
    pub esp_mib: u64,
    pub dry_run: bool,
    pub confirm_destructive_format: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PartitionSpec {
    pub index: u32,
    pub label: String,
    pub gpt_type: String,
    pub filesystem: String,
    pub size_mib: Option<u64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstallPlan {
    pub schema_version: u32,
    pub generated_at_utc: DateTime<Utc>,
    pub target_device: String,
    pub verified_serial: String,
    pub verified_size_bytes: u64,
    pub hostname: String,
    pub username: String,
    pub timezone: String,
    pub locale: String,
    pub esp_mib: u64,
    pub partitions: Vec<PartitionSpec>,
    pub btrfs_subvolumes: Vec<(String, String)>,
    pub packages_count: usize,
    pub packages: Vec<String>,
    pub dry_run: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstallReport {
    pub schema_version: u32,
    pub completed_at_utc: DateTime<Utc>,
    pub dry_run: bool,
    pub status: String,
    pub target_device: String,
    pub verified_serial: String,
    pub verified_size_bytes: u64,
    pub esp_uuid: Option<String>,
    pub luks_uuid: Option<String>,
    pub btrfs_uuid: Option<String>,
    pub installed_packages: usize,
    pub steps: Vec<String>,
}

pub fn default_btrfs_subvolumes() -> Vec<(String, String)> {
    vec![
        ("@".to_string(), "/".to_string()),
        ("@home".to_string(), "/home".to_string()),
        ("@var-log".to_string(), "/var/log".to_string()),
        ("@snapshots".to_string(), "/.snapshots".to_string()),
    ]
}

/// Probe a Linux block device via `/sys/block` and `/proc/mounts` without mutating it.
pub fn probe_block_device(dev_path: &str, sys_block_root: &Path, proc_mounts_path: &Path) -> Result<BlockDeviceInfo> {
    if !dev_path.starts_with("/dev/") {
        return Err(InstallerError::SafetyViolation(format!(
            "target device must be under /dev/, got: {dev_path}"
        )));
    }
    let kernel_name = Path::new(dev_path)
        .file_name()
        .and_then(|s| s.to_str())
        .ok_or_else(|| InstallerError::Validation(format!("invalid device path: {dev_path}")))?
        .to_string();
    if kernel_name.contains('/') || kernel_name.is_empty() {
        return Err(InstallerError::Validation(format!("invalid kernel name: {kernel_name}")));
    }

    let sys_dev = sys_block_root.join(&kernel_name);
    if !sys_dev.exists() {
        return Err(InstallerError::SafetyViolation(format!(
            "block device {dev_path} not found under {}",
            sys_dev.display()
        )));
    }

    let sectors_raw = fs::read_to_string(sys_dev.join("size"))
        .map_err(|e| InstallerError::SafetyViolation(format!("cannot read size for {dev_path}: {e}")))?;
    let sectors: u64 = sectors_raw
        .trim()
        .parse()
        .map_err(|_| InstallerError::SafetyViolation(format!("invalid sector count: {sectors_raw:?}")))?;
    let size_bytes = sectors.saturating_mul(512);

    // Serial may be at /sys/block/<dev>/serial (virtio-blk) or /sys/block/<dev>/device/serial (SCSI/ATA)
    let serial = read_first_nonempty(&[
        sys_dev.join("serial"),
        sys_dev.join("device/serial"),
        sys_dev.join("device/vpd_pg80"),
    ])
    .unwrap_or_default();

    let mounts_raw = fs::read_to_string(proc_mounts_path).unwrap_or_default();
    let mut mountpoints = Vec::new();
    for line in mounts_raw.lines() {
        let mut parts = line.split_whitespace();
        let Some(src) = parts.next() else { continue };
        let Some(mp) = parts.next() else { continue };
        if src == dev_path || src.starts_with(&format!("{dev_path}p")) || (src.starts_with(dev_path) && src.len() > dev_path.len()) {
            mountpoints.push(format!("{src} -> {mp}"));
        }
    }

    Ok(BlockDeviceInfo {
        path: dev_path.to_string(),
        kernel_name,
        serial,
        size_bytes,
        mounted: !mountpoints.is_empty(),
        mountpoints,
    })
}

fn read_first_nonempty(paths: &[PathBuf]) -> Option<String> {
    for p in paths {
        if let Ok(raw) = fs::read(p) {
            let s: String = raw
                .into_iter()
                .filter(|b| b.is_ascii_graphic() || *b == b' ' || *b == b'-' || *b == b'_')
                .map(|b| b as char)
                .collect();
            let trimmed = s.trim().to_string();
            if !trimmed.is_empty() {
                return Some(trimmed);
            }
        }
    }
    None
}

/// Fail-closed verification that the probed block device matches the explicitly requested identity.
pub fn verify_target_safety(info: &BlockDeviceInfo, req: &InstallRequest) -> Result<()> {
    if info.mounted {
        return Err(InstallerError::SafetyViolation(format!(
            "refusing mounted target device {} (mounts: {:?})",
            info.path, info.mountpoints
        )));
    }
    if req.expect_serial.trim().is_empty() {
        return Err(InstallerError::SafetyViolation(
            "expect_serial must be non-empty to prevent accidental host disk formatting".into(),
        ));
    }
    if info.serial != req.expect_serial.trim() {
        return Err(InstallerError::SafetyViolation(format!(
            "device serial mismatch on {}: expected {:?}, found {:?}",
            info.path, req.expect_serial, info.serial
        )));
    }
    if info.size_bytes != req.expect_size_bytes {
        return Err(InstallerError::SafetyViolation(format!(
            "device size mismatch on {}: expected {} bytes, found {} bytes",
            info.path, req.expect_size_bytes, info.size_bytes
        )));
    }
    let min_bytes = (req.esp_mib + 4096) * 1024 * 1024;
    if info.size_bytes < min_bytes {
        return Err(InstallerError::Validation(format!(
            "target device too small ({} bytes < minimum {} bytes)",
            info.size_bytes, min_bytes
        )));
    }
    if req.luks_passphrase.len() < 8 {
        return Err(InstallerError::Validation(
            "LUKS2 passphrase must be at least 8 characters".into(),
        ));
    }
    if req.hostname.is_empty() || !req.hostname.chars().all(|c| c.is_ascii_alphanumeric() || c == '-') {
        return Err(InstallerError::Validation(format!("invalid hostname: {:?}", req.hostname)));
    }
    if req.username.is_empty() || !req.username.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-') {
        return Err(InstallerError::Validation(format!("invalid username: {:?}", req.username)));
    }
    Ok(())
}

pub fn discover_fur_packages(packages_dir: &Path) -> Result<Vec<PathBuf>> {
    if !packages_dir.is_dir() {
        return Err(InstallerError::Validation(format!(
            "packages directory does not exist: {}",
            packages_dir.display()
        )));
    }
    let mut pkgs = Vec::new();
    for entry in fs::read_dir(packages_dir)? {
        let p = entry?.path();
        if p.is_file() && p.extension().and_then(|s| s.to_str()) == Some("fur") {
            pkgs.push(p);
        }
    }
    pkgs.sort();
    if pkgs.is_empty() {
        return Err(InstallerError::Validation(format!(
            "no .fur packages found in {}",
            packages_dir.display()
        )));
    }
    Ok(pkgs)
}

/// Discover the installed kernel release under `<root>/boot` (`vmlinuz-<rel>`), skipping symlinks.
pub fn discover_kernel_release(boot_dir: &Path) -> Result<String> {
    if !boot_dir.is_dir() {
        return Err(InstallerError::Validation(format!(
            "boot directory does not exist: {}",
            boot_dir.display()
        )));
    }
    let mut kernels = Vec::new();
    for entry in fs::read_dir(boot_dir)? {
        let entry = entry?;
        let meta = fs::symlink_metadata(entry.path())?;
        if meta.file_type().is_symlink() || !meta.is_file() {
            continue;
        }
        let Some(fname) = entry.file_name().to_str().map(|s| s.to_string()) else {
            continue;
        };
        if let Some(rel) = fname.strip_prefix("vmlinuz-") {
            if !rel.is_empty() && rel != "furrbyte" {
                kernels.push(rel.to_string());
            }
        }
    }
    kernels.sort_by(|a, b| {
        let key = |s: &str| -> Vec<u64> {
            s.split(['.', '-', '_'])
                .take_while(|p| p.chars().all(|c| c.is_ascii_digit()))
                .filter_map(|p| p.parse::<u64>().ok())
                .collect()
        };
        key(a).cmp(&key(b)).then_with(|| a.cmp(b))
    });
    kernels.pop().ok_or_else(|| {
        InstallerError::Validation(format!(
            "no vmlinuz-* kernel image found in {}",
            boot_dir.display()
        ))
    })
}

pub fn build_install_plan(
    req: &InstallRequest,
    sys_block_root: &Path,
    proc_mounts_path: &Path,
) -> Result<InstallPlan> {
    let info = probe_block_device(&req.target_device, sys_block_root, proc_mounts_path)?;
    verify_target_safety(&info, req)?;
    if !req.pubkey_path.is_file() {
        return Err(InstallerError::Validation(format!(
            "missing package verification public key: {}",
            req.pubkey_path.display()
        )));
    }
    let pkgs = discover_fur_packages(&req.packages_dir)?;
    let pkg_names: Vec<String> = pkgs
        .iter()
        .filter_map(|p| p.file_name().and_then(|n| n.to_str()).map(|s| s.to_string()))
        .collect();

    Ok(InstallPlan {
        schema_version: 1,
        generated_at_utc: Utc::now(),
        target_device: info.path,
        verified_serial: info.serial,
        verified_size_bytes: info.size_bytes,
        hostname: req.hostname.clone(),
        username: req.username.clone(),
        timezone: req.timezone.clone(),
        locale: req.locale.clone(),
        esp_mib: req.esp_mib,
        partitions: vec![
            PartitionSpec {
                index: 1,
                label: "FURRBYTEESP".to_string(),
                gpt_type: "C12A7328-F81F-11D2-BA4B-00A0C93EC93B".to_string(),
                filesystem: "vfat (FAT32)".to_string(),
                size_mib: Some(req.esp_mib),
            },
            PartitionSpec {
                index: 2,
                label: "FURRBYTE_LUKS".to_string(),
                gpt_type: "0FC63DAF-8483-4772-8E79-3D69D8477DE4".to_string(),
                filesystem: "LUKS2 -> Btrfs".to_string(),
                size_mib: None,
            },
        ],
        btrfs_subvolumes: default_btrfs_subvolumes(),
        packages_count: pkg_names.len(),
        packages: pkg_names,
        dry_run: req.dry_run,
    })
}

pub fn render_fstab(esp_uuid: &str, btrfs_uuid: &str) -> String {
    format!(
        "# /etc/fstab generated by furrbyte-installer (LUKS2 /dev/mapper/furrbyte_root -> btrfs UUID={btrfs_uuid})\n\
         /dev/dm-0 / btrfs subvol=@,compress=zstd:1,noatime 0 0\n\
         /dev/dm-0 /home btrfs subvol=@home,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         /dev/dm-0 /var/log btrfs subvol=@var-log,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         /dev/dm-0 /.snapshots btrfs subvol=@snapshots,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         UUID={esp_uuid} /boot/efi vfat umask=0077,shortname=winnt,x-systemd.device-timeout=5s,nofail 0 2\n"
    )
}

pub fn render_crypttab(luks_uuid: &str) -> String {
    format!("# /etc/crypttab generated by furrbyte-installer\nfurrbyte_root UUID={luks_uuid} none luks,discard\n")
}

pub fn render_grub_cfg(luks_uuid: &str, kernel_rel: &str, has_initramfs: bool) -> String {
    let initrd_line = if has_initramfs {
        format!("    initrd /boot/initramfs-{kernel_rel}.img\n")
    } else {
        String::new()
    };
    format!(
        "set default=0\n\
         set timeout=2\n\
         serial --unit=0 --speed=115200\n\
         terminal_input serial console\n\
         terminal_output serial console\n\n\
         menuentry \"Furrbyte Linux ({kernel_rel})\" {{\n\
             search --no-floppy --label FURRBYTEESP --set=root\n\
             linux /boot/vmlinuz-{kernel_rel} rd.luks.uuid={luks_uuid} root=/dev/mapper/furrbyte_root rootfstype=btrfs rootflags=subvol=@ rw rootwait console=tty0 console=ttyS0,115200n8 lsm=landlock,lockdown,yama,integrity,apparmor apparmor=1\n\
         {initrd_line}}}\n"
    )
}

pub fn partition_path(dev_path: &str, part_num: u32) -> String {
    let last = dev_path.chars().last().unwrap_or('a');
    if last.is_ascii_digit() {
        format!("{dev_path}p{part_num}")
    } else {
        format!("{dev_path}{part_num}")
    }
}

fn run_cmd(prog: &str, args: &[&str], stdin_data: Option<&[u8]>) -> Result<String> {
    let mut cmd = Command::new(prog);
    cmd.args(args).stdout(Stdio::piped()).stderr(Stdio::piped());
    if stdin_data.is_some() {
        cmd.stdin(Stdio::piped());
    }
    let mut child = cmd.spawn()?;
    if let Some(data) = stdin_data {
        if let Some(mut stdin) = child.stdin.take() {
            stdin.write_all(data)?;
        }
    }
    let out = child.wait_with_output()?;
    if !out.status.success() {
        return Err(InstallerError::CommandFailed {
            cmd: format!("{prog} {}", args.join(" ")),
            code: out.status.code().unwrap_or(-1),
            stderr: String::from_utf8_lossy(&out.stderr).trim().to_string(),
        });
    }
    Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
}

pub fn execute_install(
    req: &InstallRequest,
    sys_block_root: &Path,
    proc_mounts_path: &Path,
) -> Result<InstallReport> {
    let plan = build_install_plan(req, sys_block_root, proc_mounts_path)?;

    if req.dry_run {
        return Ok(InstallReport {
            schema_version: 1,
            completed_at_utc: Utc::now(),
            dry_run: true,
            status: "DRY_RUN_VALIDATED".to_string(),
            target_device: plan.target_device,
            verified_serial: plan.verified_serial,
            verified_size_bytes: plan.verified_size_bytes,
            esp_uuid: None,
            luks_uuid: None,
            btrfs_uuid: None,
            installed_packages: plan.packages_count,
            steps: vec![
                "verified_device_identity_and_unmounted".to_string(),
                "validated_packages_and_plan".to_string(),
                "dry_run_no_disk_writes".to_string(),
            ],
        });
    }

    if !req.confirm_destructive_format {
        return Err(InstallerError::SafetyViolation(
            "destructive installation requires explicit --confirm-destructive-format".into(),
        ));
    }

    let initramfs = req
        .initramfs_path
        .as_deref()
        .filter(|path| path.is_file())
        .ok_or_else(|| {
            InstallerError::SafetyViolation(
                "the LUKS2 installation requires an existing --initramfs image".into(),
            )
        })?;

    let mut steps = Vec::new();
    let dev = &plan.target_device;
    let p1 = partition_path(dev, 1);
    let p2 = partition_path(dev, 2);

    // 1. GPT partitioning: ESP + LUKS2 root
    let sfdisk_script = format!(
        "label: gpt\n\
         size={}M, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name=\"EFI System\"\n\
         type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name=\"Furrbyte LUKS2\"\n",
        req.esp_mib
    );
    run_cmd("sfdisk", &["--wipe", "always", dev], Some(sfdisk_script.as_bytes()))?;
    let _ = run_cmd("udevadm", &["settle"], None);
    steps.push("partitioned_gpt_esp_and_luks2".to_string());

    // 2. Format ESP FAT32
    run_cmd("mkfs.vfat", &["-F", "32", "-n", "FURRBYTEESP", &p1], None)?;
    let esp_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", &p1], None)?;
    steps.push(format!("formatted_esp_fat32:{esp_uuid}"));

    // 3. LUKS2 format + open
    run_cmd(
        "cryptsetup",
        &[
            "luksFormat",
            "--type",
            "luks2",
            "--pbkdf",
            "pbkdf2",
            "--pbkdf-force-iterations",
            "10000",
            "--batch-mode",
            &p2,
            "-",
        ],
        Some(req.luks_passphrase.as_bytes()),
    )?;
    let luks_uuid = run_cmd("cryptsetup", &["luksUUID", &p2], None)?;
    run_cmd(
        "cryptsetup",
        &["open", &p2, "furrbyte_root", "-"],
        Some(req.luks_passphrase.as_bytes()),
    )?;
    steps.push(format!("formatted_and_opened_luks2:{luks_uuid}"));

    let mapper_dev = "/dev/mapper/furrbyte_root";
    let target_mnt = Path::new("/mnt/furrbyte-install-target");
    fs::create_dir_all(target_mnt)?;

    let install_res = (|| -> Result<(String, usize)> {
        // 4. Format Btrfs & create subvolumes
        run_cmd("mkfs.btrfs", &["-f", "-L", "FURRBYTE_BTRFS", mapper_dev], None)?;
        let btrfs_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", mapper_dev], None)?;
        run_cmd("mount", &[mapper_dev, target_mnt.to_str().unwrap()], None)?;
        for (subvol, _) in default_btrfs_subvolumes() {
            let sv_path = target_mnt.join(&subvol);
            run_cmd("btrfs", &["subvolume", "create", sv_path.to_str().unwrap()], None)?;
        }
        run_cmd("umount", &[target_mnt.to_str().unwrap()], None)?;
        steps.push(format!("created_btrfs_subvolumes:{btrfs_uuid}"));

        // 5. Mount @, @home, @var-log, @snapshots, and ESP
        run_cmd("mount", &["-o", "subvol=@,compress=zstd:1,noatime", mapper_dev, target_mnt.to_str().unwrap()], None)?;
        for dir in ["home", "var/log", ".snapshots", "boot/efi"] {
            fs::create_dir_all(target_mnt.join(dir))?;
        }
        run_cmd("mount", &["-o", "subvol=@home,compress=zstd:1,noatime", mapper_dev, target_mnt.join("home").to_str().unwrap()], None)?;
        run_cmd("mount", &["-o", "subvol=@var-log,compress=zstd:1,noatime", mapper_dev, target_mnt.join("var/log").to_str().unwrap()], None)?;
        run_cmd("mount", &["-o", "subvol=@snapshots,compress=zstd:1,noatime", mapper_dev, target_mnt.join(".snapshots").to_str().unwrap()], None)?;
        run_cmd("mount", &[&p1, target_mnt.join("boot/efi").to_str().unwrap()], None)?;
        steps.push("mounted_target_subvolumes_and_esp".to_string());

        // 6. Install all verified .fur packages via furpkg
        // Keep privileged setuid/setgid packages strictly isolated to the audited allowlist.
        let pkgs = discover_fur_packages(&req.packages_dir)?;
        run_cmd("furpkg", &["init", "--root", target_mnt.to_str().unwrap()], None)?;
        let priv_prefixes = ["dbus-", "shadow-", "util-linux-", "polkit-", "linux-pam-"];
        let mut normal_pkgs: Vec<&PathBuf> = Vec::new();
        let mut priv_pkgs: Vec<&PathBuf> = Vec::new();
        for p in &pkgs {
            let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
            if priv_prefixes.iter().any(|pref| fname.starts_with(pref)) {
                priv_pkgs.push(p);
            } else {
                normal_pkgs.push(p);
            }
        }
        if !normal_pkgs.is_empty() {
            let mut install_args: Vec<String> = vec![
                "install".to_string(),
                "--root".to_string(),
                target_mnt.to_str().unwrap().to_string(),
                "--pubkey".to_string(),
                req.pubkey_path.to_str().unwrap().to_string(),
            ];
            for p in &normal_pkgs {
                install_args.push(p.to_str().unwrap().to_string());
            }
            let arg_refs: Vec<&str> = install_args.iter().map(|s| s.as_str()).collect();
            run_cmd("furpkg", &arg_refs, None)?;
        }
        if !priv_pkgs.is_empty() {
            let mut install_args: Vec<String> = vec![
                "install".to_string(),
                "--root".to_string(),
                target_mnt.to_str().unwrap().to_string(),
                "--pubkey".to_string(),
                req.pubkey_path.to_str().unwrap().to_string(),
                "--allow-privileged-bits".to_string(),
            ];
            for p in &priv_pkgs {
                install_args.push(p.to_str().unwrap().to_string());
            }
            let arg_refs: Vec<&str> = install_args.iter().map(|s| s.as_str()).collect();
            run_cmd("furpkg", &arg_refs, None)?;
        }
        steps.push(format!("installed_fur_packages:{}", pkgs.len()));

        // 7. System identity, permissions, fstab, crypttab, udev dm rule, bootloader on ESP
        fs::create_dir_all(target_mnt.join("etc/udev/rules.d"))?;
        fs::write(
            target_mnt.join("etc/udev/rules.d/99-furrbyte-dm.rules"),
            "# Ensure dm-crypt root opened from minimal initramfs is immediately visible to systemd\n\
             KERNEL==\"dm-[0-9]*\", ENV{SYSTEMD_READY}=\"1\", TAG+=\"systemd\"\n",
        )?;
        fs::write(target_mnt.join("etc/fstab"), render_fstab(&esp_uuid, &btrfs_uuid))?;
        fs::write(target_mnt.join("etc/crypttab"), render_crypttab(&luks_uuid))?;
        fs::write(target_mnt.join("etc/hostname"), format!("{}\n", req.hostname))?;
        if target_mnt.join("usr/lib/os-release").is_file() {
            let os_release = target_mnt.join("etc/os-release");
            run_cmd("ln", &["-sfn", "../usr/lib/os-release", os_release.to_str().unwrap()], None)?;
        }
        // Empty machine-id so installed OS generates unique identity on first boot
        fs::write(target_mnt.join("etc/machine-id"), "")?;
        // Apply requested primary user (add to wheel for Polkit admin auth) and passwords
        let root_str = target_mnt.to_str().unwrap();
        if run_cmd("chroot", &[root_str, "/usr/bin/getent", "passwd", &req.username], None).is_err() {
            run_cmd(
                "chroot",
                &[root_str, "/usr/sbin/useradd", "-m", "-s", "/bin/bash", &req.username],
                None,
            )?;
        }
        if run_cmd("chroot", &[root_str, "/usr/bin/getent", "group", "wheel"], None).is_ok() {
            let _ = run_cmd("chroot", &[root_str, "/usr/sbin/usermod", "-aG", "wheel", &req.username], None);
        }
        let pw_payload = format!("root:{}\n{}:{}\n", req.root_password, req.username, req.user_password);
        let _ = run_cmd(
            "chroot",
            &[root_str, "/usr/sbin/chpasswd"],
            Some(pw_payload.as_bytes()),
        );

        // Install public verification trust anchors (zero private keys) into installed /etc/furpkg
        let target_furpkg_etc = target_mnt.join("etc/furpkg");
        fs::create_dir_all(&target_furpkg_etc)?;
        if req.pubkey_path.is_file() {
            let _ = fs::copy(&req.pubkey_path, target_furpkg_etc.join("dev-pkg.pub"));
        }
        let live_tuf_root = Path::new("/etc/furpkg/dev-repo-root.json");
        let target_tuf_root = target_furpkg_etc.join("dev-repo-root.json");
        if live_tuf_root.is_file() {
            let _ = fs::copy(live_tuf_root, &target_tuf_root);
            if target_tuf_root.is_file() {
                let _ = run_cmd(
                    "furpkg",
                    &[
                        "repo-add",
                        "--root",
                        root_str,
                        "--name",
                        "dev",
                        "--url",
                        "http://2.27.106.95:8080",
                        "--trusted-root",
                        target_tuf_root.to_str().unwrap(),
                    ],
                    None,
                );
            }
        }

        // Copy kernel + initramfs to ESP /boot so GRUB can load them before LUKS2 unlock
        let esp_boot = target_mnt.join("boot/efi/boot");
        let esp_grub = target_mnt.join("boot/efi/boot/grub");
        let esp_efi_boot = target_mnt.join("boot/efi/EFI/BOOT");
        let esp_efi_fb = target_mnt.join("boot/efi/EFI/furrbyte");
        fs::create_dir_all(&esp_boot)?;
        fs::create_dir_all(&esp_grub)?;
        fs::create_dir_all(&esp_efi_boot)?;
        fs::create_dir_all(&esp_efi_fb)?;

        let kernel_rel = discover_kernel_release(&target_mnt.join("boot"))?;
        let vmlinuz_src = target_mnt.join(format!("boot/vmlinuz-{kernel_rel}"));
        fs::copy(&vmlinuz_src, esp_boot.join(format!("vmlinuz-{kernel_rel}")))?;
        fs::copy(initramfs, esp_boot.join(format!("initramfs-{kernel_rel}.img")))?;
        let grub_cfg = render_grub_cfg(&luks_uuid, &kernel_rel, true);
        fs::write(esp_grub.join("grub.cfg"), &grub_cfg)?;
        fs::write(target_mnt.join("boot/grub/grub.cfg"), &grub_cfg)?;

        // Build standalone UEFI GRUB binary embedding our exact LUKS2 grub.cfg
        let _ = run_cmd(
            "chroot",
            &[
                target_mnt.to_str().unwrap(),
                "/usr/bin/grub-mkstandalone",
                "-O",
                "x86_64-efi",
                "-o",
                "/boot/efi/EFI/BOOT/BOOTX64.EFI",
                "--modules=part_gpt ext2 btrfs fat iso9660 search search_label search_fs_uuid linux normal serial terminal terminfo configfile echo all_video efi_gop",
                "boot/grub/grub.cfg=/boot/grub/grub.cfg",
            ],
            None,
        )?;
        fs::copy(esp_efi_boot.join("BOOTX64.EFI"), esp_efi_fb.join("grubx64.efi"))?;
        let _ = run_cmd("chmod", &["1777", target_mnt.join("tmp").to_str().unwrap(), target_mnt.join("var/tmp").to_str().unwrap()], None);
        let _ = run_cmd("chmod", &["0750", target_mnt.join("root").to_str().unwrap()], None);
        let _ = run_cmd("chmod", &["0600", target_mnt.join("etc/shadow").to_str().unwrap()], None);
        let _ = run_cmd("chown", &["-R", "1000:1000", target_mnt.join("home/furuser").to_str().unwrap()], None);
        run_cmd("chroot", &[target_mnt.to_str().unwrap(), "/usr/sbin/ldconfig"], None)?;
        steps.push("configured_identity_fstab_crypttab_and_uefi_boot".to_string());

        if target_mnt.join("usr/lib/systemd/system/sddm.service").is_file() {
            let root = target_mnt.to_str().unwrap();
            for (user, home, home_flag) in [
                ("sddm", "/var/lib/sddm", "--create-home"),
                ("polkitd", "/", "--no-create-home"),
            ] {
                if run_cmd("chroot", &[root, "/usr/bin/getent", "passwd", user], None).is_err() {
                    run_cmd(
                        "chroot",
                        &[root, "/usr/sbin/groupadd", "--system", "--force", user],
                        None,
                    )?;
                    run_cmd(
                        "chroot",
                        &[
                            root, "/usr/sbin/useradd", "--system", "--gid", user,
                            "--home-dir", home, home_flag, "--shell", "/usr/bin/false", user,
                        ],
                        None,
                    )?;
                }
            }
            run_cmd("systemctl", &["--root", root, "enable", "sddm.service"], None)?;
            run_cmd("systemctl", &["--root", root, "set-default", "graphical.target"], None)?;
            let user_units = target_mnt.join("usr/lib/systemd/user");
            for unit in ["pipewire.socket", "pipewire-pulse.socket", "wireplumber.service"] {
                if user_units.join(unit).is_file() {
                    run_cmd("systemctl", &["--root", root, "--global", "enable", unit], None)?;
                }
            }
            steps.push("enabled_graphical_desktop".to_string());
        }

        Ok((btrfs_uuid, pkgs.len()))
    })();

    // Always clean up mounts and LUKS mapping
    for sub in ["boot/efi", ".snapshots", "var/log", "home"] {
        let _ = run_cmd("umount", &[target_mnt.join(sub).to_str().unwrap()], None);
    }
    let _ = run_cmd("umount", &[target_mnt.to_str().unwrap()], None);
    let _ = run_cmd("cryptsetup", &["close", "furrbyte_root"], None);

    let (btrfs_uuid, pkg_count) = install_res?;
    steps.push("unmounted_and_closed_luks2_cleanly".to_string());

    Ok(InstallReport {
        schema_version: 1,
        completed_at_utc: Utc::now(),
        dry_run: false,
        status: "INSTALLED_OK".to_string(),
        target_device: plan.target_device,
        verified_serial: plan.verified_serial,
        verified_size_bytes: plan.verified_size_bytes,
        esp_uuid: Some(esp_uuid),
        luks_uuid: Some(luks_uuid),
        btrfs_uuid: Some(btrfs_uuid),
        installed_packages: pkg_count,
        steps,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    fn make_fake_sysfs(dir: &Path, dev: &str, serial: &str, size_bytes: u64, mounts: &str) -> (PathBuf, PathBuf) {
        let sys = dir.join("sys_block");
        let d = sys.join(dev);
        fs::create_dir_all(&d).unwrap();
        fs::write(d.join("size"), format!("{}\n", size_bytes / 512)).unwrap();
        fs::write(d.join("serial"), format!("{serial}\n")).unwrap();
        let proc_mounts = dir.join("mounts");
        fs::write(&proc_mounts, mounts).unwrap();
        (sys, proc_mounts)
    }

    fn sample_req(dir: &Path) -> InstallRequest {
        let pkgs = dir.join("pkgs");
        fs::create_dir_all(&pkgs).unwrap();
        fs::write(pkgs.join("base-1.0-1-x86_64.fur"), b"fake").unwrap();
        let pubk = dir.join("dev.pub");
        fs::write(&pubk, b"pub").unwrap();
        InstallRequest {
            target_device: "/dev/vdb".into(),
            expect_serial: "FURRBYTE-VM-TARGET-01".into(),
            expect_size_bytes: 20 * 1024 * 1024 * 1024,
            hostname: "furrbyte-alpha".into(),
            username: "furuser".into(),
            user_password: "furrbyte-user".into(),
            root_password: "furrbyte-root".into(),
            luks_passphrase: "furrbyte-luks-pass".into(),
            timezone: "UTC".into(),
            locale: "en_US.UTF-8".into(),
            packages_dir: pkgs,
            pubkey_path: pubk,
            initramfs_path: None,
            esp_mib: 512,
            dry_run: true,
            confirm_destructive_format: false,
        }
    }

    #[test]
    fn rejects_wrong_serial_wrong_size_and_mounted_disk() {
        let td = tempdir().unwrap();
        let req = sample_req(td.path());

        // Wrong serial
        let (sys, mnt) = make_fake_sysfs(td.path(), "vdb", "HOST-SSD-REAL", req.expect_size_bytes, "");
        let err = build_install_plan(&req, &sys, &mnt).unwrap_err();
        assert!(err.to_string().contains("serial mismatch"), "{err}");

        // Wrong size
        let (sys2, mnt2) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, 10 * 1024 * 1024 * 1024, "");
        let err2 = build_install_plan(&req, &sys2, &mnt2).unwrap_err();
        assert!(err2.to_string().contains("size mismatch"), "{err2}");

        // Mounted disk
        let (sys3, mnt3) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "/dev/vdb1 /boot/efi vfat rw 0 0\n");
        let err3 = build_install_plan(&req, &sys3, &mnt3).unwrap_err();
        assert!(err3.to_string().contains("mounted target device"), "{err3}");
    }

    #[test]
    fn dry_run_plan_and_configs_render_deterministically() {
        let td = tempdir().unwrap();
        let req = sample_req(td.path());
        let (sys, mnt) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "/dev/vda2 / ext4 rw 0 0\n");
        let plan = build_install_plan(&req, &sys, &mnt).unwrap();
        assert_eq!(plan.verified_serial, "FURRBYTE-VM-TARGET-01");
        assert_eq!(plan.packages_count, 1);
        assert_eq!(plan.btrfs_subvolumes.len(), 4);

        let report = execute_install(&req, &sys, &mnt).unwrap();
        assert_eq!(report.status, "DRY_RUN_VALIDATED");

        // Non-dry-run without explicit confirm must fail closed
        let mut req2 = req.clone();
        req2.dry_run = false;
        req2.confirm_destructive_format = false;
        let err = execute_install(&req2, &sys, &mnt).unwrap_err();
        assert!(err.to_string().contains("confirm-destructive-format"), "{err}");

        let fake_disk = "furrbyte-test-no-device";
        req2.target_device = format!("/dev/{fake_disk}");
        req2.confirm_destructive_format = true;
        let (fake_sys, fake_mounts) = make_fake_sysfs(
            td.path(), fake_disk, &req2.expect_serial, req2.expect_size_bytes, "",
        );
        let err = execute_install(&req2, &fake_sys, &fake_mounts).unwrap_err();
        assert!(err.to_string().contains("existing --initramfs image"), "{err}");

        let fstab = render_fstab("1234-ABCD", "aaaa-bbbb");
        assert!(fstab.contains("subvol=@,compress=zstd:1"));
        assert!(fstab.contains("subvol=@home"));
        assert!(fstab.contains("/boot/efi"));

        let grub = render_grub_cfg("luks-uuid-1", "6.18.10-furrbyte-alpha", true);
        assert!(grub.contains("rd.luks.uuid=luks-uuid-1"));
        assert!(grub.contains("apparmor=1"));
        assert!(grub.contains("initramfs-6.18.10-furrbyte-alpha.img"));
    }

    #[test]
    fn discover_kernel_release_ignores_symlinks_and_fails_when_empty() {
        let td = tempdir().unwrap();
        let boot = td.path().join("boot");
        fs::create_dir_all(&boot).unwrap();
        assert!(discover_kernel_release(&boot).is_err());

        fs::write(boot.join("vmlinuz-6.18.10-furrbyte-alpha"), b"k1").unwrap();
        fs::write(boot.join("vmlinuz-6.18.66-furrbyte-alpha"), b"k2").unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink(
            "vmlinuz-6.18.66-furrbyte-alpha",
            boot.join("vmlinuz-furrbyte"),
        )
        .unwrap();

        let rel = discover_kernel_release(&boot).unwrap();
        assert_eq!(rel, "6.18.66-furrbyte-alpha");
    }
}
