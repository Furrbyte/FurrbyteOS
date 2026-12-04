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

const GPT_ESP_GUID: &str = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B";
const GPT_MSR_GUID: &str = "E3C9E316-0B5C-4DB8-817D-F92DF00215AE";
const GPT_WINRE_GUID: &str = "DE94BBA4-06D1-4D40-A16A-BFD50179D6AC";
const ALONGSIDE_MIN_FREE_MIB: u64 = 12288;
const USE_PART_MIN_ESP_FREE_BYTES: u64 = 64 * 1024 * 1024;
const USE_PART_MIN_ROOT_BYTES: u64 = 12 * 1024 * 1024 * 1024;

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
        let min_bytes = (req.esp_mib + 4096) * 1024 * 1024;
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
    if req.hostname.is_empty() || !req.hostname.chars().all(|c| c.is_ascii_alphanumeric() || c == '-') {
        return Err(InstallerError::Validation(format!("invalid hostname: {:?}", req.hostname)));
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
                gpt_type: "0FC63DAF-8483-4772-8E79-3D69D8477DE4".to_string(),
                filesystem: "LUKS2 -> Btrfs".to_string(),
                size_mib: None,
            },
        ],
        InstallMode::Alongside => {
            let ins = inspect_disk(&req.target_device, sys_block_root, proc_mounts_path)?;
            let esp = lookup_esp_partition(req, &ins, sys_block_root, proc_mounts_path)?;
            validate_dualboot_layout(&ins, req, &esp)?;
            resolved_esp = Some(esp.path.clone());
            let next_idx = ins.partitions.iter().map(|p| p.number).max().unwrap_or(0) + 1;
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
                    gpt_type: "0FC63DAF-8483-4772-8E79-3D69D8477DE4".to_string(),
                    filesystem: "ext4 (/boot)".to_string(),
                    size_mib: Some(req.boot_mib),
                },
                PartitionSpec {
                    index: next_idx + 1,
                    label: "FURRBYTE_LUKS".to_string(),
                    gpt_type: "0FC63DAF-8483-4772-8E79-3D69D8477DE4".to_string(),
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
            let root_path = req.root_partition.as_deref().unwrap();
            let root_p = ins.partitions.iter().find(|p| p.path == root_path).unwrap();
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
                    gpt_type: root_p.part_type.clone(),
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
         /dev/dm-0 / btrfs subvol=@,compress=zstd:1,noatime 0 0\n\
         /dev/dm-0 /home btrfs subvol=@home,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         /dev/dm-0 /var/log btrfs subvol=@var-log,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         /dev/dm-0 /.snapshots btrfs subvol=@snapshots,compress=zstd:1,noatime,x-systemd.device-timeout=5s,nofail 0 0\n\
         {boot_line}UUID={esp_uuid} /boot/efi vfat umask=0077,shortname=winnt,x-systemd.device-timeout=5s,nofail 0 2\n"
    )
}

pub fn render_crypttab(luks_uuid: &str) -> String {
    format!("# /etc/crypttab generated by furrbyte-installer\nfurrbyte_root UUID={luks_uuid} none luks,discard\n")
}

pub fn render_grub_cfg(luks_uuid: &str, kernel_rel: &str, has_initramfs: bool) -> String {
    render_grub_cfg_for_mode(luks_uuid, kernel_rel, has_initramfs, None, "/boot", None)
}

pub fn render_grub_cfg_for_mode(
    luks_uuid: &str,
    kernel_rel: &str,
    has_initramfs: bool,
    boot_search_uuid: Option<&str>,
    boot_prefix: &str,
    esp_windows_uuid: Option<&str>,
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
         serial --unit=0 --speed=115200\n\
         terminal_input serial console\n\
         terminal_output serial console\n\n\
         menuentry \"Furrbyte Linux ({kernel_rel})\" {{\n\
         {search_line}\
         \x20   linux {kpath} rd.luks.uuid={luks_uuid} root=/dev/mapper/furrbyte_root rootfstype=btrfs rootflags=subvol=@ rw rootwait console=ttyS0,115200n8 console=tty0 lsm=landlock,lockdown,yama,integrity,apparmor apparmor=1\n\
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
    let chk = Path::new("/mnt/furrbyte-esp-check");
    fs::create_dir_all(chk)?;
    run_cmd("mount", &["-o", "ro", esp_part, chk.to_str().unwrap()], None)?;
    let res = (|| -> Result<()> {
        let out = run_cmd("df", &["-B1", "--output=avail", chk.to_str().unwrap()], None)?;
        let avail: u64 = out
            .lines()
            .last()
            .and_then(|l| l.trim().parse().ok())
            .ok_or_else(|| InstallerError::Validation(format!("cannot determine free bytes on {esp_part}: {out}")))?;
        if avail < min_free_bytes {
            return Err(InstallerError::SafetyViolation(format!(
                "existing ESP {esp_part} has only {} MiB free (< {} MiB required for use-partition mode); use alongside free-space mode instead",
                avail / (1024 * 1024),
                min_free_bytes / (1024 * 1024)
            )));
        }
        Ok(())
    })();
    let _ = run_cmd("umount", &[chk.to_str().unwrap()], None);
    let _ = fs::remove_dir(chk);
    res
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

    let mut steps = Vec::new();
    let dev = &plan.target_device;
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
                 type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name=\"Furrbyte LUKS2\"\n",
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
            let sector_sz = ins.sector_size.max(512);
            let align = ((1024 * 1024) / sector_sz).max(1);
            let boot_start = ins.largest_free_start_sector;
            let boot_sectors = (((req.boot_mib * 1024 * 1024) / sector_sz) / align) * align;
            let luks_start = boot_start + boot_sectors;
            let luks_sectors = ((ins.largest_free_end_sector + 1 - luks_start) / align) * align;

            emit_progress(5, "Adding Furrbyte Boot + LUKS2 partitions in unallocated space...");
            let append_script = format!(
                "start={boot_start}, size={boot_sectors}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name=\"Furrbyte Boot\"\n\
                 start={luks_start}, size={luks_sectors}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name=\"Furrbyte LUKS2\"\n"
            );
            run_cmd("sfdisk", &["--append", "--no-reread", dev], Some(append_script.as_bytes()))?;
            let _ = run_cmd("partx", &["-u", dev], None);
            let _ = run_cmd("udevadm", &["settle"], None);

            let ins_after = inspect_disk(dev, sys_block_root, proc_mounts_path)?;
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
            let root_path = req.root_partition.clone().unwrap();
            emit_progress(5, "Validating existing ESP free space before formatting partition...");
            check_esp_free_bytes(&esp_info.path, USE_PART_MIN_ESP_FREE_BYTES)?;
            esp_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", &esp_info.path], None)?;
            steps.push(format!("validated_existing_esp:{esp_uuid};target_part:{root_path}"));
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
    steps.push(format!("formatted_and_opened_luks2:{luks_uuid}"));

    let mapper_dev = "/dev/mapper/furrbyte_root";
    let target_mnt = Path::new("/mnt/furrbyte-install-target");
    fs::create_dir_all(target_mnt)?;

    let install_res = (|| -> Result<(String, usize)> {
        // 4. Format Btrfs & create subvolumes
        emit_progress(35, "Formatting encrypted volume (Btrfs + subvolumes)...");
        run_cmd("mkfs.btrfs", &["-f", "-L", "FURRBYTE_BTRFS", mapper_dev], None)?;
        let btrfs_uuid = run_cmd("blkid", &["-s", "UUID", "-o", "value", mapper_dev], None)?;
        run_cmd("mount", &[mapper_dev, target_mnt.to_str().unwrap()], None)?;
        for (subvol, _) in default_btrfs_subvolumes() {
            let sv_path = target_mnt.join(&subvol);
            run_cmd("btrfs", &["subvolume", "create", sv_path.to_str().unwrap()], None)?;
        }
        run_cmd("umount", &[target_mnt.to_str().unwrap()], None)?;
        steps.push(format!("created_btrfs_subvolumes:{btrfs_uuid}"));

        // 5. Mount @, optional /boot ext4, @home, @var-log, @snapshots, and ESP
        run_cmd("mount", &["-o", "subvol=@,compress=zstd:1,noatime", mapper_dev, target_mnt.to_str().unwrap()], None)?;
        for dir in ["home", "var/log", ".snapshots", "boot"] {
            fs::create_dir_all(target_mnt.join(dir))?;
        }
        if let Some(ref bpart) = boot_part {
            run_cmd("mount", &[bpart.as_str(), target_mnt.join("boot").to_str().unwrap()], None)?;
        }
        fs::create_dir_all(target_mnt.join("boot/efi"))?;
        run_cmd("mount", &["-o", "subvol=@home,compress=zstd:1,noatime", mapper_dev, target_mnt.join("home").to_str().unwrap()], None)?;
        run_cmd("mount", &["-o", "subvol=@var-log,compress=zstd:1,noatime", mapper_dev, target_mnt.join("var/log").to_str().unwrap()], None)?;
        run_cmd("mount", &["-o", "subvol=@snapshots,compress=zstd:1,noatime", mapper_dev, target_mnt.join(".snapshots").to_str().unwrap()], None)?;
        run_cmd("mount", &[&esp_part, target_mnt.join("boot/efi").to_str().unwrap()], None)?;
        steps.push("mounted_target_subvolumes_and_esp".to_string());

        // 6. Install all verified .fur packages via furpkg
        // Keep privileged setuid/setgid packages strictly isolated to the audited allowlist.
        let pkgs = discover_fur_packages(&req.packages_dir)?;
        emit_progress(45, &format!("Installing {} signed .fur packages...", pkgs.len()));
        run_cmd("furpkg", &["init", "--root", target_mnt.to_str().unwrap()], None)?;
        let priv_prefixes = ["dbus-", "shadow-", "util-linux-", "polkit-", "linux-pam-", "sudo-", "fuse3-"];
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
        // Install allowlisted privileged base packages first so normal packages depending on them
        // (e.g. ostree/flatpak -> fuse3, installer/pkg-gui -> polkit) satisfy all dependencies cleanly.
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
        fs::write(target_mnt.join("etc/locale.conf"), format!("LANG={}\n", req.locale))?;
        let zone_src = target_mnt.join("usr/share/zoneinfo").join(&req.timezone);
        if zone_src.is_file() {
            let localtime = target_mnt.join("etc/localtime");
            let _ = fs::remove_file(&localtime);
            let _ = run_cmd(
                "ln",
                &["-sfn", &format!("../usr/share/zoneinfo/{}", req.timezone), localtime.to_str().unwrap()],
                None,
            );
        }
        if target_mnt.join("usr/lib/os-release").is_file() {
            let os_release = target_mnt.join("etc/os-release");
            run_cmd("ln", &["-sfn", "../usr/lib/os-release", os_release.to_str().unwrap()], None)?;
        }
        // Empty machine-id so installed OS generates unique identity on first boot
        fs::write(target_mnt.join("etc/machine-id"), "")?;
        // Apply requested primary user (add to desktop/hardware groups) and passwords.
        // Remove the pre-baked Live demo account `furuser` whenever the user chooses a custom username
        // so the installed system contains only their account (assigned UID 1000 cleanly).
        let root_str = target_mnt.to_str().unwrap();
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
                        "https://repo.furrbyte.org",
                        "--trusted-root",
                        target_tuf_root.to_str().unwrap(),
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
                let grub_cfg = render_grub_cfg_for_mode(&luks_uuid, &kernel_rel, true, Some(&esp_uuid), "/boot", win_esp_uuid);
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
                let grub_cfg = render_grub_cfg_for_mode(&luks_uuid, &kernel_rel, true, Some(bu), "", win_esp_uuid);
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
                let grub_cfg = render_grub_cfg_for_mode(&luks_uuid, &kernel_rel, true, Some(&esp_uuid), "/EFI/furrbyte", win_esp_uuid);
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

        if Path::new("/sys/firmware/efi/efivars").is_dir() {
            let (esp_disk, esp_part_num) = split_partition_path(&esp_part)
                .unwrap_or_else(|_| (dev.clone(), 1));
            let esp_part_str = esp_part_num.to_string();
            for ebm in ["/usr/sbin/efibootmgr", "/usr/bin/efibootmgr"] {
                if Path::new(ebm).is_file() {
                    let _ = run_cmd(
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
                    );
                    break;
                }
            }
        }
        let _ = run_cmd("chmod", &["1777", target_mnt.join("tmp").to_str().unwrap(), target_mnt.join("var/tmp").to_str().unwrap()], None);
        let _ = run_cmd("chmod", &["0750", target_mnt.join("root").to_str().unwrap()], None);
        let _ = run_cmd("chmod", &["0600", target_mnt.join("etc/shadow").to_str().unwrap()], None);
        let home_dir = target_mnt.join("home").join(&req.username);
        if home_dir.is_dir() {
            if let (Ok(uid), Ok(gid)) = (
                run_cmd("chroot", &[root_str, "/usr/bin/id", "-u", &req.username], None),
                run_cmd("chroot", &[root_str, "/usr/bin/id", "-g", &req.username], None),
            ) {
                let _ = run_cmd("chown", &["-R", &format!("{uid}:{gid}"), home_dir.to_str().unwrap()], None);
            }
        }
        run_cmd("chroot", &[target_mnt.to_str().unwrap(), "/usr/sbin/ldconfig"], None)?;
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

        Ok((btrfs_uuid, pkgs.len()))
    })();

    // Always clean up mounts and LUKS mapping
    for sub in ["boot/efi", "boot", ".snapshots", "var/log", "home"] {
        let _ = run_cmd("umount", &[target_mnt.join(sub).to_str().unwrap()], None);
    }
    let _ = run_cmd("umount", &[target_mnt.to_str().unwrap()], None);
    let _ = run_cmd("cryptsetup", &["close", "furrbyte_root"], None);

    let (btrfs_uuid, pkg_count) = install_res?;
    steps.push("unmounted_and_closed_luks2_cleanly".to_string());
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
        assert!(fstab.contains("subvol=@,compress=zstd:1"));
        assert!(fstab.contains("subvol=@home"));
        assert!(fstab.contains("/boot/efi"));

        let grub = render_grub_cfg("luks-uuid-1", "6.18.66-furrbyte-alpha", true);
        assert!(grub.contains("rd.luks.uuid=luks-uuid-1"));
        assert!(grub.contains("console=ttyS0,115200n8 console=tty0"));
        assert!(grub.contains("apparmor=1"));
        assert!(grub.contains("initramfs-6.18.66-furrbyte-alpha.img"));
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
        );
        assert!(grub_dual.contains("search --no-floppy --fs-uuid --set=root boot-uuid-1"));
        assert!(grub_dual.contains("linux /vmlinuz-6.18.66-furrbyte-alpha"));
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
}
