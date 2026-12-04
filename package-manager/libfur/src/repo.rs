use crate::archive::{
    sha256_bytes, sha256_file, verify_package, VerifyOptions,
};
use crate::db::{ensure_initialized_root, state_dir, RootLock};
use crate::error::{FurError, FurResult};
use crate::metadata::ArchiveLimits;
use crate::tx::{install_packages, upgrade_packages, PackageOpSummary, TxOptions};
use crate::version::{DependencySpec, FurVersion};
use chrono::{DateTime, Duration, Utc};
use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use rand_core::OsRng;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use crate::progress;
use std::process::{Command, Stdio};
use std::time::Instant;

pub const TUF_SPEC_VERSION: &str = "1.0.31";
pub const PRIVILEGED_PACKAGE_ALLOWLIST: &[&str] = &[
    "dbus",
    "shadow",
    "util-linux",
    "polkit",
    "linux-pam",
    "sudo",
    "fuse3",
];
const MAX_HTTP_DOWNLOAD_BYTES: usize = 1024 * 1024 * 1024;
const MAX_ROOT_ROTATIONS: u64 = 64;

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct TufKeyVal {
    pub public: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct TufKey {
    pub keytype: String,
    pub scheme: String,
    pub keyval: TufKeyVal,
}

impl TufKey {
    pub fn from_ed25519_pub_hex(pub_hex: String) -> Self {
        Self {
            keytype: "ed25519".to_string(),
            scheme: "ed25519".to_string(),
            keyval: TufKeyVal { public: pub_hex },
        }
    }

    /// Standard TUF v1.0.31 key ID = SHA-256(canonical_json(key)).
    pub fn key_id(&self) -> FurResult<String> {
        let bytes = to_canonical_json(self)?;
        Ok(sha256_bytes(&bytes))
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct TufRoleSpec {
    pub keyids: Vec<String>,
    pub threshold: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct TufSignature {
    pub keyid: String,
    pub sig: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct Signed<T> {
    pub signatures: Vec<TufSignature>,
    pub signed: T,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct RootMetadata {
    #[serde(rename = "_type")]
    pub meta_type: String,
    pub spec_version: String,
    pub consistent_snapshot: bool,
    pub version: u64,
    pub expires: String,
    pub keys: BTreeMap<String, TufKey>,
    pub roles: BTreeMap<String, TufRoleSpec>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct MetaFileRef {
    pub version: u64,
    pub length: u64,
    pub hashes: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct TimestampMetadata {
    #[serde(rename = "_type")]
    pub meta_type: String,
    pub spec_version: String,
    pub version: u64,
    pub expires: String,
    pub meta: BTreeMap<String, MetaFileRef>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct SnapshotMetadata {
    #[serde(rename = "_type")]
    pub meta_type: String,
    pub spec_version: String,
    pub version: u64,
    pub expires: String,
    pub meta: BTreeMap<String, MetaFileRef>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct TargetDesc {
    pub length: u64,
    pub hashes: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct TargetsMetadata {
    #[serde(rename = "_type")]
    pub meta_type: String,
    pub spec_version: String,
    pub version: u64,
    pub expires: String,
    pub targets: BTreeMap<String, TargetDesc>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TufPrivateKeyFile {
    pub schema_version: u32,
    pub role: String,
    pub keyid: String,
    pub public_hex: String,
    pub private_hex: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RepoPackageEntry {
    pub name: String,
    pub version: String,
    pub release: u64,
    pub architecture: String,
    pub description: String,
    pub license: String,
    pub filename: String,
    pub sha256: String,
    pub length: u64,
    pub dependencies: Vec<String>,
    pub conflicts: Vec<String>,
    pub provides: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RepoIndex {
    pub schema_version: u32,
    pub generated_at_utc: String,
    pub packages: Vec<RepoPackageEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ClientRepoConfig {
    pub schema_version: u32,
    pub name: String,
    pub url: String,
    pub added_at_utc: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RepoSyncReport {
    pub repo_name: String,
    pub url: String,
    pub root_version: u64,
    pub timestamp_version: u64,
    pub snapshot_version: u64,
    pub targets_version: u64,
    pub package_count: usize,
    pub checked_at_utc: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RepoPublishReport {
    pub repo_dir: String,
    pub root_version: u64,
    pub targets_version: u64,
    pub snapshot_version: u64,
    pub timestamp_version: u64,
    pub package_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpgradablePackage {
    pub name: String,
    pub installed_version: String,
    pub candidate_version: String,
    pub filename: String,
    pub length: u64,
    pub description: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RepoUpdateCheckReport {
    pub sync: RepoSyncReport,
    pub upgradable: Vec<UpgradablePackage>,
    pub new_in_repo: Vec<RepoPackageEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SystemUpgradeReport {
    pub sync: RepoSyncReport,
    pub dry_run: bool,
    pub planned_upgrades: Vec<UpgradablePackage>,
    pub planned_new_installs: Vec<RepoPackageEntry>,
    pub operations: Vec<PackageOpSummary>,
    pub post_upgrade_hooks: Vec<String>,
}

/// Serialize any serde value into OLPC / TUF Canonical JSON bytes.
pub fn to_canonical_json<T: Serialize>(value: &T) -> FurResult<Vec<u8>> {
    let mut buf = Vec::new();
    let mut ser =
        serde_json::Serializer::with_formatter(&mut buf, olpc_cjson::CanonicalFormatter::new());
    value
        .serialize(&mut ser)
        .map_err(|e| FurError::RepoError(format!("canonical JSON serialization failed: {e}")))?;
    Ok(buf)
}

fn generate_role_key(role: &str) -> FurResult<(TufKey, TufPrivateKeyFile)> {
    let mut csprng = OsRng;
    let sk = SigningKey::generate(&mut csprng);
    let pk = sk.verifying_key();
    let pub_hex = hex::encode(pk.to_bytes());
    let tuf_key = TufKey::from_ed25519_pub_hex(pub_hex.clone());
    let keyid = tuf_key.key_id()?;
    let priv_file = TufPrivateKeyFile {
        schema_version: 1,
        role: role.to_string(),
        keyid,
        public_hex: pub_hex,
        private_hex: hex::encode(sk.to_bytes()),
    };
    Ok((tuf_key, priv_file))
}

fn save_private_key(path: &Path, kf: &TufPrivateKeyFile) -> FurResult<()> {
    if let Some(p) = path.parent() {
        fs::create_dir_all(p)?;
    }
    let body = serde_json::to_string_pretty(kf)
        .map_err(|e| FurError::RepoError(e.to_string()))?
        + "\n";
    crate::archive::write_private_key(path, body.as_bytes())
}

fn load_private_key(path: &Path) -> FurResult<TufPrivateKeyFile> {
    let raw = fs::read_to_string(path)?;
    serde_json::from_str(&raw)
        .map_err(|e| FurError::RepoError(format!("invalid TUF private key {}: {e}", path.display())))
}

fn sign_tuf_object<T: Serialize>(signed: T, signers: &[&TufPrivateKeyFile]) -> FurResult<Signed<T>> {
    let canonical = to_canonical_json(&signed)?;
    let mut sigs = Vec::with_capacity(signers.len());
    for kf in signers {
        let sk_bytes = hex::decode(&kf.private_hex)
            .map_err(|e| FurError::RepoError(format!("invalid private key hex: {e}")))?;
        let arr: [u8; 32] = sk_bytes
            .try_into()
            .map_err(|_| FurError::RepoError("Ed25519 private key must be 32 bytes".to_string()))?;
        let sk = SigningKey::from_bytes(&arr);
        let sig = sk.sign(&canonical);
        sigs.push(TufSignature {
            keyid: kf.keyid.clone(),
            sig: hex::encode(sig.to_bytes()),
        });
    }
    Ok(Signed {
        signatures: sigs,
        signed,
    })
}

fn verify_tuf_threshold<T: Serialize>(
    doc: &Signed<T>,
    keys: &BTreeMap<String, TufKey>,
    role: &TufRoleSpec,
    role_name: &str,
) -> FurResult<()> {
    if role.threshold == 0 {
        return Err(FurError::RepoError(format!(
            "invalid threshold 0 for role '{role_name}'"
        )));
    }
    let canonical = to_canonical_json(&doc.signed)?;
    let authorized: BTreeSet<&str> = role.keyids.iter().map(|s| s.as_str()).collect();
    let mut valid_signers = BTreeSet::new();

    for sig in &doc.signatures {
        if !authorized.contains(sig.keyid.as_str()) {
            continue;
        }
        let Some(tkey) = keys.get(&sig.keyid) else {
            continue;
        };
        if tkey.key_id()? != sig.keyid || tkey.keytype != "ed25519" || tkey.scheme != "ed25519" {
            continue;
        }
        let Ok(pk_bytes) = hex::decode(&tkey.keyval.public) else {
            continue;
        };
        let Ok(pk_arr): Result<[u8; 32], _> = pk_bytes.try_into() else {
            continue;
        };
        let Ok(vk) = VerifyingKey::from_bytes(&pk_arr) else {
            continue;
        };
        let Ok(sig_bytes) = hex::decode(&sig.sig) else {
            continue;
        };
        let Ok(sig_arr): Result<[u8; 64], _> = sig_bytes.try_into() else {
            continue;
        };
        let ed_sig = Signature::from_bytes(&sig_arr);
        if vk.verify(&canonical, &ed_sig).is_ok() {
            valid_signers.insert(pk_arr);
        }
    }

    if (valid_signers.len() as u64) < role.threshold {
        return Err(FurError::RepoError(format!(
            "insufficient valid Ed25519 signatures for TUF role '{role_name}': got {}, need {}",
            valid_signers.len(),
            role.threshold
        )));
    }
    Ok(())
}

fn parse_rfc3339(raw: &str, label: &str) -> FurResult<DateTime<Utc>> {
    DateTime::parse_from_rfc3339(raw)
        .map(|dt| dt.with_timezone(&Utc))
        .map_err(|e| FurError::RepoError(format!("invalid timestamp in {label} ('{raw}'): {e}")))
}

fn check_not_expired(expires_str: &str, now: DateTime<Utc>, role_name: &str) -> FurResult<()> {
    let exp = parse_rfc3339(expires_str, role_name)?;
    if exp <= now {
        return Err(FurError::RepoError(format!(
            "TUF role '{role_name}' expired at {expires_str} (now={})",
            now.to_rfc3339()
        )));
    }
    Ok(())
}

fn atomic_write_bytes(path: &Path, bytes: &[u8]) -> FurResult<()> {
    if let Some(p) = path.parent() {
        fs::create_dir_all(p)?;
    }
    let parent = path.parent().unwrap();
    use std::os::unix::fs::PermissionsExt;
    let mut tmp = tempfile::Builder::new().permissions(fs::Permissions::from_mode(0o644)).tempfile_in(parent)?;
    tmp.write_all(bytes)?;
    tmp.as_file().sync_all()?;
    tmp.persist(path).map_err(|e| e.error)?;
    File::open(parent)?.sync_all()?;
    Ok(())
}

/// Initialize a new TUF v1.0.31 development repository and write private keys strictly into `key_dir`.
pub fn repo_init(
    repo_dir: &Path,
    key_dir: &Path,
    now: DateTime<Utc>,
) -> FurResult<RepoPublishReport> {
    let meta_dir = repo_dir.join("metadata");
    let targets_dir = repo_dir.join("targets");
    fs::create_dir_all(&meta_dir)?;
    fs::create_dir_all(&targets_dir)?;
    fs::create_dir_all(key_dir)?;

    let (root_pub, root_priv) = generate_role_key("root")?;
    let (targets_pub, targets_priv) = generate_role_key("targets")?;
    let (snap_pub, snap_priv) = generate_role_key("snapshot")?;
    let (ts_pub, ts_priv) = generate_role_key("timestamp")?;

    save_private_key(&key_dir.join("root.key"), &root_priv)?;
    save_private_key(&key_dir.join("targets.key"), &targets_priv)?;
    save_private_key(&key_dir.join("snapshot.key"), &snap_priv)?;
    save_private_key(&key_dir.join("timestamp.key"), &ts_priv)?;

    let mut keys = BTreeMap::new();
    keys.insert(root_priv.keyid.clone(), root_pub);
    keys.insert(targets_priv.keyid.clone(), targets_pub);
    keys.insert(snap_priv.keyid.clone(), snap_pub);
    keys.insert(ts_priv.keyid.clone(), ts_pub);

    let mut roles = BTreeMap::new();
    roles.insert(
        "root".to_string(),
        TufRoleSpec {
            keyids: vec![root_priv.keyid.clone()],
            threshold: 1,
        },
    );
    roles.insert(
        "targets".to_string(),
        TufRoleSpec {
            keyids: vec![targets_priv.keyid.clone()],
            threshold: 1,
        },
    );
    roles.insert(
        "snapshot".to_string(),
        TufRoleSpec {
            keyids: vec![snap_priv.keyid.clone()],
            threshold: 1,
        },
    );
    roles.insert(
        "timestamp".to_string(),
        TufRoleSpec {
            keyids: vec![ts_priv.keyid.clone()],
            threshold: 1,
        },
    );

    let root_meta = RootMetadata {
        meta_type: "root".to_string(),
        spec_version: TUF_SPEC_VERSION.to_string(),
        consistent_snapshot: false,
        version: 1,
        expires: (now + Duration::days(365)).to_rfc3339(),
        keys,
        roles,
    };
    let signed_root = sign_tuf_object(root_meta, &[&root_priv])?;
    let root_bytes = serde_json::to_vec_pretty(&signed_root)
        .map_err(|e| FurError::RepoError(e.to_string()))?;
    atomic_write_bytes(&meta_dir.join("1.root.json"), &root_bytes)?;
    atomic_write_bytes(&meta_dir.join("root.json"), &root_bytes)?;

    let empty_index = RepoIndex {
        schema_version: 1,
        generated_at_utc: now.to_rfc3339(),
        packages: Vec::new(),
    };
    publish_targets_snapshot_timestamp(repo_dir, key_dir, &empty_index, 1, 1, 1, 1, now)
}

/// Add a verified `.fur` package to the repository and atomically publish updated TUF metadata.
pub fn repo_add_package(
    repo_dir: &Path,
    key_dir: &Path,
    fur_path: &Path,
    verify_opts: &VerifyOptions,
    now: DateTime<Utc>,
) -> FurResult<RepoPublishReport> {
    repo_add_packages(repo_dir, key_dir, &[fur_path.to_path_buf()], verify_opts, now)
}

/// Add a batch of verified `.fur` packages to the repository in one atomic TUF publication.
pub fn repo_add_packages(
    repo_dir: &Path,
    key_dir: &Path,
    fur_paths: &[PathBuf],
    verify_opts: &VerifyOptions,
    now: DateTime<Utc>,
) -> FurResult<RepoPublishReport> {
    if fur_paths.is_empty() {
        return Err(FurError::RepoError("no .fur packages provided to add".to_string()));
    }

    with_publish_lock(repo_dir, |repo| {
        publish_snapshot(repo, |draft| add_to_snapshot(draft, key_dir, fur_paths, verify_opts, now))
    })
}

fn with_publish_lock<T>(repo_dir: &Path, publish: impl FnOnce(&Path) -> FurResult<T>) -> FurResult<T> {
    let repo_dir = fs::canonicalize(repo_dir)?;
    let parent = repo_dir.parent().ok_or_else(|| FurError::RepoError("invalid repository location".into()))?;
    let lock = File::options().create(true).write(true).truncate(false)
        .open(parent.join(format!(".{}.publish.lock", repo_dir.file_name().unwrap().to_string_lossy())))?;
    lock.lock()?;
    publish(&repo_dir)
}

fn publish_snapshot(repo_dir: &Path, update: impl FnOnce(&Path) -> FurResult<RepoPublishReport>) -> FurResult<RepoPublishReport> {
    let parent = repo_dir.parent().ok_or_else(|| FurError::RepoError("invalid repository location".into()))?;
    let snapshot = tempfile::Builder::new().prefix(".furrepo-").tempdir_in(parent)?;
    let candidate = snapshot.path().join("repo");
    fs::create_dir(&candidate)?;
    fs::set_permissions(&candidate, fs::metadata(&repo_dir)?.permissions())?;
    for directory in fs::read_dir(&repo_dir)? {
        let directory = directory?;
        if !directory.file_type()?.is_dir() || !matches!(directory.file_name().to_str(), Some("metadata" | "targets")) {
            return Err(FurError::RepoError("unexpected entry in repository root".into()));
        }
        let out = candidate.join(directory.file_name());
        fs::create_dir(&out)?;
        for entry in fs::read_dir(directory.path())? {
            let entry = entry?;
            if !entry.file_type()?.is_file() { return Err(FurError::RepoError("unexpected repository entry".into())); }
            fs::hard_link(entry.path(), out.join(entry.file_name()))?;
        }
    }
    let mut report = update(&candidate)?;
    for path in [candidate.join("metadata"), candidate.join("targets"), candidate.clone()] { File::open(path)?.sync_all()?; }
    // Both directories live on the same filesystem. Readers see a complete signed generation.
    use std::os::unix::ffi::OsStrExt;
    let a = std::ffi::CString::new(candidate.as_os_str().as_bytes()).unwrap();
    let b = std::ffi::CString::new(repo_dir.as_os_str().as_bytes()).unwrap();
    if unsafe { libc::renameat2(libc::AT_FDCWD, a.as_ptr(), libc::AT_FDCWD, b.as_ptr(), libc::RENAME_EXCHANGE) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    File::open(parent)?.sync_all()?;
    report.repo_dir = repo_dir.display().to_string();
    Ok(report)
}

fn add_to_snapshot(repo_dir: &Path, key_dir: &Path, fur_paths: &[PathBuf], verify_opts: &VerifyOptions, now: DateTime<Utc>) -> FurResult<RepoPublishReport> {
    let limits = ArchiveLimits {
        allow_privileged_bits: verify_opts.allow_privileged_bits,
        ..Default::default()
    };
    let meta_dir = repo_dir.join("metadata");
    let targets_dir = repo_dir.join("targets");

    let cur_root: Signed<RootMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("root.json"))?)
            .map_err(|e| FurError::RepoError(format!("failed reading root.json: {e}")))?;
    let cur_targets: Signed<TargetsMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("targets.json"))?)
            .map_err(|e| FurError::RepoError(format!("failed reading targets.json: {e}")))?;
    let cur_snap: Signed<SnapshotMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("snapshot.json"))?)
            .map_err(|e| FurError::RepoError(format!("failed reading snapshot.json: {e}")))?;
    let cur_ts: Signed<TimestampMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("timestamp.json"))?)
            .map_err(|e| FurError::RepoError(format!("failed reading timestamp.json: {e}")))?;

    let mut index: RepoIndex = serde_json::from_slice(&fs::read(targets_dir.join("index.json"))?)
        .map_err(|e| FurError::RepoError(format!("failed reading targets/index.json: {e}")))?;

    for fur_path in fur_paths {
        let verified = verify_package(fur_path, verify_opts, limits.clone())?;
        let filename = format!("{}.fur", verified.info.package_id());
        let dest_fur = targets_dir.join(&filename);
        let fur_bytes = fs::read(fur_path)?;
        let hash = sha256_bytes(&fur_bytes);
        if hash != verified.archive_sha256 || (dest_fur.is_file() && sha256_file(&dest_fur)?.0 != hash) {
            return Err(FurError::RepoError(format!("immutable package content differs for {filename}; increment the release")));
        }
        atomic_write_bytes(&dest_fur, &fur_bytes)?;
        let (sha, len) = sha256_file(&dest_fur)?;

        let entry = RepoPackageEntry {
            name: verified.info.name.clone(),
            version: verified.info.version.clone(),
            release: verified.info.release,
            architecture: verified.info.architecture.clone(),
            description: verified.info.description.clone(),
            license: verified.info.license.clone(),
            filename,
            sha256: sha,
            length: len,
            dependencies: verified.info.dependencies.clone(),
            conflicts: verified.info.conflicts.clone(),
            provides: verified.info.provides.clone(),
        };

        index.packages.retain(|p| {
            !(p.name == entry.name
                && p.version == entry.version
                && p.release == entry.release
                && p.architecture == entry.architecture)
        });
        index.packages.push(entry);
    }

    index.packages.sort_by(|a, b| {
        a.name
            .cmp(&b.name)
            .then_with(|| a.version.cmp(&b.version))
            .then_with(|| a.release.cmp(&b.release))
    });
    index.generated_at_utc = now.to_rfc3339();

    publish_targets_snapshot_timestamp(
        repo_dir,
        key_dir,
        &index,
        cur_root.signed.version,
        cur_targets.signed.version + 1,
        cur_snap.signed.version + 1,
        cur_ts.signed.version + 1,
        now,
    )
}

/// Rotate the repository `root` key, producing `<N+1>.root.json` signed by BOTH old & new root keys.
pub fn repo_rotate_root(
    repo_dir: &Path,
    key_dir: &Path,
    now: DateTime<Utc>,
) -> FurResult<RepoPublishReport> {
    with_publish_lock(repo_dir, |repo| {
        let report = publish_snapshot(repo, |draft| rotate_snapshot_root(draft, key_dir, now))?;
        let key = fs::read(key_dir.join(format!("root.v{}.key", report.root_version)))?;
        let mut current = tempfile::NamedTempFile::new_in(key_dir)?;
        current.write_all(&key)?;
        current.as_file().sync_all()?;
        current.persist(key_dir.join("root.key")).map_err(|e| e.error)?;
        File::open(key_dir)?.sync_all()?;
        Ok(report)
    })
}

fn rotate_snapshot_root(repo_dir: &Path, key_dir: &Path, now: DateTime<Utc>) -> FurResult<RepoPublishReport> {
    let meta_dir = repo_dir.join("metadata");
    let cur_root: Signed<RootMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("root.json"))?)
            .map_err(|e| FurError::RepoError(format!("failed reading root.json: {e}")))?;

    let archive = key_dir.join(format!("root.v{}.key", cur_root.signed.version));
    let old_root_key = if archive.try_exists()? {
        load_private_key(&archive)?
    } else {
        let key = load_private_key(&key_dir.join("root.key"))?;
        save_private_key(&archive, &key)?;
        key
    };
    let role = cur_root.signed.roles.get("root").ok_or_else(|| FurError::RepoError("missing root role".into()))?;
    if !role.keyids.contains(&old_root_key.keyid) {
        return Err(FurError::RepoError("root signing key does not match the published root".into()));
    }
    let next_ver = cur_root.signed.version + 1;
    let next_key = key_dir.join(format!("root.v{next_ver}.key"));
    let new_root_priv = if next_key.try_exists()? {
        load_private_key(&next_key)?
    } else {
        let (_, key) = generate_role_key("root")?;
        save_private_key(&next_key, &key)?;
        key
    };
    File::open(key_dir)?.sync_all()?;
    let new_root_pub = TufKey::from_ed25519_pub_hex(new_root_priv.public_hex.clone());

    let mut new_keys = cur_root.signed.keys.clone();
    new_keys.remove(&old_root_key.keyid);
    new_keys.insert(new_root_priv.keyid.clone(), new_root_pub);

    let mut new_roles = cur_root.signed.roles.clone();
    new_roles.insert(
        "root".to_string(),
        TufRoleSpec {
            keyids: vec![new_root_priv.keyid.clone()],
            threshold: 1,
        },
    );

    let new_root_meta = RootMetadata {
        meta_type: "root".to_string(),
        spec_version: TUF_SPEC_VERSION.to_string(),
        consistent_snapshot: false,
        version: next_ver,
        expires: (now + Duration::days(365)).to_rfc3339(),
        keys: new_keys,
        roles: new_roles,
    };

    // TUF §5.3.4: sign new root with BOTH old root key and new root key!
    let signed_new_root = sign_tuf_object(new_root_meta, &[&old_root_key, &new_root_priv])?;
    let bytes = serde_json::to_vec_pretty(&signed_new_root)
        .map_err(|e| FurError::RepoError(e.to_string()))?;

    atomic_write_bytes(&meta_dir.join(format!("{next_ver}.root.json")), &bytes)?;
    atomic_write_bytes(&meta_dir.join("root.json"), &bytes)?;

    let cur_targets: Signed<TargetsMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("targets.json"))?)
            .map_err(|e| FurError::RepoError(e.to_string()))?;
    let cur_snap: Signed<SnapshotMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("snapshot.json"))?)
            .map_err(|e| FurError::RepoError(e.to_string()))?;
    let cur_ts: Signed<TimestampMetadata> =
        serde_json::from_slice(&fs::read(meta_dir.join("timestamp.json"))?)
            .map_err(|e| FurError::RepoError(e.to_string()))?;
    let index: RepoIndex =
        serde_json::from_slice(&fs::read(repo_dir.join("targets/index.json"))?)
            .map_err(|e| FurError::RepoError(e.to_string()))?;

    Ok(RepoPublishReport {
        repo_dir: repo_dir.display().to_string(),
        root_version: next_ver,
        targets_version: cur_targets.signed.version,
        snapshot_version: cur_snap.signed.version,
        timestamp_version: cur_ts.signed.version,
        package_count: index.packages.len(),
    })
}

#[allow(clippy::too_many_arguments)]
fn publish_targets_snapshot_timestamp(
    repo_dir: &Path,
    key_dir: &Path,
    index: &RepoIndex,
    root_ver: u64,
    targets_ver: u64,
    snap_ver: u64,
    ts_ver: u64,
    now: DateTime<Utc>,
) -> FurResult<RepoPublishReport> {
    let meta_dir = repo_dir.join("metadata");
    let targets_dir = repo_dir.join("targets");
    let targets_key = load_private_key(&key_dir.join("targets.key"))?;
    let snap_key = load_private_key(&key_dir.join("snapshot.key"))?;
    let ts_key = load_private_key(&key_dir.join("timestamp.key"))?;

    // Write targets/index.json atomically
    let index_bytes = serde_json::to_vec_pretty(index)
        .map_err(|e| FurError::RepoError(e.to_string()))?;
    atomic_write_bytes(&targets_dir.join("index.json"), &index_bytes)?;

    let mut targets_map = BTreeMap::new();
    targets_map.insert(
        "index.json".to_string(),
        TargetDesc {
            length: index_bytes.len() as u64,
            hashes: BTreeMap::from([("sha256".to_string(), sha256_bytes(&index_bytes))]),
        },
    );
    for pkg in &index.packages {
        targets_map.insert(
            pkg.filename.clone(),
            TargetDesc {
                length: pkg.length,
                hashes: BTreeMap::from([("sha256".to_string(), pkg.sha256.clone())]),
            },
        );
    }

    let targets_meta = TargetsMetadata {
        meta_type: "targets".to_string(),
        spec_version: TUF_SPEC_VERSION.to_string(),
        version: targets_ver,
        expires: (now + Duration::days(30)).to_rfc3339(),
        targets: targets_map,
    };
    let signed_targets = sign_tuf_object(targets_meta, &[&targets_key])?;
    let targets_bytes = serde_json::to_vec_pretty(&signed_targets)
        .map_err(|e| FurError::RepoError(e.to_string()))?;

    let mut snap_meta_refs = BTreeMap::new();
    snap_meta_refs.insert(
        "targets.json".to_string(),
        MetaFileRef {
            version: targets_ver,
            length: targets_bytes.len() as u64,
            hashes: BTreeMap::from([("sha256".to_string(), sha256_bytes(&targets_bytes))]),
        },
    );
    let snap_meta = SnapshotMetadata {
        meta_type: "snapshot".to_string(),
        spec_version: TUF_SPEC_VERSION.to_string(),
        version: snap_ver,
        expires: (now + Duration::days(7)).to_rfc3339(),
        meta: snap_meta_refs,
    };
    let signed_snap = sign_tuf_object(snap_meta, &[&snap_key])?;
    let snap_bytes = serde_json::to_vec_pretty(&signed_snap)
        .map_err(|e| FurError::RepoError(e.to_string()))?;

    let mut ts_meta_refs = BTreeMap::new();
    ts_meta_refs.insert(
        "snapshot.json".to_string(),
        MetaFileRef {
            version: snap_ver,
            length: snap_bytes.len() as u64,
            hashes: BTreeMap::from([("sha256".to_string(), sha256_bytes(&snap_bytes))]),
        },
    );
    let ts_meta = TimestampMetadata {
        meta_type: "timestamp".to_string(),
        spec_version: TUF_SPEC_VERSION.to_string(),
        version: ts_ver,
        expires: (now + Duration::hours(24)).to_rfc3339(),
        meta: ts_meta_refs,
    };
    let signed_ts = sign_tuf_object(ts_meta, &[&ts_key])?;
    let ts_bytes = serde_json::to_vec_pretty(&signed_ts)
        .map_err(|e| FurError::RepoError(e.to_string()))?;

    // Atomic TUF publication order: targets -> snapshot -> timestamp LAST!
    atomic_write_bytes(&meta_dir.join("targets.json"), &targets_bytes)?;
    atomic_write_bytes(&meta_dir.join("snapshot.json"), &snap_bytes)?;
    atomic_write_bytes(&meta_dir.join("timestamp.json"), &ts_bytes)?;

    Ok(RepoPublishReport {
        repo_dir: repo_dir.display().to_string(),
        root_version: root_ver,
        targets_version: targets_ver,
        snapshot_version: snap_ver,
        timestamp_version: ts_ver,
        package_count: index.packages.len(),
    })
}

/// Verify an entire TUF repository directory standalone using an initial trusted `root.json`.
pub fn repo_verify_dir(
    repo_dir: &Path,
    trusted_root_path: &Path,
    now: DateTime<Utc>,
) -> FurResult<RepoSyncReport> {
    let url = format!("file://{}", repo_dir.display());
    let trusted_bytes = fs::read(trusted_root_path)?;
    let (root_doc, ts_doc, snap_doc, targets_doc, index_doc, _) =
        verify_tuf_remote(&url, &trusted_bytes, None, None, None, now)?;

    // Also verify every target `.fur` on disk matches `targets.json` length & SHA-256
    for (name, desc) in &targets_doc.signed.targets {
        let p = repo_dir.join("targets").join(name);
        if !p.is_file() {
            return Err(FurError::RepoError(format!(
                "target '{name}' declared in targets.json missing from repo"
            )));
        }
        let (sha, len) = sha256_file(&p)?;
        if len != desc.length || desc.hashes.get("sha256").map(|s| s.as_str()) != Some(sha.as_str()) {
            return Err(FurError::RepoError(format!(
                "target '{name}' digest/length mismatch against targets.json"
            )));
        }
    }

    Ok(RepoSyncReport {
        repo_name: "local-verify".to_string(),
        url,
        root_version: root_doc.signed.version,
        timestamp_version: ts_doc.signed.version,
        snapshot_version: snap_doc.signed.version,
        targets_version: targets_doc.signed.version,
        package_count: index_doc.packages.len(),
        checked_at_utc: now.to_rfc3339(),
    })
}

fn client_repo_dir(root: &Path, repo_name: &str) -> FurResult<PathBuf> {
    if repo_name.is_empty()
        || !repo_name
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
    {
        return Err(FurError::RepoError(format!(
            "invalid repository name '{repo_name}'"
        )));
    }
    Ok(state_dir(root).join("repos").join(repo_name))
}

/// Pin an initial trusted `root.json` and repository URL in `<root>/var/lib/furpkg/repos/<name>/`.
pub fn repo_client_add(
    root: &Path,
    repo_name: &str,
    url: &str,
    trusted_root_path: &Path,
    allow_live_root: bool,
) -> FurResult<ClientRepoConfig> {
    let _sdir = ensure_initialized_root(root, allow_live_root)?;
    let _lock = RootLock::acquire(root, allow_live_root)?;
    let rdir = client_repo_dir(root, repo_name)?;
    fs::create_dir_all(&rdir)?;

    let root_bytes = fs::read(trusted_root_path)?;
    let parsed: Signed<RootMetadata> = serde_json::from_slice(&root_bytes)
        .map_err(|e| FurError::RepoError(format!("invalid trusted root.json: {e}")))?;
    let root_role = parsed
        .signed
        .roles
        .get("root")
        .ok_or_else(|| FurError::RepoError("trusted root.json missing 'root' role".to_string()))?;
    verify_tuf_threshold(&parsed, &parsed.signed.keys, root_role, "root")?;

    let cfg = ClientRepoConfig {
        schema_version: 1,
        name: repo_name.to_string(),
        url: url.trim_end_matches('/').to_string(),
        added_at_utc: Utc::now().to_rfc3339(),
    };
    let cfg_toml =
        toml::to_string_pretty(&cfg).map_err(|e| FurError::RepoError(e.to_string()))?;
    atomic_write_bytes(&rdir.join("repo.toml"), cfg_toml.as_bytes())?;
    atomic_write_bytes(&rdir.join("root.json"), &root_bytes)?;
    Ok(cfg)
}

/// Synchronize client metadata against remote TUF repository with full rollback/expiration/rotation checks.
pub fn repo_client_sync(
    root: &Path,
    repo_name: &str,
    now: DateTime<Utc>,
    allow_live_root: bool,
) -> FurResult<RepoSyncReport> {
    let _sdir = ensure_initialized_root(root, allow_live_root)?;
    let _lock = RootLock::acquire(root, allow_live_root)?;
    let rdir = client_repo_dir(root, repo_name)?;
    let mut cfg: ClientRepoConfig = toml::from_str(&fs::read_to_string(rdir.join("repo.toml"))?)
        .map_err(|e| FurError::RepoError(format!("repository '{repo_name}' not configured: {e}")))?;
    let is_live_slash = fs::canonicalize(root)
        .map(|p| p == Path::new("/"))
        .unwrap_or(false);
    if is_live_slash && repo_name == "dev" && cfg.url == "http://2.27.106.95:8080" {
        if let Ok(raw_toml) = fs::read_to_string(rdir.join("repo.toml")) {
            let migrated = raw_toml.replace("http://2.27.106.95:8080", "https://repo.furrbyte.org");
            if atomic_write_bytes(&rdir.join("repo.toml"), migrated.as_bytes()).is_ok() {
                cfg.url = "https://repo.furrbyte.org".to_string();
            }
        }
    }
    let trusted_root_bytes = fs::read(rdir.join("root.json"))?;

    let prev_ts_ver = read_optional_version::<TimestampMetadata>(&rdir.join("timestamp.json"));
    let prev_snap_ver = read_optional_version::<SnapshotMetadata>(&rdir.join("snapshot.json"));
    let prev_targets_ver = read_optional_version::<TargetsMetadata>(&rdir.join("targets.json"));

    crate::progress::emit_inplace(&format!("Syncing repository '{}' ({})...", cfg.name, cfg.url));
    let (root_doc, ts_doc, snap_doc, targets_doc, index_doc, raw_bundle) = verify_tuf_remote(
        &cfg.url,
        &trusted_root_bytes,
        prev_ts_ver,
        prev_snap_ver,
        prev_targets_ver,
        now,
    )?;

    // Persist verified metadata atomically only after ALL checks pass
    atomic_write_bytes(&rdir.join("timestamp.json"), &raw_bundle.timestamp)?;
    atomic_write_bytes(&rdir.join("snapshot.json"), &raw_bundle.snapshot)?;
    atomic_write_bytes(&rdir.join("targets.json"), &raw_bundle.targets)?;
    atomic_write_bytes(&rdir.join("index.json"), &raw_bundle.index)?;
    atomic_write_bytes(&rdir.join("root.json"), &raw_bundle.root)?;

    crate::progress::finish_line(&format!(
        "Hit: {} (TUF v{}, {} packages)",
        cfg.url,
        targets_doc.signed.version,
        index_doc.packages.len()
    ));

    Ok(RepoSyncReport {
        repo_name: cfg.name,
        url: cfg.url,
        root_version: root_doc.signed.version,
        timestamp_version: ts_doc.signed.version,
        snapshot_version: snap_doc.signed.version,
        targets_version: targets_doc.signed.version,
        package_count: index_doc.packages.len(),
        checked_at_utc: now.to_rfc3339(),
    })
}

pub fn repo_client_list_repos(root: &Path, allow_live_root: bool) -> FurResult<Vec<String>> {
    let sdir = ensure_initialized_root(root, allow_live_root)?;
    let repos_dir = sdir.join("repos");
    if !repos_dir.is_dir() {
        return Ok(Vec::new());
    }
    let mut names = Vec::new();
    for entry in fs::read_dir(&repos_dir)? {
        let p = entry?.path();
        if p.is_dir() && p.join("repo.toml").is_file() {
            if let Some(name) = p.file_name().and_then(|s| s.to_str()) {
                names.push(name.to_string());
            }
        }
    }
    names.sort();
    Ok(names)
}

pub fn repo_client_search(
    root: &Path,
    repo_name: &str,
    query: Option<&str>,
    allow_live_root: bool,
) -> FurResult<Vec<RepoPackageEntry>> {
    let _sdir = ensure_initialized_root(root, allow_live_root)?;
    let rdir = client_repo_dir(root, repo_name)?;
    let index: RepoIndex = serde_json::from_slice(&fs::read(rdir.join("index.json"))?)
        .map_err(|e| FurError::RepoError(format!("repo '{repo_name}' not synced yet: {e}")))?;
    let q = query.map(|s| s.to_lowercase());
    Ok(index
        .packages
        .into_iter()
        .filter(|p| match &q {
            None => true,
            Some(pat) => {
                p.name.to_lowercase().contains(pat) || p.description.to_lowercase().contains(pat)
            }
        })
        .collect())
}

fn build_latest_by_name(index: &RepoIndex) -> FurResult<BTreeMap<String, RepoPackageEntry>> {
    let mut latest_by_name: BTreeMap<String, RepoPackageEntry> = BTreeMap::new();
    for entry in &index.packages {
        let replace = match latest_by_name.get(&entry.name) {
            None => true,
            Some(cur) => {
                let v_new = FurVersion::from_parts(&entry.version, entry.release)?;
                let v_cur = FurVersion::from_parts(&cur.version, cur.release)?;
                v_new > v_cur
            }
        };
        if replace {
            latest_by_name.insert(entry.name.clone(), entry.clone());
        }
    }
    Ok(latest_by_name)
}

fn load_installed_versions(
    root: &Path,
    allow_live_root: bool,
) -> FurResult<(
    BTreeMap<String, FurVersion>,
    BTreeMap<String, Vec<(String, FurVersion)>>,
)> {
    let conn = crate::db::open_db(root, allow_live_root)?;
    let pkgs = crate::db::list_packages(&conn)?;
    let mut installed_map = BTreeMap::new();
    let mut provides_map: BTreeMap<String, Vec<(String, FurVersion)>> = BTreeMap::new();
    for p in pkgs {
        if let Ok(v) = FurVersion::from_parts(&p.version, p.release) {
            for raw_prov in &p.provides {
                if let Ok(spec) = DependencySpec::parse(raw_prov) {
                    let pver = spec
                        .constraint
                        .map(|c| c.version)
                        .unwrap_or_else(|| v.clone());
                    provides_map
                        .entry(spec.name)
                        .or_default()
                        .push((p.name.clone(), pver));
                }
            }
            installed_map.insert(p.name, v);
        }
    }
    Ok((installed_map, provides_map))
}

fn is_installed_dep_satisfied(
    spec: &DependencySpec,
    installed_map: &BTreeMap<String, FurVersion>,
    provides_map: &BTreeMap<String, Vec<(String, FurVersion)>>,
) -> bool {
    if installed_map
        .get(&spec.name)
        .map(|v| spec.is_satisfied_by(&spec.name, v))
        .unwrap_or(false)
    {
        return true;
    }
    provides_map
        .get(&spec.name)
        .map(|owners| {
            owners
                .iter()
                .any(|(_, pver)| spec.is_satisfied_by(&spec.name, pver))
        })
        .unwrap_or(false)
}

fn resolve_repo_closure(
    repo_name: &str,
    requested_names: &[String],
    latest_by_name: &BTreeMap<String, RepoPackageEntry>,
    installed_map: &BTreeMap<String, FurVersion>,
    provides_map: &BTreeMap<String, Vec<(String, FurVersion)>>,
) -> FurResult<BTreeMap<String, RepoPackageEntry>> {
    let mut selected: BTreeMap<String, RepoPackageEntry> = BTreeMap::new();
    let mut queue: Vec<String> = requested_names.to_vec();
    while let Some(pkg_name) = queue.pop() {
        if selected.contains_key(&pkg_name) {
            continue;
        }
        let Some(entry) = latest_by_name.get(&pkg_name) else {
            return Err(FurError::RepoError(format!(
                "package '{pkg_name}' not found in repository '{repo_name}'"
            )));
        };
        selected.insert(pkg_name.clone(), entry.clone());
        for dep_raw in &entry.dependencies {
            let spec = DependencySpec::parse(dep_raw)?;
            if !is_installed_dep_satisfied(&spec, installed_map, provides_map)
                && !selected.contains_key(&spec.name)
            {
                if latest_by_name.get(&spec.name).is_some_and(|p| FurVersion::from_parts(&p.version, p.release)
                    .is_ok_and(|v| spec.is_satisfied_by(&p.name, &v))) {
                    queue.push(spec.name);
                } else {
                    let mut providers = Vec::new();
                    for p in latest_by_name.values() {
                        let version = FurVersion::from_parts(&p.version, p.release)?;
                        for raw in &p.provides {
                            let prov = DependencySpec::parse(raw)?;
                            let v = prov.constraint.map(|c| c.version).unwrap_or_else(|| version.clone());
                            if spec.is_satisfied_by(&prov.name, &v) { providers.push(&p.name); break; }
                        }
                    }
                    let provider = providers.iter().find(|p| selected.contains_key(p.as_str()))
                        .or_else(|| providers.first()).ok_or_else(|| FurError::RepoError(format!("unsatisfied dependency {dep_raw}")))?;
                    queue.push((*provider).clone());
                }
            }
        }
    }
    Ok(selected)
}

fn verify_repo_archive(path: &Path, name: &str, digest: &str, opts: &TxOptions) -> FurResult<()> {
    let allow_bits = opts.allow_privileged_bits || PRIVILEGED_PACKAGE_ALLOWLIST.contains(&name);
    let verify = VerifyOptions {
        allow_unsigned: opts.allow_unsigned,
        verifying_key_hex: opts.verifying_key_hex.clone(),
        allow_privileged_bits: allow_bits,
    };
    let limits = ArchiveLimits { allow_privileged_bits: allow_bits, ..Default::default() };
    let package = verify_package(path, &verify, limits)?;
    if package.archive_sha256 != digest || package.info.name != name { return Err(FurError::RepoError(format!("unexpected archive identity for {name}"))); }
    Ok(())
}

fn download_verified_targets(
    cfg: &ClientRepoConfig,
    targets_doc: &Signed<TargetsMetadata>,
    selected: &BTreeMap<String, RepoPackageEntry>,
    cache_dir: &Path,
    opts: &TxOptions,
) -> FurResult<Vec<(String, PathBuf, String)>> {
    fs::create_dir_all(cache_dir)?;
    let total_pkgs = selected.len();
    let total_bytes: u64 = selected
        .values()
        .filter_map(|e| targets_doc.signed.targets.get(&e.filename))
        .map(|t| t.length)
        .sum();
    if total_pkgs > 0 {
        progress::emit_line(&format!(
            "Fetching {} package(s) ({})...",
            total_pkgs,
            progress::format_bytes(total_bytes)
        ));
    }

    let mut downloaded = Vec::with_capacity(total_pkgs);
    for (idx, entry) in selected.values().enumerate() {
        let num = idx + 1;
        let tdesc = targets_doc.signed.targets.get(&entry.filename).ok_or_else(|| {
            FurError::RepoError(format!(
                "package '{}' missing from verified targets.json",
                entry.filename
            ))
        })?;
        let expected_sha = tdesc.hashes.get("sha256").map(|s| s.as_str()).unwrap_or("");
        let filename = &entry.filename;
        if !filename.ends_with(".fur") || filename.starts_with('.') || !filename.bytes().all(|c|
            c.is_ascii_alphanumeric() || matches!(c, b'+' | b'-' | b'.' | b'_' | b'~' | b':')) {
            return Err(FurError::RepoError("invalid package cache filename".into()));
        }
        let cached = cache_dir.join(filename);
        let size_str = progress::format_bytes(tdesc.length);
        if cached.is_file() {
            if let Ok((sha, len)) = sha256_file(&cached) {
                if len == tdesc.length && sha == expected_sha {
                    progress::emit_line(&format!(
                        "Hit:{num}/{total_pkgs} {} {}-{} [{size_str}, cached]",
                        entry.name, entry.version, entry.release
                    ));
                    downloaded.push((entry.name.clone(), cached, expected_sha.to_owned()));
                    continue;
                }
            }
        }
        let label = format!("Get:{num}/{total_pkgs} {} {}-{}", entry.name, entry.version, entry.release);
        let raw = fetch_remote_required_with_progress(
            &cfg.url,
            &format!("targets/{}", entry.filename),
            Some(tdesc.length),
            Some(&label),
        )?;
        let actual_len = raw.len() as u64;
        let actual_sha = sha256_bytes(&raw);
        if actual_len != tdesc.length || actual_sha != expected_sha {
            return Err(FurError::RepoError(format!(
                "TUF target verification failed for '{}': expected len={} sha256={}, got len={} sha256={}",
                entry.filename, tdesc.length, expected_sha, actual_len, actual_sha
            )));
        }
        let mut staged = tempfile::NamedTempFile::new_in(cache_dir)?;
        staged.write_all(&raw)?;
        staged.as_file().sync_all()?;
        verify_repo_archive(staged.path(), &entry.name, expected_sha, opts)?;
        staged.persist(&cached).map_err(|e| e.error)?;
        File::open(cache_dir)?.sync_all()?;
        progress::finish_line(&format!("{label} [{size_str}] OK"));
        downloaded.push((entry.name.clone(), cached, expected_sha.to_owned()));
    }
    Ok(downloaded)
}

fn apply_repo_transactions(
    root: &Path,
    downloaded: &[(String, PathBuf, String)],
    tx_opts: &TxOptions,
    allow_upgrade: bool,
) -> FurResult<Vec<PackageOpSummary>> {
    if downloaded.is_empty() {
        return Ok(Vec::new());
    }
    // Keep verified cache inodes open until the transaction has finished staging.
    use std::os::fd::AsRawFd;
    let mut files = Vec::with_capacity(downloaded.len());
    let mut archive_paths = Vec::with_capacity(downloaded.len());
    for (name, path, digest) in downloaded {
        let file = File::open(path)?;
        let pinned = PathBuf::from(format!("/proc/self/fd/{}", file.as_raw_fd()));
        verify_repo_archive(&pinned, name, digest, tx_opts)?;
        files.push(file);
        archive_paths.push(pinned);
    }
    let has_allowlisted = downloaded.iter().any(|(name, _, _)| PRIVILEGED_PACKAGE_ALLOWLIST.contains(&name.as_str()));
    let allow_priv = tx_opts.allow_privileged_bits || has_allowlisted;
    let mut effective_opts = tx_opts.clone();
    effective_opts.allow_privileged_bits = allow_priv;
    let limits = ArchiveLimits {
        allow_privileged_bits: allow_priv,
        ..Default::default()
    };
    if allow_upgrade {
        upgrade_packages(root, &archive_paths, &effective_opts, limits)
    } else {
        install_packages(root, &archive_paths, &effective_opts, limits)
    }
}

fn discover_newest_kernel_release(boot_dir: &Path) -> Option<String> {
    let entries = fs::read_dir(boot_dir).ok()?;
    let mut candidates: Vec<(Vec<u64>, String)> = Vec::new();
    for entry in entries.flatten() {
        let path = entry.path();
        if fs::symlink_metadata(&path)
            .map(|m| m.file_type().is_symlink() || !m.is_file())
            .unwrap_or(true)
        {
            continue;
        }
        let Some(fname) = path.file_name().and_then(|s| s.to_str()) else {
            continue;
        };
        if let Some(rel) = fname.strip_prefix("vmlinuz-") {
            if !rel.is_empty() && rel != "furrbyte" {
                let nums = rel
                    .split(['.', '-', '_'])
                    .map_while(|p| p.parse::<u64>().ok())
                    .collect();
                candidates.push((nums, rel.to_string()));
            }
        }
    }
    candidates.sort();
    candidates.pop().map(|(_, rel)| rel)
}

fn copy_file_atomic(src: &Path, dst: &Path) -> io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    let parent = dst.parent().ok_or_else(|| io::Error::other("boot file has no parent"))?;
    let mut temporary = tempfile::Builder::new()
        .permissions(fs::Permissions::from_mode(0o644))
        .tempfile_in(parent)?;
    io::copy(&mut File::open(src)?, &mut temporary)?;
    temporary.as_file().sync_all()?;
    temporary.persist(dst).map_err(|e| e.error)?;
    File::open(parent)?.sync_all()
}

fn sync_esp_kernel_if_present(krel: &str, hooks: &mut Vec<String>) -> FurResult<()> {
    let menu = Path::new("/boot/grub/grub.cfg");
    if !menu.is_file() { return Ok(()); }
    let old_menu = fs::read_to_string(menu)?;
    let Some(kernel_path) = old_menu.lines().map(str::trim).find_map(|line|
        line.strip_prefix("linux ").and_then(|line| line.split_whitespace().next())) else {
        return Err(FurError::RepoError("missing installed Linux boot entry".into()));
    };
    let (prefix, old) = kernel_path.rsplit_once("/vmlinuz-")
        .ok_or_else(|| FurError::RepoError("unrecognized installed kernel path".into()))?;
    let esp = Path::new("/boot/efi");
    let mount = Command::new("findmnt").args(["--noheadings", "--output", "UUID", "--mountpoint", "/boot/efi"]).output()?;
    let uuid = std::str::from_utf8(&mount.stdout).unwrap_or("").trim();
    if !mount.status.success() || uuid.is_empty() || !uuid.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
        return Err(FurError::RepoError("mount the installed EFI System Partition before updating the boot files".into()));
    }
    let kernel = PathBuf::from(format!("/boot/vmlinuz-{krel}"));
    let packaged = PathBuf::from(format!("/usr/lib/furrbyte/initramfs-{krel}.img"));
    let initrd = PathBuf::from(format!("/boot/initramfs-{krel}.img"));
    if packaged.is_file() { copy_file_atomic(&packaged, &initrd)?; }
    match prefix {
        "" => { File::open(&initrd)?; File::open(&kernel)?; }
        "/boot" | "/EFI/furrbyte" => {
            let dir = esp.join(prefix.trim_start_matches('/'));
            copy_file_atomic(&kernel, &dir.join(format!("vmlinuz-{krel}")))?;
            copy_file_atomic(&initrd, &dir.join(format!("initramfs-{krel}.img")))?;
        }
        _ => return Err(FurError::RepoError("unrecognized Furrbyte boot directory".into())),
    }
    let cfg = old_menu.replace(&format!("vmlinuz-{old}"), &format!("vmlinuz-{krel}"))
        .replace(&format!("initramfs-{old}.img"), &format!("initramfs-{krel}.img"))
        .replace(&format!("Furrbyte Linux ({old})"), &format!("Furrbyte Linux ({krel})"))
        .replace("--label FURRBYTEESP", &format!("--fs-uuid {uuid}"));
    let vendor = esp.join("EFI/furrbyte");
    atomic_write_bytes(&vendor.join("grub.cfg"), cfg.as_bytes())?;
    if prefix == "/boot" { atomic_write_bytes(&esp.join("boot/grub/grub.cfg"), cfg.as_bytes())?; }
    atomic_write_bytes(menu, cfg.as_bytes())?;
    let stub = Path::new("/boot/grub/furrbyte-loader.cfg");
    let loader = format!("search --no-floppy --fs-uuid --set=root {uuid}\nconfigfile /EFI/furrbyte/grub.cfg\n");
    if fs::read(stub).ok().as_deref() != Some(loader.as_bytes()) {
        // Migrate the original version-specific standalone loader. Replace the
        // fallback only when its bytes identify it as our own copy.
        let primary = vendor.join("grubx64.efi");
        let fallback = esp.join("EFI/BOOT/BOOTX64.EFI");
        let owns_fallback = fallback.is_file() && sha256_file(&fallback)?.0 == sha256_file(&primary)?.0;
        let temp = tempfile::NamedTempFile::new_in("/boot/grub")?;
        fs::write(temp.path(), &loader)?;
        let image = tempfile::NamedTempFile::new_in("/boot/grub")?;
        let mapping = format!("boot/grub/grub.cfg={}", temp.path().display());
        let status = Command::new("grub-mkstandalone").args(["-O", "x86_64-efi", "-o"])
            .arg(image.path()).arg("--modules=part_gpt ext2 btrfs fat search search_fs_uuid linux normal chain serial terminal terminfo configfile echo all_video efi_gop").arg(mapping).status()?;
        if !status.success() { return Err(FurError::RepoError("failed to migrate EFI loader".into())); }
        if owns_fallback { copy_file_atomic(image.path(), &fallback)?; }
        copy_file_atomic(image.path(), &primary)?;
        atomic_write_bytes(stub, loader.as_bytes())?;
    }
    hooks.push(format!("esp-kernel-sync:{krel}"));
    Ok(())
}

fn run_hook_cmd(label: &str, bin_candidates: &[&str], args: &[&str], hooks: &mut Vec<String>) {
    let Some(bin) = bin_candidates.iter().find(|p| Path::new(p).is_file()) else {
        return;
    };
    match Command::new(bin).args(args).output() {
        Ok(out) if out.status.success() => hooks.push(label.to_string()),
        Ok(out) => {
            let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
            hooks.push(format!("{label}:warn(exit={}, {err})", out.status));
        }
        Err(e) => hooks.push(format!("{label}:warn({e})")),
    }
}

/// Run system finalizers on live root `/` after repo transactions commit.
pub fn run_live_post_upgrade_hooks(root: &Path, ops: &[PackageOpSummary]) -> FurResult<Vec<String>> {
    if ops.is_empty()
        || !fs::canonicalize(root)
            .map(|p| p == Path::new("/"))
            .unwrap_or(false)
    {
        return Ok(Vec::new());
    }
    crate::progress::emit_inplace("Running system triggers (ldconfig, depmod, caches)...");
    let mut hooks = Vec::new();
    run_hook_cmd("ldconfig", &["/usr/sbin/ldconfig", "/sbin/ldconfig"], &[], &mut hooks);

    let touched_kernel_modules = ops.iter().any(|o| {
        matches!(
            o.package_name.as_str(),
            "furrbyte-linux-kernel" | "nvidia-open" | "nvidia"
        )
    });
    if let Some(krel) = discover_newest_kernel_release(Path::new("/boot")) {
        if touched_kernel_modules {
            let label = format!("depmod:{krel}");
            run_hook_cmd(
                &label,
                &["/usr/sbin/depmod", "/usr/bin/depmod", "/sbin/depmod"],
                &["-a", &krel],
                &mut hooks,
            );
        }
        let pkg_initrd = PathBuf::from(format!("/usr/lib/furrbyte/initramfs-{krel}.img"));
        let boot_initrd = PathBuf::from(format!("/boot/initramfs-{krel}.img"));
        let initrd_differs = pkg_initrd.is_file()
            && (!boot_initrd.is_file()
                || sha256_file(&pkg_initrd).ok() != sha256_file(&boot_initrd).ok());
        if ops.iter().any(|o| o.package_name == "furrbyte-linux-kernel") || initrd_differs {
            sync_esp_kernel_if_present(&krel, &mut hooks)?;
        }
    }

    if ops.iter().any(|o| o.package_name == "flatpak")
        && Path::new("/usr/share/furrbyte/flathub.flatpakrepo").is_file()
    {
        run_hook_cmd(
            "flathub-remote-setup",
            &["/usr/bin/flatpak"],
            &[
                "remote-add",
                "--system",
                "--if-not-exists",
                "flathub",
                "/usr/share/furrbyte/flathub.flatpakrepo",
            ],
            &mut hooks,
        );
    }

    run_hook_cmd("systemd-hwdb", &["/usr/bin/systemd-hwdb"], &["update"], &mut hooks);
    if Path::new("/usr/share/glib-2.0/schemas").is_dir() {
        run_hook_cmd(
            "glib-compile-schemas",
            &["/usr/bin/glib-compile-schemas"],
            &["/usr/share/glib-2.0/schemas"],
            &mut hooks,
        );
    }
    if Path::new("/usr/share/icons/hicolor/index.theme").is_file() {
        run_hook_cmd(
            "gtk-update-icon-cache",
            &["/usr/bin/gtk-update-icon-cache"],
            &["-f", "-t", "/usr/share/icons/hicolor"],
            &mut hooks,
        );
    }
    if Path::new("/run/systemd/system").is_dir() {
        run_hook_cmd(
            "systemctl-daemon-reload",
            &["/usr/bin/systemctl", "/bin/systemctl"],
            &["daemon-reload"],
            &mut hooks,
        );
    }
    // Migrate legacy IP mirror URL to official HTTPS domain automatically on live systems
    let dev_repo_toml = Path::new("/var/lib/furpkg/repos/dev/repo.toml");
    if let Ok(content) = fs::read_to_string(dev_repo_toml) {
        if content.contains("http://2.27.106.95:8080") {
            let migrated = content.replace("http://2.27.106.95:8080", "https://repo.furrbyte.org");
            if atomic_write_bytes(dev_repo_toml, migrated.as_bytes()).is_ok() {
                hooks.push("repo-url-migrated:https://repo.furrbyte.org".to_string());
            }
        }
    }

    crate::progress::finish_line(&format!("Triggers complete ({}).", hooks.join(", ")));
    Ok(hooks)
}

/// Check configured repo for available upgrades and uninstalled packages.
pub fn repo_client_check_updates(
    root: &Path,
    repo_name: &str,
    now: DateTime<Utc>,
    allow_live_root: bool,
) -> FurResult<RepoUpdateCheckReport> {
    let sync = repo_client_sync(root, repo_name, now, allow_live_root)?;
    let rdir = client_repo_dir(root, repo_name)?;
    let index: RepoIndex = serde_json::from_slice(&fs::read(rdir.join("index.json"))?)
        .map_err(|e| FurError::RepoError(e.to_string()))?;
    let latest_by_name = build_latest_by_name(&index)?;
    let (installed_map, _) = load_installed_versions(root, allow_live_root)?;

    let mut upgradable = Vec::new();
    let mut new_in_repo = Vec::new();
    for entry in latest_by_name.into_values() {
        let v_repo = FurVersion::from_parts(&entry.version, entry.release)?;
        match installed_map.get(&entry.name) {
            Some(v_inst) if v_repo > *v_inst => {
                upgradable.push(UpgradablePackage {
                    name: entry.name,
                    installed_version: v_inst.to_string(),
                    candidate_version: v_repo.to_string(),
                    filename: entry.filename,
                    length: entry.length,
                    description: entry.description,
                });
            }
            Some(_) => {}
            None => new_in_repo.push(entry),
        }
    }

    Ok(RepoUpdateCheckReport {
        sync,
        upgradable,
        new_in_repo,
    })
}

/// Upgrade all outdated installed packages (and optionally install new repo packages).
pub fn repo_client_system_upgrade(
    root: &Path,
    repo_name: &str,
    tx_opts: &TxOptions,
    now: DateTime<Utc>,
    install_new: bool,
    dry_run: bool,
) -> FurResult<SystemUpgradeReport> {
    let check = repo_client_check_updates(root, repo_name, now, tx_opts.allow_live_root)?;
    let planned_upgrades = check.upgradable;
    let planned_new_installs = if install_new {
        check.new_in_repo
    } else {
        Vec::new()
    };

    let mut targets: Vec<String> = planned_upgrades.iter().map(|u| u.name.clone()).collect();
    for np in &planned_new_installs {
        targets.push(np.name.clone());
    }

    if targets.is_empty() || dry_run {
        return Ok(SystemUpgradeReport {
            sync: check.sync,
            dry_run,
            planned_upgrades,
            planned_new_installs,
            operations: Vec::new(),
            post_upgrade_hooks: Vec::new(),
        });
    }

    let rdir = client_repo_dir(root, repo_name)?;
    let cfg: ClientRepoConfig = toml::from_str(&fs::read_to_string(rdir.join("repo.toml"))?)
        .map_err(|e| FurError::RepoError(e.to_string()))?;
    let targets_doc: Signed<TargetsMetadata> =
        serde_json::from_slice(&fs::read(rdir.join("targets.json"))?)
            .map_err(|e| FurError::RepoError(e.to_string()))?;
    let index: RepoIndex = serde_json::from_slice(&fs::read(rdir.join("index.json"))?)
        .map_err(|e| FurError::RepoError(e.to_string()))?;

    let latest_by_name = build_latest_by_name(&index)?;
    let (installed_map, provides_map) = load_installed_versions(root, tx_opts.allow_live_root)?;
    let selected = resolve_repo_closure(
        repo_name,
        &targets,
        &latest_by_name,
        &installed_map,
        &provides_map,
    )?;

    let cache_dir = state_dir(root).join("cache").join(repo_name);
    let downloaded = download_verified_targets(&cfg, &targets_doc, &selected, &cache_dir, tx_opts)?;
    let operations = apply_repo_transactions(root, &downloaded, tx_opts, true)?;
    let post_upgrade_hooks = run_live_post_upgrade_hooks(root, &operations)?;

    Ok(SystemUpgradeReport {
        sync: check.sync,
        dry_run: false,
        planned_upgrades,
        planned_new_installs,
        operations,
        post_upgrade_hooks,
    })
}

/// Download TUF-verified `.fur` packages (+ transitive dependencies from the repo) and install or upgrade them.
pub fn repo_client_install_or_upgrade(
    root: &Path,
    repo_name: &str,
    requested_names: &[String],
    tx_opts: &TxOptions,
    now: DateTime<Utc>,
    allow_upgrade: bool,
) -> FurResult<Vec<PackageOpSummary>> {
    // 1. Always sync & verify TUF metadata first
    let _sync = repo_client_sync(root, repo_name, now, tx_opts.allow_live_root)?;

    let rdir = client_repo_dir(root, repo_name)?;
    let cfg: ClientRepoConfig = toml::from_str(&fs::read_to_string(rdir.join("repo.toml"))?)
        .map_err(|e| FurError::RepoError(e.to_string()))?;
    let targets_doc: Signed<TargetsMetadata> =
        serde_json::from_slice(&fs::read(rdir.join("targets.json"))?)
            .map_err(|e| FurError::RepoError(e.to_string()))?;
    let index: RepoIndex = serde_json::from_slice(&fs::read(rdir.join("index.json"))?)
        .map_err(|e| FurError::RepoError(e.to_string()))?;

    let latest_by_name = build_latest_by_name(&index)?;
    let (installed_map, provides_map) = load_installed_versions(root, tx_opts.allow_live_root)?;
    let selected = resolve_repo_closure(
        repo_name,
        requested_names,
        &latest_by_name,
        &installed_map,
        &provides_map,
    )?;

    let cache_dir = state_dir(root).join("cache").join(repo_name);
    let downloaded = download_verified_targets(&cfg, &targets_doc, &selected, &cache_dir, tx_opts)?;
    let ops = apply_repo_transactions(root, &downloaded, tx_opts, allow_upgrade)?;
    let _hooks = run_live_post_upgrade_hooks(root, &ops)?;
    Ok(ops)
}

struct RawVerifiedBundle {
    root: Vec<u8>,
    timestamp: Vec<u8>,
    snapshot: Vec<u8>,
    targets: Vec<u8>,
    index: Vec<u8>,
}

fn verify_tuf_remote(
    base_url: &str,
    trusted_root_bytes: &[u8],
    mut prev_ts_ver: Option<u64>,
    mut prev_snap_ver: Option<u64>,
    prev_targets_ver: Option<u64>,
    now: DateTime<Utc>,
) -> FurResult<(
    Signed<RootMetadata>,
    Signed<TimestampMetadata>,
    Signed<SnapshotMetadata>,
    Signed<TargetsMetadata>,
    RepoIndex,
    RawVerifiedBundle,
)> {
    // §5.3: Update root metadata iteratively (N+1.root.json -> N+2.root.json -> ...)
    let mut cur_root_bytes = trusted_root_bytes.to_vec();
    let mut cur_root: Signed<RootMetadata> = serde_json::from_slice(&cur_root_bytes)
        .map_err(|e| FurError::RepoError(format!("invalid local trusted root.json: {e}")))?;
    if cur_root.signed.meta_type != "root" {
        return Err(FurError::RepoError("trusted root _type != 'root'".to_string()));
    }
    let init_root_role = cur_root
        .signed
        .roles
        .get("root")
        .ok_or_else(|| FurError::RepoError("root missing 'root' role".to_string()))?;
    verify_tuf_threshold(&cur_root, &cur_root.signed.keys, init_root_role, "root")?;

    let mut rotations = 0u64;
    loop {
        let next_ver = cur_root.signed.version + 1;
        let next_rel = format!("metadata/{next_ver}.root.json");
        let Some(next_bytes) = fetch_remote_optional(base_url, &next_rel)? else {
            break;
        };
        rotations += 1;
        if rotations > MAX_ROOT_ROTATIONS {
            return Err(FurError::RepoError("exceeded max root rotation chain length".to_string()));
        }
        let next_root: Signed<RootMetadata> = serde_json::from_slice(&next_bytes)
            .map_err(|e| FurError::RepoError(format!("invalid {next_rel}: {e}")))?;
        if next_root.signed.meta_type != "root" || next_root.signed.version != next_ver {
            return Err(FurError::RepoError(format!(
                "root rotation version mismatch in {next_rel}: expected {next_ver}, got {}",
                next_root.signed.version
            )));
        }
        // Must verify with BOTH old root threshold AND new root threshold!
        let old_role = cur_root
            .signed
            .roles
            .get("root")
            .ok_or_else(|| FurError::RepoError("old root missing 'root' role".to_string()))?;
        verify_tuf_threshold(&next_root, &cur_root.signed.keys, old_role, "root(old)")?;
        let new_role = next_root
            .signed
            .roles
            .get("root")
            .ok_or_else(|| FurError::RepoError("new root missing 'root' role".to_string()))?;
        verify_tuf_threshold(&next_root, &next_root.signed.keys, new_role, "root(new)")?;

        let keys_changed = ["timestamp", "snapshot"].iter().any(|role| {
            let ids = |root: &RootMetadata| root.roles.get(*role)
                .map(|r| r.keyids.iter().cloned().collect::<BTreeSet<_>>());
            ids(&cur_root.signed) != ids(&next_root.signed)
        });
        if keys_changed {
            prev_ts_ver = None;
            prev_snap_ver = None;
        }
        cur_root = next_root;
        cur_root_bytes = next_bytes;
    }

    // §5.3.10: Final root must not be expired
    check_not_expired(&cur_root.signed.expires, now, "root")?;

    // §5.4: Fetch and verify timestamp.json
    let ts_bytes = fetch_remote_required(base_url, "metadata/timestamp.json")?;
    let ts_doc: Signed<TimestampMetadata> = serde_json::from_slice(&ts_bytes)
        .map_err(|e| FurError::RepoError(format!("invalid timestamp.json: {e}")))?;
    if ts_doc.signed.meta_type != "timestamp" {
        return Err(FurError::RepoError("timestamp.json _type != 'timestamp'".to_string()));
    }
    let ts_role = cur_root
        .signed
        .roles
        .get("timestamp")
        .ok_or_else(|| FurError::RepoError("root missing 'timestamp' role".to_string()))?;
    verify_tuf_threshold(&ts_doc, &cur_root.signed.keys, ts_role, "timestamp")?;
    if let Some(prev) = prev_ts_ver {
        if ts_doc.signed.version < prev {
            return Err(FurError::RepoError(format!(
                "timestamp rollback detected: remote version {} < trusted version {prev}",
                ts_doc.signed.version
            )));
        }
    }
    check_not_expired(&ts_doc.signed.expires, now, "timestamp")?;

    // §5.5: Fetch and verify snapshot.json against timestamp.json
    let snap_ref = ts_doc
        .signed
        .meta
        .get("snapshot.json")
        .ok_or_else(|| FurError::RepoError("timestamp.json missing snapshot.json ref".to_string()))?;
    let snap_bytes = fetch_remote_required(base_url, "metadata/snapshot.json")?;
    verify_meta_ref("snapshot.json", &snap_bytes, snap_ref)?;
    let snap_doc: Signed<SnapshotMetadata> = serde_json::from_slice(&snap_bytes)
        .map_err(|e| FurError::RepoError(format!("invalid snapshot.json: {e}")))?;
    if snap_doc.signed.meta_type != "snapshot" {
        return Err(FurError::RepoError("snapshot.json _type != 'snapshot'".to_string()));
    }
    let snap_role = cur_root
        .signed
        .roles
        .get("snapshot")
        .ok_or_else(|| FurError::RepoError("root missing 'snapshot' role".to_string()))?;
    verify_tuf_threshold(&snap_doc, &cur_root.signed.keys, snap_role, "snapshot")?;
    if snap_doc.signed.version != snap_ref.version {
        return Err(FurError::RepoError(format!(
            "snapshot version mismatch: timestamp expects {}, snapshot.json has {}",
            snap_ref.version, snap_doc.signed.version
        )));
    }
    if let Some(prev) = prev_snap_ver {
        if snap_doc.signed.version < prev {
            return Err(FurError::RepoError(format!(
                "snapshot rollback detected: remote version {} < trusted version {prev}",
                snap_doc.signed.version
            )));
        }
    }
    check_not_expired(&snap_doc.signed.expires, now, "snapshot")?;

    // §5.6: Fetch and verify targets.json against snapshot.json
    let targets_ref = snap_doc
        .signed
        .meta
        .get("targets.json")
        .ok_or_else(|| FurError::RepoError("snapshot.json missing targets.json ref".to_string()))?;
    let targets_bytes = fetch_remote_required(base_url, "metadata/targets.json")?;
    verify_meta_ref("targets.json", &targets_bytes, targets_ref)?;
    let targets_doc: Signed<TargetsMetadata> = serde_json::from_slice(&targets_bytes)
        .map_err(|e| FurError::RepoError(format!("invalid targets.json: {e}")))?;
    if targets_doc.signed.meta_type != "targets" {
        return Err(FurError::RepoError("targets.json _type != 'targets'".to_string()));
    }
    let targets_role = cur_root
        .signed
        .roles
        .get("targets")
        .ok_or_else(|| FurError::RepoError("root missing 'targets' role".to_string()))?;
    verify_tuf_threshold(&targets_doc, &cur_root.signed.keys, targets_role, "targets")?;
    if targets_doc.signed.version != targets_ref.version {
        return Err(FurError::RepoError(format!(
            "mixed snapshot/targets detected: snapshot expects targets v{}, got v{}",
            targets_ref.version, targets_doc.signed.version
        )));
    }
    if let Some(prev) = prev_targets_ver {
        if targets_doc.signed.version < prev {
            return Err(FurError::RepoError(format!(
                "targets rollback detected: remote version {} < trusted version {prev}",
                targets_doc.signed.version
            )));
        }
    }
    check_not_expired(&targets_doc.signed.expires, now, "targets")?;

    // §5.7: Fetch and verify targets/index.json against targets.json
    let index_desc = targets_doc
        .signed
        .targets
        .get("index.json")
        .ok_or_else(|| FurError::RepoError("targets.json missing index.json entry".to_string()))?;
    let index_bytes = fetch_remote_required(base_url, "targets/index.json")?;
    let idx_sha = sha256_bytes(&index_bytes);
    let exp_sha = index_desc
        .hashes
        .get("sha256")
        .map(|s| s.as_str())
        .unwrap_or("");
    if (index_bytes.len() as u64) != index_desc.length || idx_sha != exp_sha {
        return Err(FurError::RepoError(format!(
            "targets/index.json mismatch: expected len={} sha256={}, got len={} sha256={}",
            index_desc.length,
            exp_sha,
            index_bytes.len(),
            idx_sha
        )));
    }
    let index_doc: RepoIndex = serde_json::from_slice(&index_bytes)
        .map_err(|e| FurError::RepoError(format!("invalid targets/index.json: {e}")))?;

    Ok((
        cur_root,
        ts_doc,
        snap_doc,
        targets_doc,
        index_doc,
        RawVerifiedBundle {
            root: cur_root_bytes,
            timestamp: ts_bytes,
            snapshot: snap_bytes,
            targets: targets_bytes,
            index: index_bytes,
        },
    ))
}

fn verify_meta_ref(name: &str, bytes: &[u8], mref: &MetaFileRef) -> FurResult<()> {
    if (bytes.len() as u64) != mref.length {
        return Err(FurError::RepoError(format!(
            "{name} length mismatch: expected {}, got {}",
            mref.length,
            bytes.len()
        )));
    }
    if let Some(exp_sha) = mref.hashes.get("sha256") {
        let actual_sha = sha256_bytes(bytes);
        if actual_sha != *exp_sha {
            return Err(FurError::RepoError(format!(
                "{name} SHA-256 mismatch: expected {exp_sha}, got {actual_sha}"
            )));
        }
    }
    Ok(())
}

trait HasVersion {
    fn meta_version(&self) -> u64;
}
impl HasVersion for TimestampMetadata {
    fn meta_version(&self) -> u64 {
        self.version
    }
}
impl HasVersion for SnapshotMetadata {
    fn meta_version(&self) -> u64 {
        self.version
    }
}
impl HasVersion for TargetsMetadata {
    fn meta_version(&self) -> u64 {
        self.version
    }
}

fn read_optional_version<T: for<'de> Deserialize<'de> + HasVersion>(path: &Path) -> Option<u64> {
    let raw = fs::read(path).ok()?;
    let doc: Signed<T> = serde_json::from_slice(&raw).ok()?;
    Some(doc.signed.meta_version())
}

fn fetch_remote_required(base_url: &str, rel_path: &str) -> FurResult<Vec<u8>> {
    fetch_remote_optional_with_progress(base_url, rel_path, None, None)?.ok_or_else(|| {
        FurError::RepoError(format!(
            "required repository file not found: {base_url}/{rel_path}"
        ))
    })
}

fn fetch_remote_required_with_progress(
    base_url: &str,
    rel_path: &str,
    expected_bytes: Option<u64>,
    label: Option<&str>,
) -> FurResult<Vec<u8>> {
    fetch_remote_optional_with_progress(base_url, rel_path, expected_bytes, label)?.ok_or_else(
        || {
            FurError::RepoError(format!(
                "required repository file not found: {base_url}/{rel_path}"
            ))
        },
    )
}

fn fetch_remote_optional(base_url: &str, rel_path: &str) -> FurResult<Option<Vec<u8>>> {
    fetch_remote_optional_with_progress(base_url, rel_path, None, None)
}

fn fetch_remote_optional_with_progress(
    base_url: &str,
    rel_path: &str,
    expected_bytes: Option<u64>,
    label: Option<&str>,
) -> FurResult<Option<Vec<u8>>> {
    if let Some(dir_str) = base_url.strip_prefix("file://") {
        let p = Path::new(dir_str).join(rel_path);
        if !p.exists() {
            return Ok(None);
        }
        return Ok(Some(fs::read(p)?));
    }
    if let Some(rest) = base_url.strip_prefix("http://") {
        return http_get_optional_with_progress(rest, rel_path, expected_bytes, label);
    }
    if base_url.starts_with("https://") {
        return https_get_optional_with_progress(base_url, rel_path, expected_bytes, label);
    }
    Err(FurError::RepoError(format!(
        "unsupported repository URL scheme '{base_url}' (supported: file://, http://, https://)"
    )))
}

fn https_get_optional_with_progress(
    base_url: &str,
    rel_path: &str,
    expected_bytes: Option<u64>,
    label: Option<&str>,
) -> FurResult<Option<Vec<u8>>> {
    let full_url = format!("{}/{}", base_url.trim_end_matches('/'), rel_path.trim_start_matches('/'));
    let curl_bin = ["/usr/bin/curl", "/bin/curl", "curl"]
        .into_iter()
        .find(|p| *p == "curl" || Path::new(p).is_file())
        .unwrap_or("curl");

    let hdr_path = std::env::temp_dir().join(format!(
        "furpkg-curl-hdr-{}-{}.tmp",
        std::process::id(),
        Utc::now().timestamp_nanos_opt().unwrap_or(0)
    ));
    let mut child = Command::new(curl_bin)
        .args([
            "-sS",
            "-L",
            "--proto",
            "=https",
            "--tlsv1.2",
            "--connect-timeout",
            "20",
            "--dump-header",
        ])
        .arg(&hdr_path)
        .arg(&full_url)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| FurError::RepoError(format!("failed to invoke curl for '{full_url}': {e}")))?;

    let mut stdout = child
        .stdout
        .take()
        .ok_or_else(|| FurError::RepoError("failed to capture curl stdout".to_string()))?;
    let mut raw = Vec::new();
    let mut buf = [0u8; 65536];
    let started = Instant::now();
    let mut last_draw = Instant::now();
    let show_bar = label.is_some() && progress::progress_enabled() && progress::is_tty();

    loop {
        let n = stdout.read(&mut buf)?;
        if n == 0 {
            break;
        }
        if raw.len() + n > MAX_HTTP_DOWNLOAD_BYTES {
            let _ = child.kill();
            let _ = child.wait();
            let _ = fs::remove_file(&hdr_path);
            return Err(FurError::RepoError(format!(
                "HTTPS response for '{full_url}' exceeded size limit"
            )));
        }
        raw.extend_from_slice(&buf[..n]);
        if show_bar && last_draw.elapsed().as_millis() >= 75 {
            let got = raw.len() as u64;
            let elapsed = started.elapsed().as_secs_f64().max(0.001);
            let rate = (got as f64 / elapsed) as u64;
            let lbl = label.unwrap_or("");
            if let Some(tot) = expected_bytes.filter(|t| *t > 0) {
                let pct = ((got.saturating_mul(100)) / tot).min(100) as u8;
                let bar = progress::render_bar(pct, 20);
                progress::emit_inplace(&format!(
                    "{lbl} {bar} {pct:>3}%  {}/{}  {}/s",
                    progress::format_bytes(got),
                    progress::format_bytes(tot),
                    progress::format_bytes(rate)
                ));
            } else {
                progress::emit_inplace(&format!(
                    "{lbl} {} ({}/s)",
                    progress::format_bytes(got),
                    progress::format_bytes(rate)
                ));
            }
            last_draw = Instant::now();
        }
    }

    let output = child.wait_with_output()?;
    let hdr_text = fs::read_to_string(&hdr_path).unwrap_or_default();
    let _ = fs::remove_file(&hdr_path);

    let status_code: u16 = hdr_text
        .lines()
        .filter(|l| l.starts_with("HTTP/"))
        .last()
        .and_then(|l| l.split_whitespace().nth(1))
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);

    if status_code == 404 {
        return Ok(None);
    }
    if !output.status.success() || status_code != 200 {
        let stderr_msg = String::from_utf8_lossy(&output.stderr).trim().to_string();
        return Err(FurError::RepoError(format!(
            "HTTPS fetch failed for '{full_url}' (status={status_code}, exit={}, err={stderr_msg})",
            output.status
        )));
    }
    Ok(Some(raw))
}

fn http_get_optional_with_progress(
    host_and_prefix: &str,
    rel_path: &str,
    expected_bytes: Option<u64>,
    label: Option<&str>,
) -> FurResult<Option<Vec<u8>>> {
    let (host_port, base_path) = match host_and_prefix.split_once('/') {
        Some((hp, bp)) => (hp, format!("/{}", bp.trim_matches('/'))),
        None => (host_and_prefix, String::new()),
    };
    let addr = if host_port.contains(':') {
        host_port.to_string()
    } else {
        format!("{host_port}:80")
    };
    let req_path = if base_path.is_empty() || base_path == "/" {
        format!("/{rel_path}")
    } else {
        format!("{base_path}/{rel_path}")
    };

    let mut stream = TcpStream::connect(&addr).map_err(|e| {
        FurError::RepoError(format!("HTTP connect to '{addr}' failed for '{req_path}': {e}"))
    })?;
    let req = format!(
        "GET {req_path} HTTP/1.1\r\nHost: {host_port}\r\nUser-Agent: furpkg/0.1\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(req.as_bytes())?;
    stream.flush()?;

    let mut raw = Vec::new();
    let mut buf = [0u8; 65536];
    let mut hdr_end_opt: Option<usize> = None;
    let mut total_expected = expected_bytes;
    let started = Instant::now();
    let mut last_draw = Instant::now();
    let show_bar = label.is_some() && progress::progress_enabled() && progress::is_tty();

    loop {
        let n = stream.read(&mut buf)?;
        if n == 0 {
            break;
        }
        if raw.len() + n > MAX_HTTP_DOWNLOAD_BYTES {
            return Err(FurError::RepoError(format!(
                "HTTP response for '{req_path}' exceeded size limit"
            )));
        }
        raw.extend_from_slice(&buf[..n]);

        if hdr_end_opt.is_none() {
            if let Some(pos) = raw.windows(4).position(|w| w == b"\r\n\r\n") {
                hdr_end_opt = Some(pos);
                if total_expected.is_none() {
                    let hdr_preview = String::from_utf8_lossy(&raw[..pos]);
                    for line in hdr_preview.lines() {
                        if let Some((k, v)) = line.split_once(':') {
                            if k.trim().eq_ignore_ascii_case("content-length") {
                                if let Ok(cl) = v.trim().parse::<u64>() {
                                    total_expected = Some(cl);
                                }
                            }
                        }
                    }
                }
            }
        }

        if show_bar && last_draw.elapsed().as_millis() >= 75 {
            if let Some(hend) = hdr_end_opt {
                let got = raw.len().saturating_sub(hend + 4) as u64;
                let elapsed = started.elapsed().as_secs_f64().max(0.001);
                let rate = (got as f64 / elapsed) as u64;
                let lbl = label.unwrap_or("");
                if let Some(tot) = total_expected.filter(|t| *t > 0) {
                    let pct = ((got.saturating_mul(100)) / tot).min(100) as u8;
                    let bar = progress::render_bar(pct, 20);
                    progress::emit_inplace(&format!(
                        "{lbl} {bar} {pct:>3}%  {}/{}  {}/s",
                        progress::format_bytes(got),
                        progress::format_bytes(tot),
                        progress::format_bytes(rate)
                    ));
                } else {
                    progress::emit_inplace(&format!(
                        "{lbl} {} ({}/s)",
                        progress::format_bytes(got),
                        progress::format_bytes(rate)
                    ));
                }
                last_draw = Instant::now();
            }
        }
    }

    let Some(hdr_end) = hdr_end_opt.or_else(|| raw.windows(4).position(|w| w == b"\r\n\r\n")) else {
        return Err(FurError::RepoError(format!(
            "malformed HTTP response from {addr} for {req_path}"
        )));
    };
    let hdr_str = String::from_utf8_lossy(&raw[..hdr_end]);
    let body_raw = &raw[hdr_end + 4..];

    let status_line = hdr_str.lines().next().unwrap_or("");
    let status_code: u16 = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    if status_code == 404 {
        return Ok(None);
    }
    if status_code != 200 {
        return Err(FurError::RepoError(format!(
            "HTTP {status_code} fetching http://{host_port}{req_path}"
        )));
    }

    let is_chunked = hdr_str.lines().any(|l| {
        let lower = l.to_lowercase();
        lower.starts_with("transfer-encoding:") && lower.contains("chunked")
    });
    if is_chunked {
        return Ok(Some(decode_chunked(body_raw)?));
    }
    Ok(Some(body_raw.to_vec()))
}

fn decode_chunked(mut data: &[u8]) -> FurResult<Vec<u8>> {
    let mut out = Vec::new();
    loop {
        let Some(pos) = data.windows(2).position(|w| w == b"\r\n") else {
            return Err(FurError::RepoError("malformed chunked HTTP body".to_string()));
        };
        let size_str = std::str::from_utf8(&data[..pos])
            .map_err(|_| FurError::RepoError("non-UTF8 chunk header".to_string()))?
            .split(';')
            .next()
            .unwrap_or("")
            .trim();
        let size = usize::from_str_radix(size_str, 16)
            .map_err(|_| FurError::RepoError(format!("invalid chunk size '{size_str}'")))?;
        data = &data[pos + 2..];
        if size == 0 {
            break;
        }
        if data.get(size..).and_then(|tail| tail.get(..2)) != Some(b"\r\n") {
            return Err(FurError::RepoError("truncated chunked HTTP body".to_string()));
        }
        out.extend_from_slice(&data[..size]);
        data = &data[size + 2..];
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::pack_package;
    use crate::db::{init_root, list_packages, open_db};
    use crate::metadata::{FurInfo, FUR_SCHEMA_VERSION};
    use tempfile::TempDir;

    fn make_pkg(dir: &Path, name: &str, ver: &str, deps: Vec<&str>, content: &[u8]) -> PathBuf {
        let st = dir.join(format!("st-{name}-{ver}"));
        fs::create_dir_all(st.join("usr/bin")).unwrap();
        fs::write(st.join(format!("usr/bin/{name}")), content).unwrap();
        let info = FurInfo {
            schema_version: FUR_SCHEMA_VERSION,
            name: name.to_string(),
            version: ver.to_string(),
            release: 1,
            architecture: "x86_64".to_string(),
            description: format!("Repo test {name}"),
            license: "MIT".to_string(),
            upstream_url: "https://example.org".to_string(),
            build_source_id: name.to_string(),
            build_epoch: 1744156800,
            dependencies: deps.into_iter().map(|s| s.to_string()).collect(),
            conflicts: Vec::new(),
            provides: Vec::new(),
            replaces: Vec::new(),
            config_files: Vec::new(),
            triggers: Vec::new(),
        };
        let out = dir.join(format!("{name}-{ver}-1-x86_64.fur"));
        pack_package(&st, &info, &out, None, ArchiveLimits::default()).unwrap();
        out
    }

    #[test]
    fn tuf_repo_full_lifecycle_attacks_and_root_rotation() {
        let tmp = TempDir::new().unwrap();
        let repo_dir = tmp.path().join("repo");
        let key_dir = tmp.path().join("keys");
        let client_root = tmp.path().join("client-root");
        init_root(&client_root, false).unwrap();

        let t0 = DateTime::parse_from_rfc3339("2026-12-02T10:00:00Z")
            .unwrap()
            .with_timezone(&Utc);
        repo_init(&repo_dir, &key_dir, t0).unwrap();

        let pkg_base = make_pkg(tmp.path(), "rbase", "1.0", vec![], b"BASE_V1");
        let pkg_app1 = make_pkg(tmp.path(), "rapp", "1.0", vec!["rbase >= 1.0"], b"APP_V1");

        let allow_unsigned_pkg = VerifyOptions {
            allow_unsigned: true,
            ..Default::default()
        };
        repo_add_package(&repo_dir, &key_dir, &pkg_base, &allow_unsigned_pkg, t0).unwrap();
        let pub_rep =
            repo_add_package(&repo_dir, &key_dir, &pkg_app1, &allow_unsigned_pkg, t0).unwrap();
        assert_eq!(pub_rep.package_count, 2);

        // Pin initial 1.root.json on client
        let repo_url = format!("file://{}", repo_dir.display());
        repo_client_add(
            &client_root,
            "dev",
            &repo_url,
            &repo_dir.join("metadata/1.root.json"),
            false,
        )
        .unwrap();

        // Install rapp -> automatically pulls rbase + rapp after TUF verification!
        let tx_opts = TxOptions { allow_unsigned: true, ..Default::default() };
        let installed = repo_client_install_or_upgrade(
            &client_root,
            "dev",
            &["rapp".to_string()],
            &tx_opts,
            t0,
            false,
        )
        .unwrap();
        assert_eq!(installed.len(), 2);
        assert_eq!(fs::read(client_root.join("usr/bin/rapp")).unwrap(), b"APP_V1");

        // Save snapshot of v3 timestamp/snapshot for rollback attack later
        let old_ts = fs::read(repo_dir.join("metadata/timestamp.json")).unwrap();
        let old_snap = fs::read(repo_dir.join("metadata/snapshot.json")).unwrap();
        let old_targets = fs::read(repo_dir.join("metadata/targets.json")).unwrap();

        // Publish rapp 2.0 and upgrade cleanly
        let pkg_app2 = make_pkg(tmp.path(), "rapp", "2.0", vec!["rbase >= 1.0"], b"APP_V2");
        repo_add_package(&repo_dir, &key_dir, &pkg_app2, &allow_unsigned_pkg, t0).unwrap();

        let upgraded = repo_client_install_or_upgrade(
            &client_root,
            "dev",
            &["rapp".to_string()],
            &tx_opts,
            t0,
            true,
        )
        .unwrap();
        assert_eq!(upgraded[0].new_version.as_deref(), Some("2.0-1"));
        assert_eq!(fs::read(client_root.join("usr/bin/rapp")).unwrap(), b"APP_V2");

        // ATTACK 1: Expired timestamp via controllable test clock (+2 days > 24h expiry)
        let t_expired = t0 + Duration::hours(48);
        assert!(repo_client_sync(&client_root, "dev", t_expired, false).is_err());

        // ATTACK 2: Rollback attack (serve older timestamp/snapshot/targets)
        let cur_ts = fs::read(repo_dir.join("metadata/timestamp.json")).unwrap();
        let cur_snap = fs::read(repo_dir.join("metadata/snapshot.json")).unwrap();
        let cur_targets = fs::read(repo_dir.join("metadata/targets.json")).unwrap();
        fs::write(repo_dir.join("metadata/timestamp.json"), &old_ts).unwrap();
        fs::write(repo_dir.join("metadata/snapshot.json"), &old_snap).unwrap();
        fs::write(repo_dir.join("metadata/targets.json"), &old_targets).unwrap();
        assert!(repo_client_sync(&client_root, "dev", t0, false).is_err());

        // ATTACK 3: Mixed snapshot/targets (current timestamp+snapshot paired with old targets)
        fs::write(repo_dir.join("metadata/timestamp.json"), &cur_ts).unwrap();
        fs::write(repo_dir.join("metadata/snapshot.json"), &cur_snap).unwrap();
        assert!(repo_client_sync(&client_root, "dev", t0, false).is_err());
        fs::write(repo_dir.join("metadata/targets.json"), &cur_targets).unwrap();

        // ATTACK 4: Tampered signature in timestamp.json
        let mut bad_ts: Signed<TimestampMetadata> = serde_json::from_slice(&cur_ts).unwrap();
        bad_ts.signatures[0].sig = "00".repeat(64);
        fs::write(
            repo_dir.join("metadata/timestamp.json"),
            serde_json::to_vec_pretty(&bad_ts).unwrap(),
        )
        .unwrap();
        assert!(repo_client_sync(&client_root, "dev", t0, false).is_err());
        fs::write(repo_dir.join("metadata/timestamp.json"), &cur_ts).unwrap();

        // ATTACK 5: Incomplete publication (missing snapshot.json)
        fs::remove_file(repo_dir.join("metadata/snapshot.json")).unwrap();
        assert!(repo_client_sync(&client_root, "dev", t0, false).is_err());
        fs::write(repo_dir.join("metadata/snapshot.json"), &cur_snap).unwrap();

        // ATTACK 6: Tampered payload `.fur` on repo server rejected during download
        let pkg_app3 = make_pkg(tmp.path(), "rapp", "3.0", vec!["rbase >= 1.0"], b"APP_V3");
        repo_add_package(&repo_dir, &key_dir, &pkg_app3, &allow_unsigned_pkg, t0).unwrap();
        let target_fur = repo_dir.join("targets/rapp-3.0-1-x86_64.fur");
        let good_bytes = fs::read(&target_fur).unwrap();
        let mut bad_bytes = good_bytes.clone();
        bad_bytes[0] ^= 0xFF;
        fs::write(&target_fur, &bad_bytes).unwrap();
        assert!(repo_client_install_or_upgrade(
            &client_root,
            "dev",
            &["rapp".to_string()],
            &tx_opts,
            t0,
            true,
        )
        .is_err());
        fs::write(&target_fur, &good_bytes).unwrap();

        // ROOT KEY ROTATION: rotate root v1 -> v2, client seamlessly verifies 2.root.json & persists v2
        let rot = repo_rotate_root(&repo_dir, &key_dir, t0).unwrap();
        assert_eq!(rot.root_version, 2);
        let sync2 = repo_client_sync(&client_root, "dev", t0, false).unwrap();
        assert_eq!(sync2.root_version, 2);

        // Clean upgrade to 3.0 succeeds under rotated root v2
        repo_client_install_or_upgrade(
            &client_root,
            "dev",
            &["rapp".to_string()],
            &tx_opts,
            t0,
            true,
        )
        .unwrap();
        assert_eq!(fs::read(client_root.join("usr/bin/rapp")).unwrap(), b"APP_V3");
        let pkgs = list_packages(&open_db(&client_root, false).unwrap()).unwrap();
        assert_eq!(pkgs.len(), 2);
    }

    #[test]
    fn tuf_repo_batch_add_and_privileged_bits_policy() {
        use std::os::unix::fs::PermissionsExt;

        let tmp = TempDir::new().unwrap();
        let repo_dir = tmp.path().join("repo");
        let key_dir = tmp.path().join("keys");
        let t0 = DateTime::parse_from_rfc3339("2026-12-02T10:00:00Z")
            .unwrap()
            .with_timezone(&Utc);
        repo_init(&repo_dir, &key_dir, t0).unwrap();

        let p1 = make_pkg(tmp.path(), "b1", "1.0", vec![], b"B1");
        let p2 = make_pkg(tmp.path(), "b2", "1.0", vec![], b"B2");

        let st_priv = tmp.path().join("st-priv");
        fs::create_dir_all(st_priv.join("usr/bin")).unwrap();
        let bin_priv = st_priv.join("usr/bin/helper");
        fs::write(&bin_priv, b"SUID").unwrap();
        fs::set_permissions(&bin_priv, fs::Permissions::from_mode(0o4755)).unwrap();
        let priv_info = FurInfo {
            schema_version: FUR_SCHEMA_VERSION,
            name: "bpriv".to_string(),
            version: "1.0".to_string(),
            release: 1,
            architecture: "x86_64".to_string(),
            description: "Privileged test helper".to_string(),
            license: "MIT".to_string(),
            upstream_url: "https://example.org".to_string(),
            build_source_id: "bpriv".to_string(),
            build_epoch: 1744156800,
            dependencies: Vec::new(),
            conflicts: Vec::new(),
            provides: Vec::new(),
            replaces: Vec::new(),
            config_files: Vec::new(),
            triggers: Vec::new(),
        };
        let p_priv = tmp.path().join("bpriv-1.0-1-x86_64.fur");
        pack_package(
            &st_priv,
            &priv_info,
            &p_priv,
            None,
            ArchiveLimits {
                allow_privileged_bits: true,
                ..Default::default()
            },
        )
        .unwrap();

        let opts_default = VerifyOptions {
            allow_unsigned: true,
            allow_privileged_bits: false,
            ..Default::default()
        };
        let batch_rep = repo_add_packages(&repo_dir, &key_dir, &[p1, p2], &opts_default, t0).unwrap();
        assert_eq!(batch_rep.package_count, 2);
        assert_eq!(batch_rep.targets_version, 2);

        // Must reject privileged bits unless allow_privileged_bits is set
        assert!(repo_add_packages(&repo_dir, &key_dir, &[p_priv.clone()], &opts_default, t0).is_err());

        let opts_priv = VerifyOptions {
            allow_unsigned: true,
            allow_privileged_bits: true,
            ..Default::default()
        };
        let rep_priv = repo_add_packages(&repo_dir, &key_dir, &[p_priv], &opts_priv, t0).unwrap();
        assert_eq!(rep_priv.package_count, 3);
        let ver = repo_verify_dir(&repo_dir, &repo_dir.join("metadata/1.root.json"), t0).unwrap();
        assert_eq!(ver.package_count, 3);
    }

    fn make_suid_pkg(dir: &Path, name: &str, ver: &str) -> PathBuf {
        use std::os::unix::fs::PermissionsExt;
        let st = dir.join(format!("st-suid-{name}-{ver}"));
        fs::create_dir_all(st.join("usr/bin")).unwrap();
        let bin = st.join(format!("usr/bin/{name}"));
        fs::write(&bin, b"SUID").unwrap();
        fs::set_permissions(&bin, fs::Permissions::from_mode(0o4755)).unwrap();
        let info = FurInfo {
            schema_version: FUR_SCHEMA_VERSION,
            name: name.to_string(),
            version: ver.to_string(),
            release: 1,
            architecture: "x86_64".to_string(),
            description: format!("Suid pkg {name}"),
            license: "MIT".to_string(),
            upstream_url: "https://example.org".to_string(),
            build_source_id: name.to_string(),
            build_epoch: 1744156800,
            dependencies: Vec::new(),
            conflicts: Vec::new(),
            provides: Vec::new(),
            replaces: Vec::new(),
            config_files: Vec::new(),
            triggers: Vec::new(),
        };
        let out = dir.join(format!("{name}-{ver}-1-x86_64.fur"));
        pack_package(
            &st,
            &info,
            &out,
            None,
            ArchiveLimits {
                allow_privileged_bits: true,
                ..Default::default()
            },
        )
        .unwrap();
        out
    }

    #[test]
    fn tuf_repo_check_updates_system_upgrade_and_privileged_allowlist() {
        let tmp = TempDir::new().unwrap();
        let repo_dir = tmp.path().join("repo");
        let key_dir = tmp.path().join("keys");
        let client_root = tmp.path().join("client-root");
        init_root(&client_root, false).unwrap();

        let t0 = DateTime::parse_from_rfc3339("2026-12-02T10:00:00Z")
            .unwrap()
            .with_timezone(&Utc);
        repo_init(&repo_dir, &key_dir, t0).unwrap();

        let branding_v1 = make_pkg(tmp.path(), "furrbyte-branding", "1.0", vec![], b"BRAND_V1");
        let allow_unsigned = VerifyOptions {
            allow_unsigned: true,
            ..Default::default()
        };
        repo_add_packages(&repo_dir, &key_dir, &[branding_v1], &allow_unsigned, t0).unwrap();

        let repo_url = format!("file://{}", repo_dir.display());
        repo_client_add(
            &client_root,
            "dev",
            &repo_url,
            &repo_dir.join("metadata/1.root.json"),
            false,
        )
        .unwrap();
        assert_eq!(
            repo_client_list_repos(&client_root, false).unwrap(),
            vec!["dev".to_string()]
        );

        let tx_opts = TxOptions { allow_unsigned: true, ..Default::default() };
        repo_client_install_or_upgrade(
            &client_root,
            "dev",
            &["furrbyte-branding".to_string()],
            &tx_opts,
            t0,
            false,
        )
        .unwrap();

        // Publish branding v2 depending on new_dep, plus unrelated optional package `htop` and allowlisted `polkit`
        let new_dep = make_pkg(tmp.path(), "upower", "1.0", vec![], b"UPOWER");
        let branding_v2 = make_pkg(
            tmp.path(),
            "furrbyte-branding",
            "2.0",
            vec!["upower >= 1.0"],
            b"BRAND_V2",
        );
        let htop = make_pkg(tmp.path(), "htop", "3.4", vec![], b"HTOP");
        repo_add_packages(
            &repo_dir,
            &key_dir,
            &[new_dep, branding_v2, htop],
            &allow_unsigned,
            t0,
        )
        .unwrap();

        let check = repo_client_check_updates(&client_root, "dev", t0, false).unwrap();
        assert_eq!(check.upgradable.len(), 1);
        assert_eq!(check.upgradable[0].name, "furrbyte-branding");
        assert_eq!(check.new_in_repo.len(), 2);

        // Dry run changes nothing
        let dry = repo_client_system_upgrade(&client_root, "dev", &tx_opts, t0, false, true).unwrap();
        assert!(dry.dry_run);
        assert_eq!(dry.planned_upgrades.len(), 1);
        assert!(dry.operations.is_empty());
        assert_eq!(
            fs::read(client_root.join("usr/bin/furrbyte-branding")).unwrap(),
            b"BRAND_V1"
        );

        // Real system upgrade updates furrbyte-branding & pulls its new dep `upower`, without installing optional `htop`
        let up = repo_client_system_upgrade(&client_root, "dev", &tx_opts, t0, false, false).unwrap();
        assert!(!up.dry_run);
        assert_eq!(up.operations.len(), 2);
        assert_eq!(
            fs::read(client_root.join("usr/bin/furrbyte-branding")).unwrap(),
            b"BRAND_V2"
        );
        assert_eq!(fs::read(client_root.join("usr/bin/upower")).unwrap(), b"UPOWER");
        assert!(!client_root.join("usr/bin/htop").exists());

        // Second check is up to date for installed packages, and cache reuse skips network when identical
        let up2 = repo_client_system_upgrade(&client_root, "dev", &tx_opts, t0, false, false).unwrap();
        assert!(up2.planned_upgrades.is_empty());

        // `full-upgrade` (install_new = true) installs remaining optional packages (`htop`)
        let full = repo_client_system_upgrade(&client_root, "dev", &tx_opts, t0, true, false).unwrap();
        assert_eq!(full.operations.len(), 1);
        assert_eq!(fs::read(client_root.join("usr/bin/htop")).unwrap(), b"HTOP");

        // Privileged bit policy: allowlisted `polkit` installs cleanly; non-allowlisted `evilpriv` fails closed!
        let polkit_pkg = make_suid_pkg(tmp.path(), "polkit", "125");
        let evil_pkg = make_suid_pkg(tmp.path(), "evilpriv", "1.0");
        let add_priv = VerifyOptions {
            allow_unsigned: true,
            allow_privileged_bits: true,
            ..Default::default()
        };
        repo_add_packages(&repo_dir, &key_dir, &[polkit_pkg, evil_pkg], &add_priv, t0).unwrap();

        let polkit_res = repo_client_install_or_upgrade(
            &client_root,
            "dev",
            &["polkit".to_string()],
            &tx_opts,
            t0,
            true,
        )
        .unwrap();
        assert_eq!(polkit_res.len(), 1);
        assert!(client_root.join("usr/bin/polkit").is_file());

        let evil_res = repo_client_install_or_upgrade(
            &client_root,
            "dev",
            &["evilpriv".to_string()],
            &tx_opts,
            t0,
            true,
        );
        assert!(evil_res.is_err());
        assert!(!client_root.join("usr/bin/evilpriv").exists());
    }
}
