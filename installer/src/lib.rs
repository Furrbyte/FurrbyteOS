//! Furrbyte Linux M8 Installer Backend (`libfurinstall` / `furrbyte-installer`).
//!
//! Enforces strict fail-closed target device identity checks (canonical path,
//! unmounted state, exact serial number, exact byte size) before any GPT,
//! LUKS2, Btrfs, or package installation operations.

use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use thiserror::Error;

const GPT_ESP_GUID: &str = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B";
const GPT_MSR_GUID: &str = "E3C9E316-0B5C-4DB8-817D-F92DF00215AE";
const GPT_WINRE_GUID: &str = "DE94BBA4-06D1-4D40-A16A-BFD50179D6AC";
const GPT_LINUX_FS_GUID: &str = "0FC63DAF-8483-4772-8E79-3D69D8477DE4";
const ALONGSIDE_MIN_FREE_MIB: u64 = 12288;
const DUALBOOT_MIN_ESP_FREE_BYTES: u64 = 64 * 1024 * 1024;
const USE_PART_MIN_ROOT_BYTES: u64 = 12 * 1024 * 1024 * 1024;
const WIPE_DISK_MIN_BYTES: u64 = 16 * 1024 * 1024 * 1024;
const SECURE_BOOT_EFIVAR_PATH: &str =
    "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c";
const PRIVILEGED_PACKAGE_ALLOWLIST: &[&str] = &[
    "dbus",
    "shadow",
    "util-linux",
    "polkit",
    "linux-pam",
    "sudo",
    "fuse3",
];

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "kebab-case")]
pub enum InstallMode {
    #[default]
    WipeDisk,
    Alongside,
    UsePartition,
}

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

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct DiskCandidate {
    pub path: String,
    pub kernel_name: String,
    pub model: String,
    pub serial: String,
    pub size_bytes: u64,
    pub removable: bool,
    pub mounted: bool,
    pub mountpoints: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct PartitionInfo {
    pub path: String,
    pub number: u32,
    pub start_sector: u64,
    pub size_sectors: u64,
    pub size_bytes: u64,
    pub part_type: String,
    pub name: String,
    pub fstype: String,
    pub label: String,
    pub uuid: String,
    pub is_esp: bool,
    pub is_protected_os: bool,
    pub mounted: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct DiskInspection {
    pub device: String,
    pub serial: String,
    pub size_bytes: u64,
    pub label: String,
    pub sector_size: u64,
    pub first_lba: u64,
    pub last_lba: u64,
    pub partitions: Vec<PartitionInfo>,
    pub largest_free_start_sector: u64,
    pub largest_free_end_sector: u64,
    pub largest_free_bytes: u64,
    pub detected_esp: Option<String>,
    pub windows_detected: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct PasswordsInput {
    pub luks_passphrase: String,
    #[serde(default)]
    pub user_password: Option<String>,
    #[serde(default)]
    pub root_password: Option<String>,
}

pub fn parse_passwords_json(raw: &str) -> Result<PasswordsInput> {
    let parsed: PasswordsInput = serde_json::from_str(raw.trim()).map_err(|e| {
        InstallerError::Validation(format!("invalid passwords JSON on stdin: {e}"))
    })?;
    for (label, val) in [
        ("user_password", parsed.user_password.as_deref()),
        ("root_password", parsed.root_password.as_deref()),
    ] {
        if let Some(pw) = val {
            if pw.contains('\n') || pw.contains('\r') || pw.contains('\0') {
                return Err(InstallerError::Validation(format!(
                    "{label} contains forbidden control characters"
                )));
            }
        }
    }
    Ok(parsed)
}

fn emit_progress(pct: u8, msg: &str) {
    eprintln!("PROGRESS {pct} {msg}");
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstallRequest {
    pub target_device: String,
    pub expect_serial: String,
    pub expect_size_bytes: u64,
    #[serde(default)]
    pub mode: InstallMode,
    #[serde(default)]
    pub esp_partition: Option<String>,
    #[serde(default)]
    pub root_partition: Option<String>,
    #[serde(default = "default_boot_mib")]
    pub boot_mib: u64,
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

fn default_boot_mib() -> u64 {
    512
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
    pub mode: InstallMode,
    pub target_device: String,
    pub verified_serial: String,
    pub verified_size_bytes: u64,
    pub esp_partition: Option<String>,
    pub root_partition: Option<String>,
    pub boot_mib: u64,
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
    pub mode: InstallMode,
    pub dry_run: bool,
    pub status: String,
    pub target_device: String,
    pub verified_serial: String,
    pub verified_size_bytes: u64,
    pub esp_uuid: Option<String>,
    pub boot_uuid: Option<String>,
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

    // Serial may be at /sys/block/<dev>/serial (virtio-blk/NVMe) or device/{serial,vpd_pg80,wwid}
    let serial = read_first_nonempty(&[
        sys_dev.join("serial"),
        sys_dev.join("device/serial"),
        sys_dev.join("device/vpd_pg80"),
        sys_dev.join("device/wwid"),
    ])
    .unwrap_or_else(|| match read_sysfs_u64(&sys_dev.join("diskseq")) {
        Some(seq) => format!("DISKSEQ-{seq}-{kernel_name}-{size_bytes}"),
        None => format!("UNIDENTIFIED-{kernel_name}-{size_bytes}"),
    });

    let mut mountpoints = partition_use(dev_path, &sys_dev, proc_mounts_path)?;
    for child in fs::read_dir(&sys_dev)? {
        let child = child?;
        if child.path().join("partition").is_file() {
            let path = format!("/dev/{}", child.file_name().to_string_lossy());
            mountpoints.extend(partition_use(&path, &child.path(), proc_mounts_path)?);
        }
    }
    // Include partition mounts reported while udev has not populated sysfs yet.
    for line in fs::read_to_string(proc_mounts_path)?.lines() {
        let mut fields = line.split_whitespace();
        if let (Some(src), Some(mp)) = (fields.next(), fields.next()) {
            if split_partition_path(src).is_ok_and(|(disk, _)| disk == dev_path) {
                mountpoints.push(format!("{src} -> {mp}"));
            }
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

/// Discover non-virtual physical/virtual disk candidates for the graphical picker.
pub fn list_candidate_disks(sys_block_root: &Path, proc_mounts_path: &Path) -> Result<Vec<DiskCandidate>> {
    if !sys_block_root.is_dir() {
        return Ok(Vec::new());
    }
    let mut names = Vec::new();
    for entry in fs::read_dir(sys_block_root)? {
        let entry = entry?;
        let Some(kname) = entry.file_name().to_str().map(|s| s.to_string()) else {
            continue;
        };
        if ["loop", "ram", "sr", "zram", "dm-", "fd"]
            .iter()
            .any(|pref| kname.starts_with(pref))
        {
            continue;
        }
        names.push(kname);
    }
    names.sort();

    let mut out = Vec::new();
    for kname in names {
        let dev_path = format!("/dev/{kname}");
        let Ok(info) = probe_block_device(&dev_path, sys_block_root, proc_mounts_path) else {
            continue;
        };
        if info.size_bytes == 0 {
            continue;
        }
        let sys_dev = sys_block_root.join(&kname);
        let removable = fs::read_to_string(sys_dev.join("removable"))
            .map(|s| s.trim() == "1")
            .unwrap_or(false);
        let model = read_first_nonempty(&[sys_dev.join("device/model")])
            .unwrap_or_else(|| kname.clone());
        out.push(DiskCandidate {
            path: info.path,
            kernel_name: info.kernel_name,
            model,
            serial: info.serial,
            size_bytes: info.size_bytes,
            removable,
            mounted: info.mounted,
            mountpoints: info.mountpoints,
        });
    }
    Ok(out)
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

/// Split a Linux partition path such as `/dev/nvme0n1p1` or `/dev/vda2` into `(disk_path, part_number)`.
pub fn split_partition_path(part_path: &str) -> Result<(String, u32)> {
    if !part_path.starts_with("/dev/") {
        return Err(InstallerError::Validation(format!(
            "partition path must start with /dev/, got: {part_path}"
        )));
    }
    let tail = &part_path["/dev/".len()..];
    if tail.is_empty() || tail.contains('/') {
        return Err(InstallerError::Validation(format!("invalid partition path: {part_path}")));
    }
    let digits_start = tail
        .rfind(|c: char| !c.is_ascii_digit())
        .map(|idx| idx + 1)
        .unwrap_or(0);
    if digits_start == 0 || digits_start >= tail.len() {
        return Err(InstallerError::Validation(format!(
            "partition path missing partition number: {part_path}"
        )));
    }
    let part_num: u32 = tail[digits_start..]
        .parse()
        .map_err(|_| InstallerError::Validation(format!("invalid partition number: {part_path}")))?;
    if part_num == 0 {
        return Err(InstallerError::Validation(format!(
            "partition number must be >= 1: {part_path}"
        )));
    }
    let mut base = &tail[..digits_start];
    let needs_p = ["nvme", "mmcblk", "loop", "nbd", "md"]
        .iter()
        .any(|pref| tail.starts_with(pref));
    if needs_p {
        if !(base.ends_with('p') && base[..base.len() - 1].ends_with(|c: char| c.is_ascii_digit())) {
            return Err(InstallerError::Validation(format!(
                "path is a whole disk rather than a partition: {part_path}"
            )));
        }
        base = &base[..base.len() - 1];
    } else if base.ends_with('p') && base[..base.len() - 1].ends_with(|c: char| c.is_ascii_digit()) {
        base = &base[..base.len() - 1];
    }
    if base.is_empty() {
        return Err(InstallerError::Validation(format!("invalid disk prefix in {part_path}")));
    }
    Ok((format!("/dev/{base}"), part_num))
}

fn is_windows_data(part_type: &str, fstype: &str) -> bool {
    part_type.eq_ignore_ascii_case("EBD0A0A2-B9E5-4433-87C0-68B6B72699C7")
        || ["ntfs", "ntfs3", "bitlocker"].iter().any(|fs| fstype.eq_ignore_ascii_case(fs))
}

pub fn is_protected_partition_type(part_type: &str) -> (bool, bool) {
    let is_esp = part_type.eq_ignore_ascii_case(GPT_ESP_GUID);
    let is_protected = is_esp
        || part_type.eq_ignore_ascii_case(GPT_MSR_GUID)
        || part_type.eq_ignore_ascii_case(GPT_WINRE_GUID);
    (is_esp, is_protected)
}

/// Find the widest 1 MiB-aligned contiguous unallocated region `[start_sector, end_sector]` inclusive.
pub fn find_largest_free_gap(
    first_lba: u64,
    last_lba: u64,
    partitions: &[(u64, u64)],
    sector_size: u64,
) -> Option<(u64, u64)> {
    if last_lba <= first_lba {
        return None;
    }
    let align = (1024 * 1024) / sector_size.max(512).max(1);
    let align = align.max(1);
    let mut spans: Vec<(u64, u64)> = partitions.iter().copied().filter(|(_, sz)| *sz > 0).collect();
    spans.sort_unstable_by_key(|(start, _)| *start);

    let mut best: Option<(u64, u64)> = None;
    let align_up = |v: u64| ((v + align - 1) / align) * align;
    let align_down = |v: u64| (v / align) * align;
    let consider = |best: &mut Option<(u64, u64)>, raw_start: u64, raw_end_excl: u64| {
        if raw_end_excl <= raw_start {
            return;
        }
        let s = align_up(raw_start);
        let e_excl = align_down(raw_end_excl);
        if e_excl > s {
            let span = e_excl - s;
            if best.map(|(bs, be)| be - bs + 1 < span).unwrap_or(true) {
                *best = Some((s, e_excl - 1));
            }
        }
    };

    let mut cursor = first_lba;
    for (p_start, p_size) in spans {
        if p_start > cursor {
            consider(&mut best, cursor, p_start);
        }
        cursor = cursor.max(p_start.saturating_add(p_size));
    }
    if last_lba >= cursor {
        consider(&mut best, cursor, last_lba + 1);
    }
    best
}

fn partition_use(part_path: &str, sys_dev: &Path, proc_mounts_path: &Path) -> Result<Vec<String>> {
    let mounts_raw = fs::read_to_string(proc_mounts_path)?;
    let mut out = Vec::new();
    for line in mounts_raw.lines() {
        let mut parts = line.split_whitespace();
        let Some(src) = parts.next() else { continue };
        let Some(mp) = parts.next() else { continue };
        if src == part_path {
            out.push(format!("{src} -> {mp}"));
        }
    }
    let holders = sys_dev.join("holders");
    if holders.try_exists()? {
        for entry in fs::read_dir(holders)? {
            out.push(format!("{} held by {}", part_path, entry?.file_name().to_string_lossy()));
        }
    }
    let swaps = proc_mounts_path.with_file_name("swaps");
    if swaps.try_exists()? {
        for src in fs::read_to_string(swaps)?.lines().skip(1).filter_map(|line| line.split_whitespace().next()) {
            if src == part_path || fs::canonicalize(src).ok().as_deref() == Some(Path::new(part_path)) {
                out.push(format!("{part_path} is active swap"));
            }
        }
    }
    Ok(out)
}

fn read_udev_kv(dev_node: &str) -> (String, String, String, String, String) {
    let Ok(out) = run_cmd("udevadm", &["info", "--query=property", "--name", dev_node], None) else {
        return (String::new(), String::new(), String::new(), String::new(), String::new());
    };
    let mut fstype = String::new();
    let mut label = String::new();
    let mut uuid = String::new();
    let mut part_type = String::new();
    let mut part_name = String::new();
    for line in out.lines() {
        if let Some(v) = line.strip_prefix("ID_FS_TYPE=") {
            fstype = v.trim().to_string();
        } else if let Some(v) = line.strip_prefix("ID_FS_LABEL=") {
            label = v.trim().to_string();
        } else if let Some(v) = line.strip_prefix("ID_FS_UUID=") {
            uuid = v.trim().to_string();
        } else if let Some(v) = line.strip_prefix("ID_PART_ENTRY_TYPE=") {
            part_type = v.trim().to_string();
        } else if let Some(v) = line.strip_prefix("ID_PART_ENTRY_NAME=") {
            part_name = v.trim().to_string();
        }
    }
    (fstype, label, uuid, part_type, part_name)
}

fn read_blkid_kv(dev_node: &str) -> (String, String, String) {
    if let Ok(out) = run_cmd("blkid", &["-o", "export", dev_node], None) {
        let mut fstype = String::new();
        let mut label = String::new();
        let mut uuid = String::new();
        for line in out.lines() {
            if let Some(v) = line.strip_prefix("TYPE=") {
                fstype = v.trim().to_string();
            } else if let Some(v) = line.strip_prefix("LABEL=") {
                label = v.trim().to_string();
            } else if let Some(v) = line.strip_prefix("UUID=") {
                uuid = v.trim().to_string();
            }
        }
        if !fstype.is_empty() || !label.is_empty() || !uuid.is_empty() {
            return (fstype, label, uuid);
        }
    }
    let (fstype, label, uuid, _, _) = read_udev_kv(dev_node);
    (fstype, label, uuid)
}

fn json_as_u64(val: Option<&serde_json::Value>) -> Option<u64> {
    let v = val?;
    v.as_u64()
        .or_else(|| v.as_i64().and_then(|n| u64::try_from(n).ok()))
        .or_else(|| v.as_str().and_then(|s| s.trim().parse::<u64>().ok()))
}

fn read_sysfs_u64(path: &Path) -> Option<u64> {
    fs::read_to_string(path).ok()?.trim().parse::<u64>().ok()
}

fn empty_disk_inspection(info: BlockDeviceInfo) -> DiskInspection {
    DiskInspection {
        device: info.path,
        serial: info.serial,
        size_bytes: info.size_bytes,
        label: "none".to_string(),
        sector_size: 512,
        first_lba: 0,
        last_lba: 0,
        partitions: Vec::new(),
        largest_free_start_sector: 0,
        largest_free_end_sector: 0,
        largest_free_bytes: 0,
        detected_esp: None,
        windows_detected: false,
    }
}

/// Parse `lsblk --json --bytes --paths -o NAME,TYPE,START,SIZE,PTTYPE,PARTTYPE,PARTLABEL,FSTYPE,LABEL,UUID,LOG-SEC`
/// so read-only disk inspection works cleanly as an unprivileged user (reading sysfs + udev DB without opening raw block devices).
pub fn parse_lsblk_inspection(
    raw_json: &str,
    info: &BlockDeviceInfo,
    sys_block_root: &Path,
    proc_mounts_path: &Path,
    allow_udev_probe: bool,
) -> Result<DiskInspection> {
    let parsed: serde_json::Value = serde_json::from_str(raw_json).map_err(|e| {
        InstallerError::Validation(format!("invalid lsblk --json output for {}: {e}", info.path))
    })?;
    let Some(devs) = parsed.get("blockdevices").and_then(|v| v.as_array()) else {
        return Ok(empty_disk_inspection(info.clone()));
    };
    let disk = devs
        .iter()
        .find(|d| d.get("name").and_then(|v| v.as_str()) == Some(info.path.as_str()))
        .or_else(|| devs.first());
    let Some(disk) = disk else {
        return Ok(empty_disk_inspection(info.clone()));
    };

    let sector_size = json_as_u64(disk.get("log-sec")).unwrap_or(512).max(512);
    let scale = (sector_size / 512).max(1);
    let children = disk
        .get("children")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();

    let mut label = disk
        .get("pttype")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .trim()
        .to_lowercase();
    if label.is_empty() {
        let has_guid_parttype = children.iter().any(|c| {
            c.get("parttype")
                .and_then(|v| v.as_str())
                .map(|s| s.len() >= 32 && s.contains('-'))
                .unwrap_or(false)
        });
        if has_guid_parttype {
            label = "gpt".to_string();
        } else if !children.is_empty() {
            label = "dos".to_string();
        } else {
            label = "none".to_string();
        }
    }

    let disk_size_bytes = json_as_u64(disk.get("size"))
        .filter(|s| *s > 0)
        .unwrap_or(info.size_bytes);
    let total_sectors = disk_size_bytes / sector_size;
    let (first_lba, last_lba) = if label.eq_ignore_ascii_case("gpt") {
        (34u64, total_sectors.saturating_sub(34))
    } else if label.eq_ignore_ascii_case("dos") {
        (2048u64, total_sectors.saturating_sub(1))
    } else {
        (0u64, 0u64)
    };

    let mut partitions = Vec::new();
    let mut raw_spans = Vec::new();
    let mut detected_esp = None;
    let mut windows_detected = false;

    for (idx, p) in children.iter().enumerate() {
        let p_type_kind = p.get("type").and_then(|v| v.as_str()).unwrap_or("part");
        if !p_type_kind.eq_ignore_ascii_case("part") {
            continue;
        }
        let p_path = p.get("name").and_then(|v| v.as_str()).unwrap_or("").to_string();
        if p_path.is_empty() {
            continue;
        }
        let p_kname = p_path.strip_prefix("/dev/").unwrap_or(&p_path);
        let sys_part = sys_block_root.join(&info.kernel_name).join(p_kname);

        let start_512 = json_as_u64(p.get("start"))
            .or_else(|| read_sysfs_u64(&sys_part.join("start")))
            .unwrap_or(0);
        let start_sector = start_512 / scale;
        let size_bytes = json_as_u64(p.get("size"))
            .or_else(|| read_sysfs_u64(&sys_part.join("size")).map(|s| s.saturating_mul(512)))
            .unwrap_or(0);
        let size_sectors = size_bytes / sector_size;

        let mut part_type = p.get("parttype").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
        let mut name = p.get("partlabel").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
        let mut fstype = p.get("fstype").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
        let mut fs_label = p.get("label").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
        let mut uuid = p.get("uuid").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();

        if allow_udev_probe && (fstype.is_empty() || part_type.is_empty()) {
            let (u_fs, u_lbl, u_uuid, u_ptype, u_pname) = read_udev_kv(&p_path);
            if fstype.is_empty() { fstype = u_fs; }
            if fs_label.is_empty() { fs_label = u_lbl; }
            if uuid.is_empty() { uuid = u_uuid; }
            if part_type.is_empty() { part_type = u_ptype; }
            if name.is_empty() { name = u_pname; }
        }

        if label == "dos" && part_type.len() >= 32 && part_type.contains('-') {
            label = "gpt".to_string();
        }

        let number = split_partition_path(&p_path).map(|(_, n)| n).unwrap_or((idx + 1) as u32);
        let (is_esp, protected_type) = is_protected_partition_type(&part_type);
        let is_protected_os = protected_type || is_windows_data(&part_type, &fstype);
        let mounted = !partition_use(&p_path, &sys_block_root.join(&info.kernel_name).join(Path::new(&p_path).file_name().unwrap_or_default()), proc_mounts_path)?.is_empty();

        if detected_esp.is_none() && is_esp && fstype.eq_ignore_ascii_case("vfat") {
            detected_esp = Some(p_path.clone());
        }
        if is_windows_data(&part_type, &fstype)
            || part_type.eq_ignore_ascii_case(GPT_MSR_GUID)
            || part_type.eq_ignore_ascii_case(GPT_WINRE_GUID)
        {
            windows_detected = true;
        }
        raw_spans.push((start_sector, size_sectors));
        partitions.push(PartitionInfo {
            path: p_path,
            number,
            start_sector,
            size_sectors,
            size_bytes,
            part_type,
            name,
            fstype,
            label: fs_label,
            uuid,
            is_esp,
            is_protected_os,
            mounted,
        });
    }

    let (first_lba, last_lba) = if label.eq_ignore_ascii_case("gpt") {
        (34u64, total_sectors.saturating_sub(34))
    } else {
        (first_lba, last_lba)
    };

    let (free_start, free_end, free_bytes) = if label.eq_ignore_ascii_case("gpt") {
        if let Some((s, e)) = find_largest_free_gap(first_lba, last_lba, &raw_spans, sector_size) {
            (s, e, (e - s + 1).saturating_mul(sector_size))
        } else {
            (0, 0, 0)
        }
    } else {
        (0, 0, 0)
    };

    Ok(DiskInspection {
        device: info.path.clone(),
        serial: info.serial.clone(),
        size_bytes: disk_size_bytes,
        label,
        sector_size,
        first_lba,
        last_lba,
        partitions,
        largest_free_start_sector: free_start,
        largest_free_end_sector: free_end,
        largest_free_bytes: free_bytes,
        detected_esp,
        windows_detected,
    })
}

/// Inspect a block device partition table, filesystems, Windows markers, and unallocated space (read-only).
pub fn inspect_disk(
    dev_path: &str,
    sys_block_root: &Path,
    proc_mounts_path: &Path,
) -> Result<DiskInspection> {
    let info = probe_block_device(dev_path, sys_block_root, proc_mounts_path)?;
    let Ok(raw_json) = run_cmd("sfdisk", &["-J", dev_path], None) else {
        if let Ok(raw_lsblk) = run_cmd(
            "lsblk",
            &[
                "--json",
                "--bytes",
                "--paths",
                "-o",
                "NAME,TYPE,START,SIZE,PTTYPE,PARTTYPE,PARTLABEL,FSTYPE,LABEL,UUID,LOG-SEC",
                dev_path,
            ],
            None,
        ) {
            if let Ok(ins) = parse_lsblk_inspection(&raw_lsblk, &info, sys_block_root, proc_mounts_path, true) {
                return Ok(ins);
            }
        }
        return Ok(empty_disk_inspection(info));
    };

    let parsed: serde_json::Value = serde_json::from_str(&raw_json).map_err(|e| {
        InstallerError::Validation(format!("invalid sfdisk -J output for {dev_path}: {e}"))
    })?;
    let pt = parsed.get("partitiontable").unwrap_or(&serde_json::Value::Null);
    let label = pt.get("label").and_then(|v| v.as_str()).unwrap_or("unknown").to_string();
    let sector_size = pt.get("sectorsize").and_then(|v| v.as_u64()).unwrap_or(512).max(512);
    let first_lba = pt.get("firstlba").and_then(|v| v.as_u64()).unwrap_or(2048);
    let last_lba = pt.get("lastlba").and_then(|v| v.as_u64()).unwrap_or(0);

    let mut partitions = Vec::new();
    let mut raw_spans = Vec::new();
    let mut detected_esp = None;
    let mut windows_detected = false;

    if let Some(arr) = pt.get("partitions").and_then(|v| v.as_array()) {
        for (idx, p) in arr.iter().enumerate() {
            let p_path = p.get("node").and_then(|v| v.as_str()).unwrap_or("").to_string();
            if p_path.is_empty() {
                continue;
            }
            let start_sector = p.get("start").and_then(|v| v.as_u64()).unwrap_or(0);
            let size_sectors = p.get("size").and_then(|v| v.as_u64()).unwrap_or(0);
            let part_type = p.get("type").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let name = p.get("name").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let number = split_partition_path(&p_path).map(|(_, n)| n).unwrap_or((idx + 1) as u32);
            let (fstype, fs_label, uuid) = read_blkid_kv(&p_path);
            let (is_esp, protected_type) = is_protected_partition_type(&part_type);
            let is_protected_os = protected_type || is_windows_data(&part_type, &fstype);
            let mounted = !partition_use(&p_path, &sys_block_root.join(&info.kernel_name).join(Path::new(&p_path).file_name().unwrap_or_default()), proc_mounts_path)?.is_empty();

            if detected_esp.is_none() && is_esp && fstype.eq_ignore_ascii_case("vfat") {
                detected_esp = Some(p_path.clone());
            }
            if is_windows_data(&part_type, &fstype)
                || part_type.eq_ignore_ascii_case(GPT_MSR_GUID)
                || part_type.eq_ignore_ascii_case(GPT_WINRE_GUID)
            {
                windows_detected = true;
            }
            raw_spans.push((start_sector, size_sectors));
            partitions.push(PartitionInfo {
                path: p_path,
                number,
                start_sector,
                size_sectors,
                size_bytes: size_sectors.saturating_mul(sector_size),
                part_type,
                name,
                fstype,
                label: fs_label,
                uuid,
                is_esp,
                is_protected_os,
                mounted,
            });
        }
    }

    let (free_start, free_end, free_bytes) = if label.eq_ignore_ascii_case("gpt") {
        if let Some((s, e)) = find_largest_free_gap(first_lba, last_lba, &raw_spans, sector_size) {
            (s, e, (e - s + 1).saturating_mul(sector_size))
        } else {
            (0, 0, 0)
        }
    } else {
        (0, 0, 0)
    };

    Ok(DiskInspection {
        device: info.path,
        serial: info.serial,
        size_bytes: info.size_bytes,
        label,
        sector_size,
        first_lba,
        last_lba,
        partitions,
        largest_free_start_sector: free_start,
        largest_free_end_sector: free_end,
        largest_free_bytes: free_bytes,
        detected_esp,
        windows_detected,
    })
}

pub fn validate_dualboot_layout(
    ins: &DiskInspection,
    req: &InstallRequest,
    esp: &PartitionInfo,
) -> Result<()> {
    if !ins.label.eq_ignore_ascii_case("gpt") {
        return Err(InstallerError::SafetyViolation(format!(
            "{:?} mode requires a GPT disk (found partition table {:?})",
            req.mode, ins.label
        )));
    }
    if !esp.is_esp || !esp.fstype.eq_ignore_ascii_case("vfat") {
        return Err(InstallerError::SafetyViolation(format!(
            "selected ESP {} must be a FAT32 EFI System Partition (type={}, fstype={})",
            esp.path, esp.part_type, esp.fstype
        )));
    }
    if esp.mounted {
        return Err(InstallerError::SafetyViolation(format!(
            "selected ESP {} is currently mounted; unmount it first",
            esp.path
        )));
    }
    match req.mode {
        InstallMode::WipeDisk => Ok(()),
        InstallMode::Alongside => {
            if req.boot_mib < 256 {
                return Err(InstallerError::Validation("boot_mib must be at least 256 MiB".into()));
            }
            let min_free = (req.boot_mib + ALONGSIDE_MIN_FREE_MIB) * 1024 * 1024;
            if ins.largest_free_bytes < min_free {
                return Err(InstallerError::SafetyViolation(format!(
                    "insufficient contiguous unallocated free space on {} ({} MiB free < {} MiB needed); shrink Windows C: in Disk Management first",
                    ins.device,
                    ins.largest_free_bytes / (1024 * 1024),
                    min_free / (1024 * 1024)
                )));
            }
            Ok(())
        }
        InstallMode::UsePartition => {
            let root_path = req.root_partition.as_deref().ok_or_else(|| {
                InstallerError::Validation("use-partition mode requires --root-partition".into())
            })?;
            if root_path == esp.path {
                return Err(InstallerError::SafetyViolation(
                    "root partition cannot be the same as ESP partition".into(),
                ));
            }
            let root_p = ins
                .partitions
                .iter()
                .find(|p| p.path == root_path)
                .ok_or_else(|| {
                    InstallerError::SafetyViolation(format!(
                        "root partition {root_path} does not exist on target disk {}",
                        ins.device
                    ))
                })?;
            if root_p.mounted {
                return Err(InstallerError::SafetyViolation(format!(
                    "refusing mounted root partition {}",
                    root_p.path
                )));
            }
            if root_p.is_protected_os || is_windows_data(&root_p.part_type, &root_p.fstype) {
                return Err(InstallerError::SafetyViolation(format!(
                    "refusing protected OS/EFI/Recovery partition {} (type={})",
                    root_p.path, root_p.part_type
                )));
            }
            if root_p.size_bytes < USE_PART_MIN_ROOT_BYTES {
                return Err(InstallerError::Validation(format!(
                    "target root partition {} too small ({} GiB < 12 GiB minimum)",
                    root_p.path,
                    root_p.size_bytes / (1024 * 1024 * 1024)
                )));
            }
            Ok(())
        }
    }
}

/// Validate hostname strictly per systemd rules: 1..=63 ASCII chars, only `[a-zA-Z0-9-]`,
/// no leading or trailing hyphen.
pub fn is_valid_hostname(hostname: &str) -> bool {
    let bytes = hostname.as_bytes();
    if bytes.is_empty() || bytes.len() > 63 {
        return false;
    }
    if bytes[0] == b'-' || bytes[bytes.len() - 1] == b'-' {
        return false;
    }
    bytes.iter().all(|b| b.is_ascii_alphanumeric() || *b == b'-')
}

pub fn render_hosts(hostname: &str) -> String {
    format!("127.0.0.1 localhost {hostname}\n::1 localhost {hostname}\n")
}

/// EFI variable format: 4-byte attributes followed by 1-byte SecureBoot flag (`1` = enabled).
pub fn is_secure_boot_enabled_bytes(raw: &[u8]) -> bool {
    raw.len() >= 5 && raw[4] == 1
}

/// Fail closed if UEFI Secure Boot is active (unsigned GRUB would fail to boot).
/// Proceeds normally when the efivars file is absent (e.g. non-SB VM/test environment).
pub fn check_secure_boot_disabled(efivar_path: &Path) -> Result<()> {
    match fs::read(efivar_path) {
        Ok(raw) => {
            if is_secure_boot_enabled_bytes(&raw) {
                return Err(InstallerError::SafetyViolation(
                    "UEFI Secure Boot is enabled; disable Secure Boot in UEFI/BIOS settings before installing Furrbyte Linux (GRUB EFI binary is unsigned)".into(),
                ));
            }
            Ok(())
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(_) => Ok(()),
    }
}

/// Parse the exact package name from a `.fur` archive filename (`<name>-<version>-<release>-<arch>.fur`).
pub fn parse_fur_package_name(filename: &str) -> Option<&str> {
    let stem = filename.strip_suffix(".fur")?;
    let mut parts = stem.rsplitn(4, '-');
    let arch = parts.next()?;
    let release = parts.next()?;
    let version = parts.next()?;
    let name = parts.next()?;
    if arch.is_empty()
        || release.is_empty()
        || !release.bytes().all(|b| b.is_ascii_digit())
        || version.is_empty()
        || !version.as_bytes()[0].is_ascii_digit()
        || name.is_empty()
    {
        return None;
    }
    Some(name)
}

/// Match exact package name against the audited setuid/setgid allowlist (never prefix matching).
pub fn is_privileged_allowlisted_package(filename: &str) -> bool {
    parse_fur_package_name(filename)
        .is_some_and(|name| PRIVILEGED_PACKAGE_ALLOWLIST.contains(&name))
}

/// Compute the next GPT partition number even when existing numbering has gaps.
pub fn next_partition_index(partitions: &[PartitionInfo]) -> u32 {
    partitions.iter().map(|p| p.number).max().unwrap_or(0) + 1
}

/// Extract 4-hex-digit boot entry numbers from `efibootmgr` output matching `label`.
pub fn parse_efibootmgr_entries(output: &str, label: &str) -> Vec<String> {
    let mut entries = Vec::new();
    for line in output.lines() {
        let Some(rest) = line.strip_prefix("Boot") else {
            continue;
        };
        if rest.len() < 5 {
            continue;
        }
        let num = &rest[..4];
        if !num.bytes().all(|b| b.is_ascii_hexdigit()) {
            continue;
        }
        let after_num = &rest[4..];
        let after_flag = after_num.strip_prefix('*').unwrap_or(after_num);
        if !after_flag.starts_with(|c: char| c.is_ascii_whitespace()) {
            continue;
        }
        let desc = after_flag.trim_start();
        let entry_label = desc.split('\t').next().unwrap_or(desc).trim_end();
        if entry_label == label {
            entries.push(num.to_string());
        }
    }
    entries
}

/// Detect whether a kernel cmdline explicitly enabled serial console `ttyS0`.
pub fn cmdline_has_serial_console(cmdline: &str) -> bool {
    cmdline.split_whitespace().any(|tok| {
        tok == "console=ttyS0" || tok.starts_with("console=ttyS0,")
    })
}

pub fn detect_serial_console(proc_cmdline_path: &Path) -> bool {
    fs::read_to_string(proc_cmdline_path)
        .map(|raw| cmdline_has_serial_console(&raw))
        .unwrap_or(false)
}

/// Fail fast before formatting if a previous install left an active LUKS mapping or target mount.
pub fn check_no_stale_install_state(
    mapper_path: &Path,
    target_mnt: &Path,
    proc_mounts_path: &Path,
) -> Result<()> {
    if fs::symlink_metadata(mapper_path).is_ok() {
        return Err(InstallerError::SafetyViolation(format!(
            "LUKS mapper {} already exists; close it (`cryptsetup close furrbyte_root`) before retrying installation",
            mapper_path.display()
        )));
    }
    let mnt_str = path_to_str(target_mnt, "target mountpoint")?;
    let mnt_prefix = format!("{mnt_str}/");
    if let Ok(mounts_raw) = fs::read_to_string(proc_mounts_path) {
        for line in mounts_raw.lines() {
            let mut fields = line.split_whitespace();
            let _src = fields.next();
            if let Some(mp) = fields.next() {
                if mp == mnt_str || mp.starts_with(&mnt_prefix) {
                    return Err(InstallerError::SafetyViolation(format!(
                        "install target mountpoint {} is already mounted (found {}); unmount it before retrying",
                        mnt_str, mp
                    )));
                }
            }
        }
    }
    Ok(())
}

fn path_to_str<'a>(p: &'a Path, label: &str) -> Result<&'a str> {
    p.to_str().ok_or_else(|| {
        InstallerError::Validation(format!("{label} path is not valid UTF-8: {}", p.display()))
    })
}

fn find_efibootmgr() -> Option<&'static str> {
    ["/usr/sbin/efibootmgr", "/usr/bin/efibootmgr"]
        .into_iter()
        .find(|p| Path::new(p).is_file())
}

/// Fail-closed verification that the probed block device matches the explicitly requested identity.
pub fn verify_target_safety(info: &BlockDeviceInfo, req: &InstallRequest) -> Result<()> {
    if req.mode != InstallMode::UsePartition && info.mounted {
        return Err(InstallerError::SafetyViolation(format!(
            "refusing mounted target device {} (mounts: {:?})",
            info.path, info.mountpoints
        )));
    }
    if req.expect_serial.trim().is_empty() || info.serial.starts_with("UNIDENTIFIED-") {
        return Err(InstallerError::SafetyViolation(
            "target requires a disk serial, WWID, or kernel disk sequence number".into(),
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
    if req.mode == InstallMode::WipeDisk {
        let min_bytes = WIPE_DISK_MIN_BYTES.max((req.esp_mib + ALONGSIDE_MIN_FREE_MIB) * 1024 * 1024);
        if info.size_bytes < min_bytes {
            return Err(InstallerError::Validation(format!(
                "target device too small ({} bytes < minimum {} bytes)",
                info.size_bytes, min_bytes
            )));
        }
    }
    if !(8..=511).contains(&req.luks_passphrase.len()) || !req.luks_passphrase.bytes().all(|b| (0x20..=0x7e).contains(&b)) {
        return Err(InstallerError::Validation(
            "LUKS2 passphrase must contain 8 to 511 printable ASCII characters (US keyboard at boot)".into(),
        ));
    }
    if !is_valid_hostname(&req.hostname) {
        return Err(InstallerError::Validation(format!(
            "invalid hostname: {:?} (must be 1-63 ASCII letters, digits, or '-', without leading/trailing '-')",
            req.hostname
        )));
    }
    let first = req.username.as_bytes().first().copied().unwrap_or(0);
    let reserved = req.username != "furuser" && fs::read_to_string("/etc/passwd")?
        .lines().any(|line| line.split(':').next() == Some(req.username.as_str()));
    if reserved || req.username == "root" || req.username.len() > 32 || !(first.is_ascii_lowercase() || first == b'_') || !req.username.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-') {
        return Err(InstallerError::Validation(format!("invalid username: {:?}", req.username)));
    }
    if req.timezone.is_empty()
        || req.timezone.starts_with('/')
        || req.timezone.contains("..")
        || req.timezone.contains('\n')
        || req.timezone.contains('\r')
    {
        return Err(InstallerError::Validation(format!("invalid timezone: {:?}", req.timezone)));
    }
    if req.locale.is_empty() || req.locale.contains('\n') || req.locale.contains('\r') {
        return Err(InstallerError::Validation(format!("invalid locale: {:?}", req.locale)));
    }
    if req.user_password.contains('\n') || req.user_password.contains('\r') || req.user_password.contains('\0') {
        return Err(InstallerError::Validation("invalid user_password characters".into()));
    }
    if req.root_password.contains('\n') || req.root_password.contains('\r') || req.root_password.contains('\0') {
        return Err(InstallerError::Validation("invalid root_password characters".into()));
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

fn lookup_esp_partition(
    req: &InstallRequest,
    ins: &DiskInspection,
    sys_block_root: &Path,
    proc_mounts_path: &Path,
) -> Result<PartitionInfo> {
    let esp_path = req
        .esp_partition
        .as_deref()
        .filter(|s| !s.is_empty())
        .map(|s| s.to_string())
        .or_else(|| ins.detected_esp.clone())
        .ok_or_else(|| {
            InstallerError::Validation(
                "no EFI System Partition (ESP) specified or detected on target disk".into(),
            )
        })?;
    if let Some(found) = ins.partitions.iter().find(|p| p.path == esp_path) {
        return Ok(found.clone());
    }
    let (esp_disk, _) = split_partition_path(&esp_path)?;
    let esp_ins = inspect_disk(&esp_disk, sys_block_root, proc_mounts_path)?;
    esp_ins
        .partitions
        .into_iter()
        .find(|p| p.path == esp_path)
        .ok_or_else(|| {
            InstallerError::SafetyViolation(format!("specified ESP partition {esp_path} not found"))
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

    let mut resolved_esp = req.esp_partition.clone();
    let partitions = match req.mode {
        InstallMode::WipeDisk => vec![
            PartitionSpec {
                index: 1,
                label: "FURRBYTEESP".to_string(),
                gpt_type: GPT_ESP_GUID.to_string(),
                filesystem: "vfat (FAT32)".to_string(),
                size_mib: Some(req.esp_mib),
            },
            PartitionSpec {
                index: 2,
                label: "FURRBYTE_LUKS".to_string(),
                gpt_type: GPT_LINUX_FS_GUID.to_string(),
                filesystem: "LUKS2 -> Btrfs".to_string(),
                size_mib: None,
            },
        ],
        InstallMode::Alongside => {
            let ins = inspect_disk(&req.target_device, sys_block_root, proc_mounts_path)?;
            let esp = lookup_esp_partition(req, &ins, sys_block_root, proc_mounts_path)?;
            validate_dualboot_layout(&ins, req, &esp)?;
            resolved_esp = Some(esp.path.clone());
            let next_idx = next_partition_index(&ins.partitions);
            let free_mib = ins.largest_free_bytes / (1024 * 1024);
            vec![
                PartitionSpec {
                    index: esp.number,
                    label: format!("Existing ESP ({})", esp.path),
                    gpt_type: GPT_ESP_GUID.to_string(),
                    filesystem: "vfat (shared read/write, NOT formatted)".to_string(),
                    size_mib: Some(esp.size_bytes / (1024 * 1024)),
                },
                PartitionSpec {
                    index: next_idx,
                    label: "FURRBYTEBOOT".to_string(),
                    gpt_type: GPT_LINUX_FS_GUID.to_string(),
                    filesystem: "ext4 (/boot)".to_string(),
                    size_mib: Some(req.boot_mib),
                },
                PartitionSpec {
                    index: next_idx + 1,
                    label: "FURRBYTE_LUKS".to_string(),
                    gpt_type: GPT_LINUX_FS_GUID.to_string(),
                    filesystem: "LUKS2 -> Btrfs".to_string(),
                    size_mib: Some(free_mib.saturating_sub(req.boot_mib)),
                },
            ]
        }
        InstallMode::UsePartition => {
            let ins = inspect_disk(&req.target_device, sys_block_root, proc_mounts_path)?;
            let esp = lookup_esp_partition(req, &ins, sys_block_root, proc_mounts_path)?;
            validate_dualboot_layout(&ins, req, &esp)?;
            resolved_esp = Some(esp.path.clone());
            let root_path = req.root_partition.as_deref().ok_or_else(|| {
                InstallerError::Validation("use-partition mode requires --root-partition".into())
            })?;
            let root_p = ins
                .partitions
                .iter()
                .find(|p| p.path == root_path)
                .ok_or_else(|| {
                    InstallerError::SafetyViolation(format!(
                        "root partition {root_path} does not exist on target disk {}",
                        ins.device
                    ))
                })?;
            vec![
                PartitionSpec {
                    index: esp.number,
                    label: format!("Existing ESP ({})", esp.path),
                    gpt_type: GPT_ESP_GUID.to_string(),
                    filesystem: "vfat (shared read/write, NOT formatted)".to_string(),
                    size_mib: Some(esp.size_bytes / (1024 * 1024)),
                },
                PartitionSpec {
                    index: root_p.number,
                    label: format!("Target Partition ({})", root_p.path),
                    gpt_type: GPT_LINUX_FS_GUID.to_string(),
                    filesystem: "LUKS2 -> Btrfs".to_string(),
                    size_mib: Some(root_p.size_bytes / (1024 * 1024)),
                },
            ]
        }
    };

    let pkgs = discover_fur_packages(&req.packages_dir)?;
    let pkg_names: Vec<String> = pkgs
        .iter()
        .filter_map(|p| p.file_name().and_then(|n| n.to_str()).map(|s| s.to_string()))
        .collect();

    Ok(InstallPlan {
        schema_version: 1,
        generated_at_utc: Utc::now(),
        mode: req.mode,
        target_device: info.path,
        verified_serial: info.serial,
        verified_size_bytes: info.size_bytes,
        esp_partition: resolved_esp,
        root_partition: req.root_partition.clone(),
        boot_mib: req.boot_mib,
        hostname: req.hostname.clone(),
        username: req.username.clone(),
        timezone: req.timezone.clone(),
        locale: req.locale.clone(),
        esp_mib: req.esp_mib,
        partitions,
        btrfs_subvolumes: default_btrfs_subvolumes(),
        packages_count: pkg_names.len(),
        packages: pkg_names,
        dry_run: req.dry_run,
    })
}

pub fn render_fstab(esp_uuid: &str, btrfs_uuid: &str) -> String {
    render_fstab_with_boot(esp_uuid, btrfs_uuid, None)
}

pub fn render_fstab_with_boot(esp_uuid: &str, btrfs_uuid: &str, boot_uuid: Option<&str>) -> String {
    let boot_line = boot_uuid
        .map(|u| format!("UUID={u} /boot ext4 defaults,noatime,x-systemd.device-timeout=5s 0 2\n"))
        .unwrap_or_default();
    format!(
        "# /etc/fstab generated by furrbyte-installer (LUKS2 /dev/mapper/furrbyte_root -> btrfs UUID={btrfs_uuid})\n\
         /dev/mapper/furrbyte_root / btrfs subvol=@,compress=zstd:1,noatime 0 0\n\
         /dev/mapper/furrbyte_root /home btrfs subvol=@home,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         /dev/mapper/furrbyte_root /var/log btrfs subvol=@var-log,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         /dev/mapper/furrbyte_root /.snapshots btrfs subvol=@snapshots,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         {boot_line}UUID={esp_uuid} /boot/efi vfat umask=0077,shortname=winnt,x-systemd.device-timeout=5s,nofail 0 2\n"
    )
}

pub fn render_crypttab(luks_uuid: &str) -> String {
    format!("# /etc/crypttab generated by furrbyte-installer\nfurrbyte_root UUID={luks_uuid} none luks,discard\n")
}

pub fn render_grub_cfg(luks_uuid: &str, kernel_rel: &str, has_initramfs: bool) -> String {
    render_grub_cfg_for_mode(luks_uuid, kernel_rel, has_initramfs, None, "/boot", None, false)
}

pub fn render_grub_cfg_for_mode(
    luks_uuid: &str,
    kernel_rel: &str,
    has_initramfs: bool,
    boot_search_uuid: Option<&str>,
    boot_prefix: &str,
    esp_windows_uuid: Option<&str>,
    enable_serial: bool,
) -> String {
    let search_line = match boot_search_uuid {
        Some(u) => format!("    search --no-floppy --fs-uuid --set=root {u}\n"),
        None => "    search --no-floppy --label FURRBYTEESP --set=root\n".to_string(),
    };
    let kpath = format!("{boot_prefix}/vmlinuz-{kernel_rel}");
    let ipath = format!("{boot_prefix}/initramfs-{kernel_rel}.img");
    let initrd_line = if has_initramfs {
        format!("    initrd {ipath}\n")
    } else {
        String::new()
    };
    let timeout = if esp_windows_uuid.is_some() { 5 } else { 2 };
    let serial_header = if enable_serial {
        "serial --unit=0 --speed=115200\n\
         terminal_input serial console\n\
         terminal_output serial console\n"
    } else {
        ""
    };
    let console_args = if enable_serial {
        "console=ttyS0,115200n8 console=tty0"
    } else {
        "console=tty0"
    };
    let win_entry = esp_windows_uuid
        .map(|u| {
            format!(
                "\nmenuentry \"Windows Boot Manager\" {{\n\
                 \x20   search --no-floppy --fs-uuid --set=root {u}\n\
                 \x20   chainloader /EFI/Microsoft/Boot/bootmgfw.efi\n\
                 }}\n"
            )
        })
        .unwrap_or_default();
    format!(
        "set default=0\n\
         set timeout={timeout}\n\
         {serial_header}\n\
         menuentry \"Furrbyte Linux ({kernel_rel})\" {{\n\
         {search_line}\
         \x20   linux {kpath} rd.luks.uuid={luks_uuid} root=/dev/mapper/furrbyte_root rootfstype=btrfs rootflags=subvol=@ rw rootwait {console_args} lsm=landlock,lockdown,yama,integrity,apparmor apparmor=1\n\
         {initrd_line}}}{win_entry}"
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

fn check_esp_free_bytes(esp_part: &str, min_free_bytes: u64) -> Result<()> {
    const CHK_MNT: &str = "/mnt/furrbyte-esp-check";
    fs::create_dir_all(CHK_MNT)?;
    run_cmd("mount", &["-o", "ro", esp_part, CHK_MNT], None)?;
    let res = (|| -> Result<()> {
        let out = run_cmd("df", &["-B1", "--output=avail", CHK_MNT], None)?;
        let avail: u64 = out
            .lines()
            .last()
            .and_then(|l| l.trim().parse().ok())
            .ok_or_else(|| InstallerError::Validation(format!("cannot determine free bytes on {esp_part}: {out}")))?;
        if avail < min_free_bytes {
            return Err(InstallerError::SafetyViolation(format!(
                "existing ESP {esp_part} has only {} MiB free (< {} MiB required); free space on the EFI System Partition before installing",
                avail / (1024 * 1024),
                min_free_bytes / (1024 * 1024)
            )));
        }
        Ok(())
    })();
    let _ = run_cmd("umount", &[CHK_MNT], None);
    let _ = fs::remove_dir(CHK_MNT);
    res
}

/// RAII cleanup & rollback guard for destructive installations.
/// Unmounts target submounts, closes LUKS2 mappings, and on early error in
/// `alongside` mode deletes any newly appended partitions so retry succeeds.
struct InstallCleanupGuard {
    disk_dev: String,
    mounted_paths: Vec<PathBuf>,
    luks_name: Option<String>,
    appended_part_nums: Vec<u32>,
    committed: bool,
}

impl InstallCleanupGuard {
    fn new(disk_dev: String) -> Self {
        Self {
            disk_dev,
            mounted_paths: Vec::new(),
            luks_name: None,
            appended_part_nums: Vec::new(),
            committed: false,
        }
    }

    fn record_mount(&mut self, path: PathBuf) {
        self.mounted_paths.push(path);
    }

    fn pop_mount(&mut self, path: &Path) {
        if let Some(pos) = self.mounted_paths.iter().rposition(|p| p == path) {
            self.mounted_paths.remove(pos);
        }
    }

    fn set_luks_open(&mut self, name: &str) {
        self.luks_name = Some(name.to_string());
    }

    fn set_appended_partitions(&mut self, nums: Vec<u32>) {
        self.appended_part_nums = nums;
    }

    fn disarm_partition_rollback(&mut self) {
        self.committed = true;
    }

    fn cleanup_mounts_and_luks(&mut self) -> bool {
        let mut all_ok = true;
        if !self.mounted_paths.is_empty() || self.luks_name.is_some() {
            let _ = run_cmd("sync", &[], None);
        }
        while let Some(mp) = self.mounted_paths.pop() {
            match mp.to_str() {
                Some(mp_str) => {
                    if let Err(e) = run_cmd("umount", &[mp_str], None) {
                        eprintln!("WARN: failed to unmount {}: {e}", mp.display());
                        all_ok = false;
                    }
                }
                None => {
                    all_ok = false;
                }
            }
        }
        if let Some(name) = self.luks_name.take() {
            if let Err(e) = run_cmd("cryptsetup", &["close", &name], None) {
                eprintln!("WARN: failed to close LUKS2 mapping {name}: {e}");
                all_ok = false;
            }
        }
        all_ok
    }

    fn rollback_appended_partitions(&mut self) {
        if self.committed || self.appended_part_nums.is_empty() {
            return;
        }
        let num_strs: Vec<String> = self.appended_part_nums.iter().map(|n| n.to_string()).collect();
        let mut args: Vec<&str> = Vec::with_capacity(2 + num_strs.len());
        args.push("--delete");
        args.push(&self.disk_dev);
        for s in &num_strs {
            args.push(s.as_str());
        }
        if let Err(e) = run_cmd("sfdisk", &args, None) {
            eprintln!(
                "WARN: failed to roll back newly appended partitions {:?} on {}: {e}",
                self.appended_part_nums, self.disk_dev
            );
        } else {
            let _ = run_cmd("partx", &["-u", &self.disk_dev], None);
            let _ = run_cmd("udevadm", &["settle"], None);
        }
        self.appended_part_nums.clear();
    }
}

impl Drop for InstallCleanupGuard {
    fn drop(&mut self) {
        let _ = self.cleanup_mounts_and_luks();
        self.rollback_appended_partitions();
    }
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
            mode: req.mode,
            dry_run: true,
            status: "DRY_RUN_VALIDATED".to_string(),
            target_device: plan.target_device,
            verified_serial: plan.verified_serial,
            verified_size_bytes: plan.verified_size_bytes,
            esp_uuid: None,
            boot_uuid: None,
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

    if req.user_password.is_empty() || req.root_password.is_empty() {
        return Err(InstallerError::Validation("installation requires explicit user and root passwords".into()));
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
    let _ = path_to_str(initramfs, "initramfs")?;
    let pubkey_str = path_to_str(&req.pubkey_path, "pubkey")?;

    // Fail closed if UEFI Secure Boot is enabled (unsigned GRUB would fail to boot).
    check_secure_boot_disabled(Path::new(SECURE_BOOT_EFIVAR_PATH))?;

    let mapper_dev = "/dev/mapper/furrbyte_root";
    let target_mnt = Path::new("/mnt/furrbyte-install-target");
    let root_str = "/mnt/furrbyte-install-target";

    // Fail fast if a previous install left a stale mapper or target mount.
    check_no_stale_install_state(Path::new(mapper_dev), target_mnt, proc_mounts_path)?;

    // Dual-boot modes preserve EFI/BOOT/BOOTX64.EFI for Windows, so UEFI NVRAM registration is mandatory.
    let nvram_required = matches!(req.mode, InstallMode::Alongside | InstallMode::UsePartition);
    if nvram_required {
        if !Path::new("/sys/firmware/efi/efivars").is_dir() {
            return Err(InstallerError::SafetyViolation(
                "/sys/firmware/efi/efivars is not available; dual-boot installation requires UEFI NVRAM access to register Furrbyte Linux".into(),
            ));
        }
        if find_efibootmgr().is_none() {
            return Err(InstallerError::SafetyViolation(
                "efibootmgr binary not found; dual-boot installation requires efibootmgr to register Furrbyte Linux".into(),
            ));
        }
    }

    let mut steps = Vec::new();
    let dev = &plan.target_device;
    let mut guard = InstallCleanupGuard::new(dev.clone());
    let esp_part: String;
    let boot_part: Option<String>;
    let luks_part: String;
    let esp_uuid: String;
    let mut boot_uuid: Option<String> = None;

    match req.mode {
        InstallMode::WipeDisk => {
            let p1 = partition_path(dev, 1);
            let p2 = partition_path(dev, 2);
            emit_progress(5, "Partitioning target disk (GPT + ESP + LUKS2)...");
            let sfdisk_script = format!(
                "label: gpt\n\
                 size={}M, type={GPT_ESP_GUID}, name=\"EFI System\"\n\
                 type={GPT_LINUX_FS_GUID}, name=\"Furrbyte LUKS2\"\n",
                req.esp_mib
            );
            run_cmd("sfdisk", &["--wipe", "always", dev], Some(sfdisk_script.as_bytes()))?;
            let _ = run_cmd("udevadm", &["settle"], None);
            steps.push("partitioned_gpt_esp_and_luks2".to_string());

            emit_progress(15, "Formatting EFI System Partition (FAT32)...");
            run_cmd("mkfs.vfat", &["-F", "32", "-n", "FURRBYTEESP", &p1], None)?;
            esp_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", &p1], None)?;
            steps.push(format!("formatted_esp_fat32:{esp_uuid}"));
            esp_part = p1;
            boot_part = None;
            luks_part = p2;
        }
        InstallMode::Alongside => {
            let ins = inspect_disk(dev, sys_block_root, proc_mounts_path)?;
            let esp_info = lookup_esp_partition(req, &ins, sys_block_root, proc_mounts_path)?;
            validate_dualboot_layout(&ins, req, &esp_info)?;
            emit_progress(3, "Validating existing ESP free space before modifying partitions...");
            check_esp_free_bytes(&esp_info.path, DUALBOOT_MIN_ESP_FREE_BYTES)?;
            let existing_part_nums: HashSet<u32> = ins.partitions.iter().map(|p| p.number).collect();

            let sector_sz = ins.sector_size.max(512);
            let align = ((1024 * 1024) / sector_sz).max(1);
            let boot_start = ins.largest_free_start_sector;
            let boot_sectors = (((req.boot_mib * 1024 * 1024) / sector_sz) / align) * align;
            let luks_start = boot_start + boot_sectors;
            let luks_sectors = ((ins.largest_free_end_sector + 1 - luks_start) / align) * align;

            emit_progress(5, "Adding Furrbyte Boot + LUKS2 partitions in unallocated space...");
            let append_script = format!(
                "start={boot_start}, size={boot_sectors}, type={GPT_LINUX_FS_GUID}, name=\"Furrbyte Boot\"\n\
                 start={luks_start}, size={luks_sectors}, type={GPT_LINUX_FS_GUID}, name=\"Furrbyte LUKS2\"\n"
            );
            run_cmd("sfdisk", &["--append", "--no-reread", dev], Some(append_script.as_bytes()))?;
            let _ = run_cmd("partx", &["-u", dev], None);
            let _ = run_cmd("udevadm", &["settle"], None);

            let ins_after = inspect_disk(dev, sys_block_root, proc_mounts_path)?;
            let mut added_nums: Vec<u32> = ins_after
                .partitions
                .iter()
                .filter(|p| !existing_part_nums.contains(&p.number))
                .map(|p| p.number)
                .collect();
            added_nums.sort_unstable();
            guard.set_appended_partitions(added_nums);

            let b_node = ins_after
                .partitions
                .iter()
                .find(|p| p.start_sector == boot_start)
                .map(|p| p.path.clone())
                .ok_or_else(|| InstallerError::Validation("failed to locate new Furrbyte Boot partition".into()))?;
            let l_node = ins_after
                .partitions
                .iter()
                .find(|p| p.start_sector == luks_start)
                .map(|p| p.path.clone())
                .ok_or_else(|| InstallerError::Validation("failed to locate new Furrbyte LUKS2 partition".into()))?;
            for node in [&b_node, &l_node] {
                for _ in 0..25 {
                    if Path::new(node).exists() {
                        break;
                    }
                    std::thread::sleep(std::time::Duration::from_millis(100));
                }
            }
            steps.push(format!("appended_alongside_partitions:{b_node},{l_node}"));

            emit_progress(15, "Formatting /boot (ext4) without touching Windows partitions...");
            let mkfs_ext4 = if Path::new("/usr/sbin/mkfs.ext4").exists() {
                "/usr/sbin/mkfs.ext4"
            } else {
                "mkfs.ext4"
            };
            run_cmd(mkfs_ext4, &["-F", "-L", "FURRBYTEBOOT", &b_node], None)?;
            let bu = run_cmd("blkid", &["-s", "UUID", "-o", "value", &b_node], None)?;
            boot_uuid = Some(bu.clone());
            esp_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", &esp_info.path], None)?;
            steps.push(format!("formatted_boot_ext4:{bu};reused_esp:{esp_uuid}"));
            esp_part = esp_info.path;
            boot_part = Some(b_node);
            luks_part = l_node;
        }
        InstallMode::UsePartition => {
            let ins = inspect_disk(dev, sys_block_root, proc_mounts_path)?;
            let esp_info = lookup_esp_partition(req, &ins, sys_block_root, proc_mounts_path)?;
            validate_dualboot_layout(&ins, req, &esp_info)?;
            let root_path = req.root_partition.clone().ok_or_else(|| {
                InstallerError::Validation("use-partition mode requires --root-partition".into())
            })?;
            emit_progress(5, "Validating existing ESP free space before formatting partition...");
            check_esp_free_bytes(&esp_info.path, DUALBOOT_MIN_ESP_FREE_BYTES)?;
            let (root_disk, root_part_num) = split_partition_path(&root_path)?;
            let root_part_num_str = root_part_num.to_string();
            run_cmd(
                "sfdisk",
                &["--part-type", &root_disk, &root_part_num_str, GPT_LINUX_FS_GUID],
                None,
            )?;
            let _ = run_cmd("udevadm", &["settle"], None);
            esp_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", &esp_info.path], None)?;
            steps.push(format!(
                "validated_existing_esp:{esp_uuid};set_gpt_linux_fs_type:{root_path}"
            ));
            esp_part = esp_info.path;
            boot_part = None;
            luks_part = root_path;
        }
    }

    // 3. LUKS2 format + open
    emit_progress(25, "Encrypting root partition (LUKS2)...");
    run_cmd(
        "cryptsetup",
        &[
            "luksFormat",
            "--type",
            "luks2",
            "--pbkdf",
            "argon2id",
            "--batch-mode",
            &luks_part,
            "-",
        ],
        Some(req.luks_passphrase.as_bytes()),
    )?;
    let luks_uuid = run_cmd("cryptsetup", &["luksUUID", &luks_part], None)?;
    run_cmd(
        "cryptsetup",
        &["open", "--key-file", "-", &luks_part, "furrbyte_root"],
        Some(req.luks_passphrase.as_bytes()),
    )?;
    guard.set_luks_open("furrbyte_root");
    steps.push(format!("formatted_and_opened_luks2:{luks_uuid}"));

    fs::create_dir_all(target_mnt)?;

    // 4. Format Btrfs & create subvolumes
    emit_progress(35, "Formatting encrypted volume (Btrfs + subvolumes)...");
    run_cmd("mkfs.btrfs", &["-f", "-L", "FURRBYTE_BTRFS", mapper_dev], None)?;
    let btrfs_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", mapper_dev], None)?;
    run_cmd("mount", &[mapper_dev, root_str], None)?;
    guard.record_mount(target_mnt.to_path_buf());
    for (subvol, _) in default_btrfs_subvolumes() {
        let sv_path = target_mnt.join(&subvol);
        let sv_str = path_to_str(&sv_path, "subvolume")?;
        run_cmd("btrfs", &["subvolume", "create", sv_str], None)?;
    }
    run_cmd("umount", &[root_str], None)?;
    guard.pop_mount(target_mnt);
    steps.push(format!("created_btrfs_subvolumes:{btrfs_uuid}"));

    // 5. Mount @, optional /boot ext4, @home, @var-log, @snapshots, and ESP
    run_cmd("mount", &["-o", "subvol=@,compress=zstd:1,noatime", mapper_dev, root_str], None)?;
    guard.record_mount(target_mnt.to_path_buf());
    for dir in ["home", "var/log", ".snapshots", "boot"] {
        fs::create_dir_all(target_mnt.join(dir))?;
    }
    if let Some(ref bpart) = boot_part {
        let boot_mnt = target_mnt.join("boot");
        let boot_mnt_str = path_to_str(&boot_mnt, "boot mountpoint")?;
        run_cmd("mount", &[bpart.as_str(), boot_mnt_str], None)?;
        guard.record_mount(boot_mnt);
    }
    fs::create_dir_all(target_mnt.join("boot/efi"))?;
    for (subvol, rel) in [("@home", "home"), ("@var-log", "var/log"), ("@snapshots", ".snapshots")] {
        let mp = target_mnt.join(rel);
        let mp_str = path_to_str(&mp, "subvolume mountpoint")?;
        run_cmd(
            "mount",
            &["-o", &format!("subvol={subvol},compress=zstd:1,noatime"), mapper_dev, mp_str],
            None,
        )?;
        guard.record_mount(mp);
    }
    let efi_mnt = target_mnt.join("boot/efi");
    let efi_mnt_str = path_to_str(&efi_mnt, "efi mountpoint")?;
    run_cmd("mount", &[&esp_part, efi_mnt_str], None)?;
    guard.record_mount(efi_mnt);
    steps.push("mounted_target_subvolumes_and_esp".to_string());

    // 6. Install all verified .fur packages via furpkg
    // Keep privileged setuid/setgid packages strictly isolated to the audited exact-name allowlist.
    let pkgs = discover_fur_packages(&req.packages_dir)?;
    emit_progress(45, &format!("Installing {} signed .fur packages...", pkgs.len()));
    run_cmd("furpkg", &["init", "--root", root_str], None)?;
    let mut normal_pkgs: Vec<&str> = Vec::new();
    let mut priv_pkgs: Vec<&str> = Vec::new();
    for p in &pkgs {
        let p_str = path_to_str(p, "package")?;
        let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
        if is_privileged_allowlisted_package(fname) {
            priv_pkgs.push(p_str);
        } else {
            normal_pkgs.push(p_str);
        }
    }
    // Install allowlisted privileged base packages first so normal packages depending on them
    // (e.g. ostree/flatpak -> fuse3, installer/pkg-gui -> polkit) satisfy all dependencies cleanly.
    if !priv_pkgs.is_empty() {
        let mut install_args: Vec<&str> = vec![
            "install",
            "--root",
            root_str,
            "--pubkey",
            pubkey_str,
            "--allow-privileged-bits",
        ];
        install_args.extend(priv_pkgs.iter().copied());
        run_cmd("furpkg", &install_args, None)?;
    }
    if !normal_pkgs.is_empty() {
        let mut install_args: Vec<&str> = vec![
            "install",
            "--root",
            root_str,
            "--pubkey",
            pubkey_str,
        ];
        install_args.extend(normal_pkgs.iter().copied());
        run_cmd("furpkg", &install_args, None)?;
    }
    steps.push(format!("installed_fur_packages:{}", pkgs.len()));

    // 7. System identity, timezone, locale, permissions, fstab, crypttab, udev dm rule, bootloader on ESP
    emit_progress(80, "Configuring system identity, timezone, users and encryption...");
    fs::create_dir_all(target_mnt.join("etc/udev/rules.d"))?;
    fs::write(
        target_mnt.join("etc/udev/rules.d/99-furrbyte-dm.rules"),
        "# Ensure dm-crypt root opened from minimal initramfs is immediately visible to systemd\n\
         KERNEL==\"dm-[0-9]*\", ENV{SYSTEMD_READY}=\"1\", TAG+=\"systemd\"\n",
    )?;
    fs::write(target_mnt.join("etc/fstab"), render_fstab_with_boot(&esp_uuid, &btrfs_uuid, boot_uuid.as_deref()))?;
    fs::write(target_mnt.join("etc/crypttab"), render_crypttab(&luks_uuid))?;
    fs::write(target_mnt.join("etc/hostname"), format!("{}\n", req.hostname))?;
    fs::write(target_mnt.join("etc/hosts"), render_hosts(&req.hostname))?;
    fs::write(target_mnt.join("etc/locale.conf"), format!("LANG={}\n", req.locale))?;
    let zone_src = target_mnt.join("usr/share/zoneinfo").join(&req.timezone);
    if zone_src.is_file() {
        let localtime = target_mnt.join("etc/localtime");
        let localtime_str = path_to_str(&localtime, "localtime")?;
        let _ = fs::remove_file(&localtime);
        let _ = run_cmd(
            "ln",
            &["-sfn", &format!("../usr/share/zoneinfo/{}", req.timezone), localtime_str],
            None,
        );
    }
    if target_mnt.join("usr/lib/os-release").is_file() {
        let os_release = target_mnt.join("etc/os-release");
        let os_release_str = path_to_str(&os_release, "os-release")?;
        run_cmd("ln", &["-sfn", "../usr/lib/os-release", os_release_str], None)?;
    }
    // Empty machine-id so installed OS generates unique identity on first boot
    fs::write(target_mnt.join("etc/machine-id"), "")?;
    // Apply requested primary user (add to desktop/hardware groups) and passwords.
    // Remove the pre-baked Live demo account `furuser` whenever the user chooses a custom username
    // so the installed system contains only their account (assigned UID 1000 cleanly).
    let _ = fs::create_dir_all(target_mnt.join("etc/skel"));
    if req.username != "furuser"
        && run_cmd("chroot", &[root_str, "/usr/bin/getent", "passwd", "furuser"], None).is_ok()
    {
        // Packaged home files have normalized ownership. Remove the account
        // separately so shadow does not reject the root-owned template home.
        run_cmd("chroot", &[root_str, "/usr/sbin/userdel", "furuser"], None)?;
        if run_cmd("chroot", &[root_str, "/usr/bin/getent", "group", "furuser"], None).is_ok() {
            run_cmd("chroot", &[root_str, "/usr/sbin/groupdel", "furuser"], None)?;
        }
        let live_home = target_mnt.join("home/furuser");
        if live_home.exists() {
            fs::remove_dir_all(&live_home)?;
        }
    }
    let account_exists = run_cmd("chroot", &[root_str, "/usr/bin/getent", "passwd", &req.username], None).is_ok();
    if account_exists && req.username != "furuser" {
        return Err(InstallerError::SafetyViolation(format!("account {} is already present in the target system", req.username)));
    }
    if !account_exists {
        run_cmd(
            "chroot",
            &[root_str, "/usr/sbin/useradd", "-m", "-s", "/bin/bash", &req.username],
            None,
        )?;
    }
    for grp in ["wheel", "audio", "video", "input"] {
        if run_cmd("chroot", &[root_str, "/usr/bin/getent", "group", grp], None).is_ok() {
            let _ = run_cmd("chroot", &[root_str, "/usr/sbin/usermod", "-aG", grp, &req.username], None);
        }
    }
    let pw_payload = format!("root:{}\n{}:{}\n", req.root_password, req.username, req.user_password);
    run_cmd(
        "chroot",
        &[root_str, "/usr/sbin/chpasswd"],
        Some(pw_payload.as_bytes()),
    )?;

    // Install public verification trust anchors (zero private keys) into installed /etc/furpkg (mandatory)
    let target_furpkg_etc = target_mnt.join("etc/furpkg");
    fs::create_dir_all(&target_furpkg_etc)?;
    fs::copy(&req.pubkey_path, target_furpkg_etc.join("dev-pkg.pub"))?;
    let live_tuf_root = Path::new("/etc/furpkg/dev-repo-root.json");
    let target_tuf_root = target_furpkg_etc.join("dev-repo-root.json");
    if live_tuf_root.is_file() {
        let _ = fs::copy(live_tuf_root, &target_tuf_root);
        if target_tuf_root.is_file() {
            let target_tuf_root_str = path_to_str(&target_tuf_root, "tuf root")?;
            let _ = run_cmd(
                "furpkg",
                &[
                    "repo-add",
                    "--root",
                    root_str,
                    "--name",
                    "dev",
                    "--url",
                    "https://repo.furrbyte.org",
                    "--trusted-root",
                    target_tuf_root_str,
                ],
                None,
            );
        }
    }

    // Copy kernel + initramfs and configure UEFI GRUB bootloader
    emit_progress(90, "Installing GRUB UEFI bootloader & initramfs...");
    let esp_efi_boot = target_mnt.join("boot/efi/EFI/BOOT");
    let esp_efi_fb = target_mnt.join("boot/efi/EFI/furrbyte");
    fs::create_dir_all(&esp_efi_boot)?;
    fs::create_dir_all(&esp_efi_fb)?;
    fs::create_dir_all(target_mnt.join("boot/grub"))?;

    let kernel_rel = discover_kernel_release(&target_mnt.join("boot"))?;
    let vmlinuz_src = target_mnt.join(format!("boot/vmlinuz-{kernel_rel}"));
    let win_bootmgfw = target_mnt.join("boot/efi/EFI/Microsoft/Boot/bootmgfw.efi");
    let win_esp_uuid = if win_bootmgfw.is_file() {
        Some(esp_uuid.as_str())
    } else {
        None
    };
    let enable_serial = detect_serial_console(Path::new("/proc/cmdline"));

    let loader_cfg = format!("search --no-floppy --fs-uuid --set=root {esp_uuid}\nconfigfile /EFI/furrbyte/grub.cfg\n");
    fs::write(target_mnt.join("boot/grub/furrbyte-loader.cfg"), loader_cfg)?;
    let grub_modules = "part_gpt ext2 btrfs fat iso9660 search search_label search_fs_uuid linux normal chain serial terminal terminfo configfile echo all_video efi_gop";
    match req.mode {
        InstallMode::WipeDisk => {
            let esp_boot = target_mnt.join("boot/efi/boot");
            let esp_grub = target_mnt.join("boot/efi/boot/grub");
            fs::create_dir_all(&esp_boot)?;
            fs::create_dir_all(&esp_grub)?;
            fs::copy(&vmlinuz_src, esp_boot.join(format!("vmlinuz-{kernel_rel}")))?;
            fs::copy(initramfs, esp_boot.join(format!("initramfs-{kernel_rel}.img")))?;
            let grub_cfg = render_grub_cfg_for_mode(&luks_uuid, &kernel_rel, true, Some(&esp_uuid), "/boot", win_esp_uuid, enable_serial);
            fs::write(esp_grub.join("grub.cfg"), &grub_cfg)?;
            fs::write(esp_efi_fb.join("grub.cfg"), &grub_cfg)?;
            fs::write(target_mnt.join("boot/grub/grub.cfg"), &grub_cfg)?;

            run_cmd(
                "chroot",
                &[
                    root_str,
                    "/usr/bin/grub-mkstandalone",
                    "-O",
                    "x86_64-efi",
                    "-o",
                    "/boot/efi/EFI/BOOT/BOOTX64.EFI",
                    &format!("--modules={grub_modules}"),
                    "boot/grub/grub.cfg=/boot/grub/furrbyte-loader.cfg",
                ],
                None,
            )?;
            fs::copy(esp_efi_boot.join("BOOTX64.EFI"), esp_efi_fb.join("grubx64.efi"))?;
        }
        InstallMode::Alongside => {
            fs::copy(initramfs, target_mnt.join(format!("boot/initramfs-{kernel_rel}.img")))?;
            let bu = boot_uuid.as_deref().ok_or_else(|| {
                InstallerError::Validation("missing /boot ext4 UUID in alongside mode".into())
            })?;
            let grub_cfg = render_grub_cfg_for_mode(&luks_uuid, &kernel_rel, true, Some(bu), "", win_esp_uuid, enable_serial);
            fs::write(target_mnt.join("boot/grub/grub.cfg"), &grub_cfg)?;
            fs::write(esp_efi_fb.join("grub.cfg"), &grub_cfg)?;

            run_cmd(
                "chroot",
                &[
                    root_str,
                    "/usr/bin/grub-mkstandalone",
                    "-O",
                    "x86_64-efi",
                    "-o",
                    "/boot/efi/EFI/furrbyte/grubx64.efi",
                    &format!("--modules={grub_modules}"),
                    "boot/grub/grub.cfg=/boot/grub/furrbyte-loader.cfg",
                ],
                None,
            )?;
            if !esp_efi_boot.join("BOOTX64.EFI").exists() {
                fs::copy(esp_efi_fb.join("grubx64.efi"), esp_efi_boot.join("BOOTX64.EFI"))?;
            }
        }
        InstallMode::UsePartition => {
            fs::copy(initramfs, target_mnt.join(format!("boot/initramfs-{kernel_rel}.img")))?;
            fs::copy(&vmlinuz_src, esp_efi_fb.join(format!("vmlinuz-{kernel_rel}")))?;
            fs::copy(initramfs, esp_efi_fb.join(format!("initramfs-{kernel_rel}.img")))?;
            let grub_cfg = render_grub_cfg_for_mode(&luks_uuid, &kernel_rel, true, Some(&esp_uuid), "/EFI/furrbyte", win_esp_uuid, enable_serial);
            fs::write(target_mnt.join("boot/grub/grub.cfg"), &grub_cfg)?;
            fs::write(esp_efi_fb.join("grub.cfg"), &grub_cfg)?;

            run_cmd(
                "chroot",
                &[
                    root_str,
                    "/usr/bin/grub-mkstandalone",
                    "-O",
                    "x86_64-efi",
                    "-o",
                    "/boot/efi/EFI/furrbyte/grubx64.efi",
                    &format!("--modules={grub_modules}"),
                    "boot/grub/grub.cfg=/boot/grub/furrbyte-loader.cfg",
                ],
                None,
            )?;
            if !esp_efi_boot.join("BOOTX64.EFI").exists() {
                fs::copy(esp_efi_fb.join("grubx64.efi"), esp_efi_boot.join("BOOTX64.EFI"))?;
            }
        }
    }

    // Deduplicate stale "Furrbyte Linux" NVRAM entries and register the new UEFI boot entry.
    if Path::new("/sys/firmware/efi/efivars").is_dir() {
        if let Some(ebm) = find_efibootmgr() {
            let (esp_disk, esp_part_num) = split_partition_path(&esp_part)?;
            let esp_part_str = esp_part_num.to_string();
            if let Ok(existing_out) = run_cmd(ebm, &[], None) {
                for bootnum in parse_efibootmgr_entries(&existing_out, "Furrbyte Linux") {
                    let _ = run_cmd(ebm, &["-b", &bootnum, "-B"], None);
                }
            }
            match run_cmd(
                ebm,
                &[
                    "--create",
                    "--disk",
                    &esp_disk,
                    "--part",
                    &esp_part_str,
                    "--label",
                    "Furrbyte Linux",
                    "--loader",
                    "\\EFI\\furrbyte\\grubx64.efi",
                ],
                None,
            ) {
                Ok(_) => steps.push("registered_uefi_nvram_boot_entry".to_string()),
                Err(e) if nvram_required => {
                    return Err(InstallerError::SafetyViolation(format!(
                        "failed to register UEFI NVRAM boot entry for Furrbyte Linux (required in {:?} mode because EFI/BOOT/BOOTX64.EFI is preserved): {e}",
                        req.mode
                    )));
                }
                Err(e) => {
                    eprintln!("WARN: efibootmgr --create failed in wipe-disk mode (fallback EFI/BOOT/BOOTX64.EFI installed): {e}");
                    steps.push(format!("warning_efibootmgr_failed:{e}"));
                }
            }
        } else if nvram_required {
            return Err(InstallerError::SafetyViolation(
                "efibootmgr binary not found; cannot register UEFI NVRAM boot entry required for dual-boot".into(),
            ));
        } else {
            eprintln!("WARN: efibootmgr binary not found; relying on fallback EFI/BOOT/BOOTX64.EFI");
            steps.push("warning_efibootmgr_missing".to_string());
        }
    } else if nvram_required {
        return Err(InstallerError::SafetyViolation(
            "/sys/firmware/efi/efivars is not available; cannot register UEFI NVRAM boot entry required for dual-boot".into(),
        ));
    } else {
        eprintln!("WARN: /sys/firmware/efi/efivars unavailable; relying on fallback EFI/BOOT/BOOTX64.EFI");
        steps.push("warning_efivars_unavailable".to_string());
    }

    let tmp_dir = target_mnt.join("tmp");
    let var_tmp_dir = target_mnt.join("var/tmp");
    let root_home = target_mnt.join("root");
    let etc_shadow = target_mnt.join("etc/shadow");
    let _ = run_cmd("chmod", &["1777", path_to_str(&tmp_dir, "tmp")?, path_to_str(&var_tmp_dir, "var/tmp")?], None);
    let _ = run_cmd("chmod", &["0750", path_to_str(&root_home, "root home")?], None);
    let _ = run_cmd("chmod", &["0600", path_to_str(&etc_shadow, "shadow")?], None);
    let home_dir = target_mnt.join("home").join(&req.username);
    if home_dir.is_dir() {
        let home_dir_str = path_to_str(&home_dir, "user home")?;
        if let (Ok(uid), Ok(gid)) = (
            run_cmd("chroot", &[root_str, "/usr/bin/id", "-u", &req.username], None),
            run_cmd("chroot", &[root_str, "/usr/bin/id", "-g", &req.username], None),
        ) {
            let _ = run_cmd("chown", &["-R", &format!("{uid}:{gid}"), home_dir_str], None);
        }
    }
    run_cmd("chroot", &[root_str, "/usr/sbin/ldconfig"], None)?;
    for depmod_rel in ["usr/sbin/depmod", "usr/bin/depmod"] {
        if target_mnt.join(depmod_rel).symlink_metadata().is_ok() {
            run_cmd("chroot", &[root_str, &format!("/{depmod_rel}"), "-a", &kernel_rel], None)?;
            break;
        }
    }
    if target_mnt.join("usr/bin/glib-compile-schemas").exists()
        && target_mnt.join("usr/share/glib-2.0/schemas").is_dir()
    {
        run_cmd(
            "chroot",
            &[root_str, "/usr/bin/glib-compile-schemas", "/usr/share/glib-2.0/schemas"],
            None,
        )?;
    }
    if target_mnt.join("usr/bin/gtk-update-icon-cache").exists()
        && target_mnt.join("usr/share/icons/hicolor/index.theme").is_file()
    {
        let _ = run_cmd(
            "chroot",
            &[root_str, "/usr/bin/gtk-update-icon-cache", "-f", "-t", "/usr/share/icons/hicolor"],
            None,
        );
    }
    steps.push("configured_identity_fstab_crypttab_and_uefi_boot".to_string());

    emit_progress(96, "Enabling desktop, networking, audio and security services...");
    let sys_units = target_mnt.join("usr/lib/systemd/system");
    for unit in [
        "NetworkManager.service",
        "bluetooth.service",
        "furrbyte-apparmor.service",
        "furrbyte-firewall.service",
    ] {
        if sys_units.join(unit).is_file() {
            let _ = run_cmd("systemctl", &["--root", root_str, "enable", unit], None);
        }
    }
    if !enable_serial {
        let _ = run_cmd("systemctl", &["--root", root_str, "disable", "serial-getty@ttyS0.service"], None);
    }
    if sys_units.join("sddm.service").is_file() {
        let root = root_str;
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

    let pkg_count = pkgs.len();

    // Cleanly unmount target filesystems and close LUKS2 mapping; record result honestly.
    let cleanup_ok = guard.cleanup_mounts_and_luks();
    guard.disarm_partition_rollback();
    if cleanup_ok {
        steps.push("unmounted_and_closed_luks2_cleanly".to_string());
    } else {
        steps.push("warning_cleanup_unmount_or_luks_close_failed".to_string());
    }
    emit_progress(100, "Installation complete");

    Ok(InstallReport {
        schema_version: 1,
        completed_at_utc: Utc::now(),
        mode: req.mode,
        dry_run: false,
        status: "INSTALLED_OK".to_string(),
        target_device: plan.target_device,
        verified_serial: plan.verified_serial,
        verified_size_bytes: plan.verified_size_bytes,
        esp_uuid: Some(esp_uuid),
        boot_uuid,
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
            mode: InstallMode::WipeDisk,
            esp_partition: None,
            root_partition: None,
            boot_mib: 512,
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
    fn rejects_active_swap_and_partition_holders_before_format() {
        let td = tempdir().unwrap();
        let req = sample_req(td.path());
        let (sys, mounts) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "");
        let part = sys.join("vdb/vdb1");
        fs::create_dir_all(part.join("holders")).unwrap();
        fs::write(part.join("partition"), "1").unwrap();
        fs::write(td.path().join("swaps"), "Filename Type Size Used Priority\n/dev/vdb1 partition 1024 0 -2\n").unwrap();
        assert!(build_install_plan(&req, &sys, &mounts).unwrap_err().to_string().contains("active swap"));
        fs::remove_file(td.path().join("swaps")).unwrap();
        fs::create_dir(part.join("holders/dm-0")).unwrap();
        assert!(build_install_plan(&req, &sys, &mounts).unwrap_err().to_string().contains("held by dm-0"));
    }

    #[test]
    fn validates_credentials_before_destructive_operations() {
        let td = tempdir().unwrap();
        let mut req = sample_req(td.path());
        let (sys, mounts) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "");
        for password in ["short".into(), "has a newline\n".into(), "парольдиска".into(), "x".repeat(512)] {
            req.luks_passphrase = password;
            assert!(build_install_plan(&req, &sys, &mounts).is_err());
        }
        req.luks_passphrase = "valid test passphrase".into();
        req.dry_run = false;
        req.confirm_destructive_format = true;
        req.root_password.clear();
        assert!(execute_install(&req, &sys, &mounts).unwrap_err().to_string().contains("explicit user and root passwords"));
        req.username = "root".into();
        assert!(build_install_plan(&req, &sys, &mounts).unwrap_err().to_string().contains("invalid username"));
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
        assert!(fstab.contains("/dev/mapper/furrbyte_root / btrfs subvol=@,compress=zstd:1"));
        assert!(fstab.contains("/dev/mapper/furrbyte_root /home btrfs subvol=@home"));
        assert!(!fstab.contains("/dev/dm-0"));
        assert!(fstab.contains("/boot/efi"));

        // Default bare-metal GRUB config MUST NOT enable serial console
        let grub = render_grub_cfg("luks-uuid-1", "6.18.66-furrbyte-alpha", true);
        assert!(grub.contains("rd.luks.uuid=luks-uuid-1"));
        assert!(grub.contains("console=tty0"));
        assert!(!grub.contains("console=ttyS0"));
        assert!(!grub.contains("terminal_input serial"));
        assert!(grub.contains("apparmor=1"));
        assert!(grub.contains("initramfs-6.18.66-furrbyte-alpha.img"));

        // Explicit serial mode (used when live ISO booted with console=ttyS0) enables serial GRUB & kernel console
        let grub_serial = render_grub_cfg_for_mode(
            "luks-uuid-1",
            "6.18.66-furrbyte-alpha",
            true,
            None,
            "/boot",
            None,
            true,
        );
        assert!(grub_serial.contains("serial --unit=0 --speed=115200"));
        assert!(grub_serial.contains("terminal_input serial console"));
        assert!(grub_serial.contains("console=ttyS0,115200n8 console=tty0"));
    }

    #[test]
    fn list_candidate_disks_filters_virtual_and_handles_missing_serial() {
        let td = tempdir().unwrap();
        let sys = td.path().join("sys_block");
        for (name, sectors, model, serial) in [
            ("loop0", 1024u64, "", ""),
            ("sr0", 2048u64, "DVD", "DVD0"),
            ("nvme0n1", 20971520u64, "Samsung SSD 980", ""),
            ("sda", 41943040u64, "Crucial MX500", "MX500-123"),
        ] {
            let d = sys.join(name);
            fs::create_dir_all(d.join("device")).unwrap();
            fs::write(d.join("size"), format!("{sectors}\n")).unwrap();
            if !model.is_empty() {
                fs::write(d.join("device/model"), format!("{model}\n")).unwrap();
            }
            if !serial.is_empty() {
                fs::write(d.join("serial"), format!("{serial}\n")).unwrap();
            }
        }
        let proc_mounts = td.path().join("mounts");
        fs::write(&proc_mounts, "/dev/sda2 /mnt ext4 rw 0 0\n").unwrap();

        let disks = list_candidate_disks(&sys, &proc_mounts).unwrap();
        assert_eq!(disks.len(), 2);
        assert_eq!(disks[0].kernel_name, "nvme0n1");
        assert!(disks[0].serial.starts_with("UNIDENTIFIED-nvme0n1-"));
        assert!(!disks[0].mounted);
        assert_eq!(disks[1].kernel_name, "sda");
        assert_eq!(disks[1].serial, "MX500-123");
        assert!(disks[1].mounted);
    }

    #[test]
    fn parse_passwords_json_accepts_valid_and_rejects_newlines() {
        let p = parse_passwords_json(r#"{"luks_passphrase":"secret-luks","user_password":"u1","root_password":"r1"}"#).unwrap();
        assert_eq!(p.luks_passphrase, "secret-luks");
        assert_eq!(p.user_password.as_deref(), Some("u1"));
        assert_eq!(p.root_password.as_deref(), Some("r1"));
        assert!(parse_passwords_json(r#"{"luks_passphrase":"ok","user_password":"bad\npass"}"#).is_err());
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

    #[test]
    fn split_partition_and_gap_detection_handle_windows_layout() {
        assert_eq!(split_partition_path("/dev/nvme0n1p1").unwrap(), ("/dev/nvme0n1".into(), 1));
        assert_eq!(split_partition_path("/dev/mmcblk0p2").unwrap(), ("/dev/mmcblk0".into(), 2));
        assert_eq!(split_partition_path("/dev/vda4").unwrap(), ("/dev/vda".into(), 4));
        assert!(split_partition_path("/dev/nvme0n1").is_err());

        // Simulated Windows 11 GPT disk: p1 ESP, p2 MSR, p3 C:, middle ~25 GiB gap, p4 WinRE at end
        let gap = find_largest_free_gap(
            2048,
            83886046,
            &[(2048, 204800), (206848, 32768), (239616, 8388608), (81788928, 1048576)],
            512,
        )
        .unwrap();
        assert_eq!(gap, (8628224, 81788927));

        let grub_dual = render_grub_cfg_for_mode(
            "luks-1",
            "6.18.66-furrbyte-alpha",
            true,
            Some("boot-uuid-1"),
            "",
            Some("ESP-UUID-1"),
            false,
        );
        assert!(grub_dual.contains("search --no-floppy --fs-uuid --set=root boot-uuid-1"));
        assert!(grub_dual.contains("linux /vmlinuz-6.18.66-furrbyte-alpha"));
        assert!(!grub_dual.contains("console=ttyS0"));
        assert!(grub_dual.contains("menuentry \"Windows Boot Manager\""));
        assert!(grub_dual.contains("chainloader /EFI/Microsoft/Boot/bootmgfw.efi"));
    }

    #[test]
    fn dualboot_validation_protects_os_and_checks_free_space() {
        let td = tempdir().unwrap();
        let mut req = sample_req(td.path());
        let esp = PartitionInfo {
            path: "/dev/nvme0n1p1".into(),
            number: 1,
            start_sector: 2048,
            size_sectors: 204800,
            size_bytes: 100 * 1024 * 1024,
            part_type: GPT_ESP_GUID.into(),
            name: "EFI system partition".into(),
            fstype: "vfat".into(),
            label: "SYSTEM".into(),
            uuid: "ABCD-1234".into(),
            is_esp: true,
            is_protected_os: true,
            mounted: false,
        };
        let winre = PartitionInfo {
            path: "/dev/nvme0n1p4".into(),
            number: 4,
            start_sector: 81788928,
            size_sectors: 20 * 1024 * 1024 * 1024 / 512,
            size_bytes: 20 * 1024 * 1024 * 1024,
            part_type: GPT_WINRE_GUID.into(),
            name: "Windows Recovery".into(),
            fstype: "ntfs".into(),
            label: "Recovery".into(),
            uuid: "DEAD-BEEF".into(),
            is_esp: false,
            is_protected_os: true,
            mounted: false,
        };
        let linux_part = PartitionInfo {
            path: "/dev/nvme0n1p5".into(),
            number: 5,
            start_sector: 10000000,
            size_sectors: 20 * 1024 * 1024 * 1024 / 512,
            size_bytes: 20 * 1024 * 1024 * 1024,
            part_type: "0FC63DAF-8483-4772-8E79-3D69D8477DE4".into(),
            name: "LinuxTarget".into(),
            fstype: "".into(),
            label: "".into(),
            uuid: "".into(),
            is_esp: false,
            is_protected_os: false,
            mounted: false,
        };
        let mut ins = DiskInspection {
            device: "/dev/nvme0n1".into(),
            serial: "SSD-01".into(),
            size_bytes: 60 * 1024 * 1024 * 1024,
            label: "gpt".into(),
            sector_size: 512,
            first_lba: 2048,
            last_lba: 120000000,
            partitions: vec![esp.clone(), winre.clone(), linux_part.clone()],
            largest_free_start_sector: 8628224,
            largest_free_end_sector: 10000000,
            largest_free_bytes: 2 * 1024 * 1024 * 1024,
            detected_esp: Some(esp.path.clone()),
            windows_detected: true,
        };

        req.target_device = ins.device.clone();
        req.mode = InstallMode::Alongside;
        assert!(validate_dualboot_layout(&ins, &req, &esp).unwrap_err().to_string().contains("insufficient contiguous"));

        ins.largest_free_bytes = 25 * 1024 * 1024 * 1024;
        assert!(validate_dualboot_layout(&ins, &req, &esp).is_ok());

        req.mode = InstallMode::UsePartition;
        req.root_partition = Some(winre.path.clone());
        assert!(validate_dualboot_layout(&ins, &req, &esp).unwrap_err().to_string().contains("protected OS"));

        req.root_partition = Some(linux_part.path.clone());
        assert!(validate_dualboot_layout(&ins, &req, &esp).is_ok());
        for (fs_type, gpt_type) in [("ntfs", ""), ("BitLocker", ""), ("", "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7")] {
            ins.partitions[2].fstype = fs_type.to_string();
            ins.partitions[2].part_type = gpt_type.to_string();
            assert!(validate_dualboot_layout(&ins, &req, &esp).is_err());
        }
    }

    #[test]
    fn parse_lsblk_fallback_detects_nvme_windows_and_70gb_free_space() {
        let td = tempdir().unwrap();
        let disk_bytes: u64 = 512_110_190_592; // 476.9 GiB WD PC SN740 512GB NVMe
        let (sys, mnt) = make_fake_sysfs(td.path(), "nvme0n1", "WD-SN740-TEST", disk_bytes, "");
        let info = probe_block_device("/dev/nvme0n1", &sys, &mnt).unwrap();

        // Exact layout: p1 100M ESP, p2 16M MSR, p3 405.7G NTFS C:, ~70.0 GiB free gap, p4 1.1G WinRE at end
        let lsblk_json = r#"{
            "blockdevices": [
                {
                    "name": "/dev/nvme0n1",
                    "type": "disk",
                    "start": null,
                    "size": 512110190592,
                    "pttype": "gpt",
                    "parttype": null,
                    "partlabel": null,
                    "fstype": null,
                    "label": null,
                    "uuid": null,
                    "log-sec": 512,
                    "children": [
                        {
                            "name": "/dev/nvme0n1p1",
                            "type": "part",
                            "start": 2048,
                            "size": 104857600,
                            "pttype": "gpt",
                            "parttype": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
                            "partlabel": "EFI system partition",
                            "fstype": "vfat",
                            "label": "SYSTEM",
                            "uuid": "ABCD-1234",
                            "log-sec": 512
                        },
                        {
                            "name": "/dev/nvme0n1p2",
                            "type": "part",
                            "start": 206848,
                            "size": 16777216,
                            "pttype": "gpt",
                            "parttype": "e3c9e316-0b5c-4db8-817d-f92df00215ae",
                            "partlabel": "Microsoft reserved partition",
                            "fstype": null,
                            "label": null,
                            "uuid": null,
                            "log-sec": 512
                        },
                        {
                            "name": "/dev/nvme0n1p3",
                            "type": "part",
                            "start": 239616,
                            "size": 435616972800,
                            "pttype": "gpt",
                            "parttype": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",
                            "partlabel": "Basic data partition",
                            "fstype": "ntfs",
                            "label": "Windows",
                            "uuid": "1122334455667788",
                            "log-sec": 512
                        },
                        {
                            "name": "/dev/nvme0n1p4",
                            "type": "part",
                            "start": 997904384,
                            "size": 1181116006,
                            "pttype": "gpt",
                            "parttype": "de94bba4-06d1-4d40-a16a-bfd50179d6ac",
                            "partlabel": "Basic data partition",
                            "fstype": "ntfs",
                            "label": "Recovery",
                            "uuid": "9988776655443322",
                            "log-sec": 512
                        }
                    ]
                }
            ]
        }"#;

        let ins = parse_lsblk_inspection(lsblk_json, &info, &sys, &mnt, false).unwrap();
        assert_eq!(ins.label, "gpt");
        assert_eq!(ins.partitions.len(), 4);
        assert_eq!(ins.detected_esp.as_deref(), Some("/dev/nvme0n1p1"));
        assert!(ins.windows_detected);
        assert!(ins.partitions[0].is_esp);
        assert!(ins.partitions[1].is_protected_os);
        assert!(ins.partitions[3].is_protected_os);
        let free_gib = ins.largest_free_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
        assert!(free_gib > 69.0 && free_gib < 71.0, "expected ~70 GiB free, got {free_gib:.2} GiB");
        assert_eq!(partition_path("/dev/nvme0n1", 5), "/dev/nvme0n1p5");
        assert_eq!(partition_path("/dev/nvme0n1", 6), "/dev/nvme0n1p6");
    }

    #[test]
    fn validates_hostname_strictly_and_renders_etc_hosts() {
        assert!(is_valid_hostname("a"));
        assert!(is_valid_hostname("furrbyte-pc"));
        assert!(is_valid_hostname("Furrbyte01"));
        assert!(is_valid_hostname(&"a".repeat(63)));

        for bad in [
            "",
            "-leading",
            "trailing-",
            "-",
            "has_underscore",
            "has.dot",
            "has space",
            "кириллица",
            &"a".repeat(64),
        ] {
            assert!(!is_valid_hostname(bad), "expected hostname {bad:?} to be rejected");
        }

        let td = tempdir().unwrap();
        let mut req = sample_req(td.path());
        req.hostname = "-bad-host".into();
        let (sys, mnt) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "");
        assert!(build_install_plan(&req, &sys, &mnt).unwrap_err().to_string().contains("invalid hostname"));

        let hosts = render_hosts("my-laptop");
        assert_eq!(hosts, "127.0.0.1 localhost my-laptop\n::1 localhost my-laptop\n");
    }

    #[test]
    fn secure_boot_detection_parses_efivar_and_allows_absent_file() {
        assert!(!is_secure_boot_enabled_bytes(&[]));
        assert!(!is_secure_boot_enabled_bytes(&[6, 0, 0, 0]));
        assert!(!is_secure_boot_enabled_bytes(&[6, 0, 0, 0, 0]));
        assert!(is_secure_boot_enabled_bytes(&[6, 0, 0, 0, 1]));

        let td = tempdir().unwrap();
        let sb_path = td.path().join("SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c");
        // Missing efivar proceeds normally (non-SB VM/test)
        assert!(check_secure_boot_disabled(&sb_path).is_ok());

        // SecureBoot == 0 proceeds normally
        fs::write(&sb_path, [6u8, 0, 0, 0, 0]).unwrap();
        assert!(check_secure_boot_disabled(&sb_path).is_ok());

        // SecureBoot == 1 fails closed with clear guidance
        fs::write(&sb_path, [6u8, 0, 0, 0, 1]).unwrap();
        let err = check_secure_boot_disabled(&sb_path).unwrap_err().to_string();
        assert!(err.contains("Secure Boot"), "{err}");
    }

    #[test]
    fn privileged_package_allowlist_uses_exact_package_name() {
        for allowed in [
            "dbus-1.14.10-1-x86_64.fur",
            "shadow-4.19.3-1-x86_64.fur",
            "util-linux-2.40.2-1-x86_64.fur",
            "polkit-125-1-x86_64.fur",
            "linux-pam-1.6.1-1-x86_64.fur",
            "sudo-1.9.16p2-1-x86_64.fur",
            "fuse3-3.16.2-1-x86_64.fur",
        ] {
            assert!(
                is_privileged_allowlisted_package(allowed),
                "expected {allowed} to be allowlisted"
            );
        }
        for denied in [
            "polkit-qt-1-0.200.0-1-x86_64.fur",
            "dbus-glib-0.112-1-x86_64.fur",
            "dbus-broker-36-1-x86_64.fur",
            "shadow-utils-1.0-1-x86_64.fur",
            "sudo-rs-0.2.0-1-x86_64.fur",
            "fuse3-devel-3.16.2-1-x86_64.fur",
            "polkit-notaversion-x86_64.fur",
            "polkit-125-1-x86_64.tar.gz",
        ] {
            assert!(
                !is_privileged_allowlisted_package(denied),
                "expected {denied} NOT to match allowlist"
            );
        }
        assert_eq!(parse_fur_package_name("polkit-qt-1-0.200.0-1-x86_64.fur"), Some("polkit-qt-1"));
        assert_eq!(parse_fur_package_name("util-linux-2.40.2-1-x86_64.fur"), Some("util-linux"));
    }

    #[test]
    fn next_partition_index_handles_numbering_gaps() {
        let mk_part = |num: u32| PartitionInfo {
            path: format!("/dev/vda{num}"),
            number: num,
            start_sector: 2048,
            size_sectors: 2048,
            size_bytes: 1024 * 1024,
            part_type: GPT_LINUX_FS_GUID.into(),
            name: String::new(),
            fstype: String::new(),
            label: String::new(),
            uuid: String::new(),
            is_esp: false,
            is_protected_os: false,
            mounted: false,
        };
        assert_eq!(next_partition_index(&[]), 1);
        assert_eq!(next_partition_index(&[mk_part(1), mk_part(2), mk_part(5)]), 6);
        assert_eq!(next_partition_index(&[mk_part(4), mk_part(1)]), 5);
    }

    #[test]
    fn wipe_disk_enforces_16gib_minimum() {
        let td = tempdir().unwrap();
        let mut req = sample_req(td.path());

        // 8 GiB USB stick must be rejected
        req.expect_size_bytes = 8 * 1024 * 1024 * 1024;
        let (sys8, mnt8) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "");
        assert!(build_install_plan(&req, &sys8, &mnt8).unwrap_err().to_string().contains("too small"));

        // 15 GiB disk must be rejected
        req.expect_size_bytes = 15 * 1024 * 1024 * 1024;
        let (sys15, mnt15) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "");
        assert!(build_install_plan(&req, &sys15, &mnt15).unwrap_err().to_string().contains("too small"));

        // 16 GiB disk passes
        req.expect_size_bytes = 16 * 1024 * 1024 * 1024;
        let (sys16, mnt16) = make_fake_sysfs(td.path(), "vdb", &req.expect_serial, req.expect_size_bytes, "");
        assert!(build_install_plan(&req, &sys16, &mnt16).is_ok());
    }

    #[test]
    fn serial_console_and_efibootmgr_parsing_and_stale_state_checks() {
        assert!(!cmdline_has_serial_console("furrbyte.live=1 console=tty0 apparmor=1"));
        assert!(!cmdline_has_serial_console("console=ttyS01 console=tty0"));
        assert!(cmdline_has_serial_console("furrbyte.live=1 console=ttyS0,115200n8 console=tty0"));
        assert!(cmdline_has_serial_console("console=ttyS0"));

        let td = tempdir().unwrap();
        let cmdline_file = td.path().join("cmdline");
        assert!(!detect_serial_console(&cmdline_file));
        fs::write(&cmdline_file, "furrbyte.live=1 console=ttyS0,115200n8 console=tty0\n").unwrap();
        assert!(detect_serial_console(&cmdline_file));

        let ebm_out = "\
BootCurrent: 0003\n\
Timeout: 0 seconds\n\
BootOrder: 0004,0003,0001\n\
Boot0001* UEFI QEMU DVD-ROM\n\
Boot0003* Windows Boot Manager\tHD(1,GPT,1111)\n\
Boot0004* Furrbyte Linux\tHD(1,GPT,2222)/File(\\EFI\\furrbyte\\grubx64.efi)\n\
Boot000A  Furrbyte Linux\n\
Boot000B* Furrbyte Linux Recovery\n";
        assert_eq!(
            parse_efibootmgr_entries(ebm_out, "Furrbyte Linux"),
            vec!["0004".to_string(), "000A".to_string()]
        );

        let mapper = td.path().join("furrbyte_root");
        let target_mnt = Path::new("/mnt/furrbyte-install-target");
        let mounts = td.path().join("proc_mounts");
        fs::write(&mounts, "/dev/vda1 / ext4 rw 0 0\n").unwrap();
        assert!(check_no_stale_install_state(&mapper, target_mnt, &mounts).is_ok());

        fs::write(&mapper, b"").unwrap();
        assert!(check_no_stale_install_state(&mapper, target_mnt, &mounts)
            .unwrap_err()
            .to_string()
            .contains("already exists"));
        fs::remove_file(&mapper).unwrap();

        fs::write(&mounts, "/dev/mapper/furrbyte_root /mnt/furrbyte-install-target/home btrfs rw 0 0\n").unwrap();
        assert!(check_no_stale_install_state(&mapper, target_mnt, &mounts)
            .unwrap_err()
            .to_string()
            .contains("already mounted"));
    }
}
