use crate::error::{FurError, FurResult};
use crate::metadata::{
    parse_files_manifest, serialize_files_manifest, ArchiveLimits, FileEntry, FileEntryType,
    FurInfo, FurSignature, FUR_SCHEMA_VERSION,
};
use crate::path::{normalize_rel_path, validate_symlink_target};
use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use rand_core::OsRng;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::{self, Read, Seek, Write};
use std::path::Path;

pub const ENTRY_FURINFO: &str = ".FURINFO.toml";
pub const ENTRY_FURFILES: &str = ".FURFILES.sha256";
pub const ENTRY_FURSIGN: &str = ".FURSIGN.ed25519";
pub const DATA_PREFIX: &str = "data/";
const MAX_TAR_EXT_HEADER_BYTES: u64 = 64 * 1024;
const MAX_CONSECUTIVE_EXT_HEADERS: usize = 8;
const MAX_CONSECUTIVE_ZERO_BLOCKS: usize = 1024;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DevKeyFile {
    pub schema_version: u32,
    pub algorithm: String,
    pub key_id: String,
    pub key_hex: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VerifyOptions {
    pub allow_unsigned: bool,
    pub verifying_key_hex: Option<String>,
    pub allow_privileged_bits: bool,
}

impl Default for VerifyOptions {
    fn default() -> Self {
        Self {
            allow_unsigned: false,
            verifying_key_hex: None,
            allow_privileged_bits: false,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VerifiedPackage {
    pub info: FurInfo,
    pub files: Vec<FileEntry>,
    pub signature: Option<FurSignature>,
    pub archive_sha256: String,
    pub info_sha256: String,
    pub files_sha256: String,
    pub total_payload_bytes: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PackReport {
    pub output_path: String,
    pub package_id: String,
    pub archive_sha256: String,
    pub file_count: usize,
    pub total_payload_bytes: u64,
    pub signed: bool,
}

/// Generate a local development Ed25519 keypair outside Git.
pub fn generate_ed25519_keypair(private_out: &Path, public_out: &Path) -> FurResult<String> {
    let mut csprng = OsRng;
    let signing_key = SigningKey::generate(&mut csprng);
    let verifying_key = signing_key.verifying_key();
    let pub_bytes = verifying_key.to_bytes();
    let key_id = hex::encode(&Sha256::digest(pub_bytes)[..8]);

    let priv_doc = DevKeyFile {
        schema_version: 1,
        algorithm: "ed25519".to_string(),
        key_id: key_id.clone(),
        key_hex: hex::encode(signing_key.to_bytes()),
    };
    let pub_doc = DevKeyFile {
        schema_version: 1,
        algorithm: "ed25519".to_string(),
        key_id: key_id.clone(),
        key_hex: hex::encode(pub_bytes),
    };

    if let Some(p) = private_out.parent() {
        fs::create_dir_all(p)?;
    }
    if let Some(p) = public_out.parent() {
        fs::create_dir_all(p)?;
    }

    let priv_json = serde_json::to_string_pretty(&priv_doc)
        .map_err(|e| FurError::InvalidMetadata(e.to_string()))?
        + "\n";
    let pub_json = serde_json::to_string_pretty(&pub_doc)
        .map_err(|e| FurError::InvalidMetadata(e.to_string()))?
        + "\n";

    write_private_key(private_out, priv_json.as_bytes())?;
    fs::write(public_out, pub_json)?;
    Ok(key_id)
}

pub(crate) fn write_private_key(path: &Path, bytes: &[u8]) -> FurResult<()> {
    let mut opts = fs::OpenOptions::new();
    opts.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    let mut key = opts.open(path)?;
    key.write_all(bytes)?;
    key.sync_all()?;
    Ok(())
}

pub(crate) fn write_private_key_atomic_replace(path: &Path, bytes: &[u8]) -> FurResult<()> {
    let parent = path
        .parent()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "key path has no parent"))?;
    fs::create_dir_all(parent)?;
    let mut builder = tempfile::Builder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        builder.permissions(fs::Permissions::from_mode(0o600));
    }
    let mut tmp = builder.tempfile_in(parent)?;
    tmp.write_all(bytes)?;
    tmp.as_file().sync_all()?;
    tmp.persist(path).map_err(|e| e.error)?;
    #[cfg(unix)]
    {
        File::open(parent)?.sync_all()?;
    }
    Ok(())
}

pub fn load_key_file(path: &Path) -> FurResult<DevKeyFile> {
    let raw = fs::read_to_string(path)?;
    let key: DevKeyFile = serde_json::from_str(&raw)
        .map_err(|e| FurError::SignatureInvalid(format!("invalid key file {}: {e}", path.display())))?;
    if key.algorithm != "ed25519" {
        return Err(FurError::SignatureInvalid(format!(
            "unsupported key algorithm '{}'",
            key.algorithm
        )));
    }
    Ok(key)
}

fn canonical_sign_message(info_sha256: &str, files_sha256: &str) -> Vec<u8> {
    format!("fur-v1\ninfo:{info_sha256}\nfiles:{files_sha256}\n").into_bytes()
}

pub fn sign_fur_digests(
    signing_key_hex: &str,
    key_id: &str,
    info_sha256: &str,
    files_sha256: &str,
) -> FurResult<FurSignature> {
    let bytes = hex::decode(signing_key_hex.trim())
        .map_err(|e| FurError::SignatureInvalid(format!("invalid signing key hex: {e}")))?;
    let arr: [u8; 32] = bytes
        .try_into()
        .map_err(|_| FurError::SignatureInvalid("signing key must be 32 bytes".to_string()))?;
    let sk = SigningKey::from_bytes(&arr);
    let msg = canonical_sign_message(info_sha256, files_sha256);
    let sig = sk.sign(&msg);
    Ok(FurSignature {
        schema_version: FUR_SCHEMA_VERSION,
        algorithm: "ed25519".to_string(),
        key_id: key_id.to_string(),
        info_sha256: info_sha256.to_string(),
        files_sha256: files_sha256.to_string(),
        signature_hex: hex::encode(sig.to_bytes()),
    })
}

pub fn verify_fur_signature(
    verifying_key_hex: &str,
    sig_doc: &FurSignature,
    info_sha256: &str,
    files_sha256: &str,
) -> FurResult<()> {
    if sig_doc.algorithm != "ed25519" {
        return Err(FurError::SignatureInvalid(format!(
            "unsupported signature algorithm '{}'",
            sig_doc.algorithm
        )));
    }
    if sig_doc.info_sha256 != info_sha256 || sig_doc.files_sha256 != files_sha256 {
        return Err(FurError::SignatureInvalid(
            "signature envelope digests do not match archive metadata".to_string(),
        ));
    }
    let pk_bytes = hex::decode(verifying_key_hex.trim())
        .map_err(|e| FurError::SignatureInvalid(format!("invalid public key hex: {e}")))?;
    let pk_arr: [u8; 32] = pk_bytes
        .try_into()
        .map_err(|_| FurError::SignatureInvalid("public key must be 32 bytes".to_string()))?;
    let vk = VerifyingKey::from_bytes(&pk_arr)
        .map_err(|e| FurError::SignatureInvalid(format!("invalid Ed25519 public key: {e}")))?;
    let sig_bytes = hex::decode(sig_doc.signature_hex.trim())
        .map_err(|e| FurError::SignatureInvalid(format!("invalid signature hex: {e}")))?;
    let sig_arr: [u8; 64] = sig_bytes
        .try_into()
        .map_err(|_| FurError::SignatureInvalid("Ed25519 signature must be 64 bytes".to_string()))?;
    let sig = Signature::from_bytes(&sig_arr);
    let msg = canonical_sign_message(info_sha256, files_sha256);
    vk.verify(&msg, &sig)
        .map_err(|e| FurError::SignatureInvalid(format!("signature check failed: {e}")))
}

pub fn sha256_file(path: &Path) -> FurResult<(String, u64)> {
    sha256_reader(&mut File::open(path)?)
}

fn sha256_reader(f: &mut File) -> FurResult<(String, u64)> {
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65536];
    let mut total = 0u64;
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
        total += n as u64;
    }
    Ok((hex::encode(hasher.finalize()), total))
}

pub fn sha256_bytes(data: &[u8]) -> String {
    hex::encode(Sha256::digest(data))
}

/// Deterministically pack a staging directory + `FurInfo` into a `.fur` v1 archive.
pub fn pack_package(
    staging_dir: &Path,
    info: &FurInfo,
    output_path: &Path,
    sign_key: Option<&DevKeyFile>,
    limits: ArchiveLimits,
) -> FurResult<PackReport> {
    info.validate()?;
    if !staging_dir.is_dir() {
        return Err(FurError::InvalidPath {
            path: staging_dir.display().to_string(),
            reason: "staging directory does not exist or is not a directory".to_string(),
        });
    }

    let mut collected: Vec<(String, std::path::PathBuf, FileEntry)> = Vec::new();
    let mut total_payload = 0u64;
    collect_staging_entries(
        staging_dir,
        staging_dir,
        limits,
        &mut total_payload,
        &mut collected,
    )?;

    collected.sort_by(|a, b| a.0.cmp(&b.0));

    let manifest_entries: Vec<FileEntry> = collected.iter().map(|(_, _, e)| e.clone()).collect();
    // Ensure every declared config_file actually exists in staging
    let entry_paths: BTreeSet<&str> = manifest_entries.iter().map(|e| e.path.as_str()).collect();
    for cfg in &info.config_files {
        if !entry_paths.contains(cfg.as_str()) {
            return Err(FurError::InvalidMetadata(format!(
                "declared config_file '{cfg}' not found in staging directory"
            )));
        }
    }

    let info_toml = toml::to_string_pretty(info)
        .map_err(|e| FurError::InvalidMetadata(format!("failed serializing .FURINFO.toml: {e}")))?;
    let info_bytes = info_toml.into_bytes();
    let files_str = serialize_files_manifest(&manifest_entries)?;
    let files_bytes = files_str.into_bytes();

    let info_sha = sha256_bytes(&info_bytes);
    let files_sha = sha256_bytes(&files_bytes);

    let sig_bytes: Option<Vec<u8>> = if let Some(sk) = sign_key {
        let sig_doc = sign_fur_digests(&sk.key_hex, &sk.key_id, &info_sha, &files_sha)?;
        let s = serde_json::to_string_pretty(&sig_doc)
            .map_err(|e| FurError::InvalidMetadata(e.to_string()))?
            + "\n";
        Some(s.into_bytes())
    } else {
        None
    };

    if let Some(parent) = output_path.parent() {
        fs::create_dir_all(parent)?;
    }

    // Write atomically via temp file in same directory
    let tmp_path = output_path.with_extension("fur.tmp");
    {
        let out_file = File::create(&tmp_path)?;
        let encoder = zstd::stream::write::Encoder::new(out_file, 3)
            .map_err(|e| FurError::Io(io::Error::new(io::ErrorKind::Other, e)))?;
        let mut tar_builder = tar::Builder::new(encoder);
        tar_builder.follow_symlinks(false);

        let epoch = info.build_epoch.max(0) as u64;

        append_bytes_entry(&mut tar_builder, ENTRY_FURINFO, &info_bytes, 0o644, epoch)?;
        append_bytes_entry(&mut tar_builder, ENTRY_FURFILES, &files_bytes, 0o644, epoch)?;
        if let Some(sb) = &sig_bytes {
            append_bytes_entry(&mut tar_builder, ENTRY_FURSIGN, sb, 0o644, epoch)?;
        }

        for (rel, full_path, entry) in &collected {
            let tar_path = format!("{DATA_PREFIX}{rel}");
            let mode = entry.parsed_mode()?;
            match entry.entry_type {
                FileEntryType::Dir => {
                    let mut hdr = tar::Header::new_gnu();
                    hdr.set_entry_type(tar::EntryType::Directory);
                    hdr.set_size(0);
                    hdr.set_mode(mode);
                    hdr.set_uid(0);
                    hdr.set_gid(0);
                    hdr.set_mtime(epoch);
                    hdr.set_username("root")
                        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
                    hdr.set_groupname("root")
                        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
                    hdr.set_cksum();
                    tar_builder.append_data(&mut hdr, &tar_path, io::empty())?;
                }
                FileEntryType::Symlink => {
                    let target = entry.target.as_deref().unwrap_or("");
                    let mut hdr = tar::Header::new_gnu();
                    hdr.set_entry_type(tar::EntryType::Symlink);
                    hdr.set_size(0);
                    hdr.set_mode(0o777);
                    hdr.set_uid(0);
                    hdr.set_gid(0);
                    hdr.set_mtime(epoch);
                    hdr.set_username("root")
                        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
                    hdr.set_groupname("root")
                        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
                    tar_builder.append_link(&mut hdr, &tar_path, target)?;
                }
                FileEntryType::File => {
                    let mut hdr = tar::Header::new_gnu();
                    hdr.set_entry_type(tar::EntryType::Regular);
                    hdr.set_size(entry.size);
                    hdr.set_mode(mode);
                    hdr.set_uid(0);
                    hdr.set_gid(0);
                    hdr.set_mtime(epoch);
                    hdr.set_username("root")
                        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
                    hdr.set_groupname("root")
                        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
                    hdr.set_cksum();
                    let mut f = File::open(full_path)?;
                    tar_builder.append_data(&mut hdr, &tar_path, &mut f)?;
                }
            }
        }

        let encoder = tar_builder.into_inner()?;
        let mut out_file = encoder
            .finish()
            .map_err(|e| FurError::Io(io::Error::new(io::ErrorKind::Other, e)))?;
        out_file.flush()?;
        out_file.sync_all()?;
    }
    fs::rename(&tmp_path, output_path)?;

    let (archive_sha256, _) = sha256_file(output_path)?;
    Ok(PackReport {
        output_path: output_path.display().to_string(),
        package_id: info.package_id(),
        archive_sha256,
        file_count: manifest_entries.len(),
        total_payload_bytes: total_payload,
        signed: sig_bytes.is_some(),
    })
}

fn append_bytes_entry<W: Write>(
    builder: &mut tar::Builder<W>,
    name: &str,
    data: &[u8],
    mode: u32,
    epoch: u64,
) -> FurResult<()> {
    let mut hdr = tar::Header::new_gnu();
    hdr.set_entry_type(tar::EntryType::Regular);
    hdr.set_size(data.len() as u64);
    hdr.set_mode(mode);
    hdr.set_uid(0);
    hdr.set_gid(0);
    hdr.set_mtime(epoch);
    hdr.set_username("root")
        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
    hdr.set_groupname("root")
        .map_err(|e| FurError::CorruptArchive(e.to_string()))?;
    hdr.set_cksum();
    builder.append_data(&mut hdr, name, data)?;
    Ok(())
}

fn collect_staging_entries(
    base: &Path,
    dir: &Path,
    limits: ArchiveLimits,
    total_payload: &mut u64,
    out: &mut Vec<(String, std::path::PathBuf, FileEntry)>,
) -> FurResult<()> {
    let mut children: Vec<std::path::PathBuf> = Vec::new();
    for entry in fs::read_dir(dir)? {
        children.push(entry?.path());
    }
    children.sort();

    for path in children {
        let rel_os = path.strip_prefix(base).map_err(|e| FurError::InvalidPath {
            path: path.display().to_string(),
            reason: e.to_string(),
        })?;
        let raw_rel = rel_os.to_string_lossy().replace('\\', "/");
        let norm_rel = normalize_rel_path(&raw_rel)?;
        let meta = fs::symlink_metadata(&path)?;
        let ftype = meta.file_type();

        if out.len() >= limits.max_entries {
            return Err(FurError::LimitExceeded(format!(
                "entry count exceeds maximum {}",
                limits.max_entries
            )));
        }

        #[cfg(unix)]
        let mode_bits = {
            use std::os::unix::fs::PermissionsExt;
            meta.permissions().mode() & 0o7777
        };
        #[cfg(not(unix))]
        let mode_bits: u32 = if ftype.is_dir() { 0o755 } else { 0o644 };

        if !limits.allow_privileged_bits && (mode_bits & 0o6000) != 0 {
            return Err(FurError::PrivilegedModeForbidden {
                path: norm_rel,
                mode: format!("{:04o}", mode_bits),
            });
        }

        if ftype.is_dir() {
            let entry = FileEntry {
                path: norm_rel.clone(),
                entry_type: FileEntryType::Dir,
                mode: format!("{:04o}", mode_bits),
                uid: 0,
                gid: 0,
                size: 0,
                sha256: None,
                target: None,
            };
            entry.validate(limits.allow_privileged_bits)?;
            out.push((norm_rel, path.clone(), entry));
            collect_staging_entries(base, &path, limits, total_payload, out)?;
        } else if ftype.is_symlink() {
            let target_os = fs::read_link(&path)?;
            let target_str = target_os.to_string_lossy().to_string();
            validate_symlink_target(&norm_rel, &target_str)?;
            let entry = FileEntry {
                path: norm_rel.clone(),
                entry_type: FileEntryType::Symlink,
                mode: "0777".to_string(),
                uid: 0,
                gid: 0,
                size: 0,
                sha256: None,
                target: Some(target_str),
            };
            entry.validate(limits.allow_privileged_bits)?;
            out.push((norm_rel, path, entry));
        } else if ftype.is_file() {
            let (digest, size) = sha256_file(&path)?;
            if size > limits.max_file_bytes {
                return Err(FurError::LimitExceeded(format!(
                    "file '{}' size {} exceeds limit {}",
                    norm_rel, size, limits.max_file_bytes
                )));
            }
            *total_payload = total_payload
                .checked_add(size)
                .ok_or_else(|| FurError::LimitExceeded("total payload overflow".to_string()))?;
            if *total_payload > limits.max_total_bytes {
                return Err(FurError::LimitExceeded(format!(
                    "total payload {} exceeds limit {}",
                    *total_payload, limits.max_total_bytes
                )));
            }
            let entry = FileEntry {
                path: norm_rel.clone(),
                entry_type: FileEntryType::File,
                mode: format!("{:04o}", mode_bits),
                uid: 0,
                gid: 0,
                size,
                sha256: Some(digest),
                target: None,
            };
            entry.validate(limits.allow_privileged_bits)?;
            out.push((norm_rel, path, entry));
        } else {
            return Err(FurError::UnsupportedFileType {
                path: norm_rel,
                kind: format!("{:?}", ftype),
            });
        }
    }
    Ok(())
}

/// Streaming tar-framing guard that inspects every raw 512-byte tar header BEFORE `tar::Archive`
/// reads or buffers any entry payload (including GNU LongName/LongLink `L`/`K` and PAX `x`/`g`
/// extended headers), preventing OOM / decompression bombs prior to signature verification.
struct GuardedTarReader<R: Read> {
    inner: R,
    header_buf: [u8; 512],
    header_pos: usize,
    header_len: usize,
    remaining_data_bytes: u64,
    total_decompressed: u64,
    max_total_stream_bytes: u64,
    max_file_bytes: u64,
    header_count: usize,
    max_headers: usize,
    consecutive_ext_headers: usize,
    consecutive_zero_blocks: usize,
}

impl<R: Read> GuardedTarReader<R> {
    fn new(inner: R, limits: ArchiveLimits) -> Self {
        let max_file_bytes = limits.max_file_bytes.max(limits.max_metadata_bytes);
        let max_total_stream_bytes = limits
            .max_total_bytes
            .saturating_add(limits.max_metadata_bytes.saturating_mul(2))
            .saturating_add((limits.max_entries as u64).saturating_mul(1024))
            .saturating_add(64 * 1024 * 1024);
        let max_headers = limits.max_entries.saturating_mul(4).saturating_add(64);
        Self {
            inner,
            header_buf: [0u8; 512],
            header_pos: 0,
            header_len: 0,
            remaining_data_bytes: 0,
            total_decompressed: 0,
            max_total_stream_bytes,
            max_file_bytes,
            header_count: 0,
            max_headers,
            consecutive_ext_headers: 0,
            consecutive_zero_blocks: 0,
        }
    }

    fn account_bytes(&mut self, n: u64) -> io::Result<()> {
        self.total_decompressed = self.total_decompressed.saturating_add(n);
        if self.total_decompressed > self.max_total_stream_bytes {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "decompressed tar stream exceeds maximum allowed size",
            ));
        }
        Ok(())
    }

    fn read_next_header_block(&mut self) -> io::Result<usize> {
        let mut filled = 0usize;
        while filled < 512 {
            let n = self.inner.read(&mut self.header_buf[filled..])?;
            if n == 0 {
                if filled == 0 {
                    return Ok(0);
                }
                return Err(io::Error::new(
                    io::ErrorKind::UnexpectedEof,
                    "truncated 512-byte tar header block",
                ));
            }
            filled += n;
        }
        self.account_bytes(512)?;

        if self.header_buf.iter().all(|&b| b == 0) {
            self.consecutive_zero_blocks += 1;
            if self.consecutive_zero_blocks > MAX_CONSECUTIVE_ZERO_BLOCKS {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "excessive trailing zero blocks in tar stream",
                ));
            }
            self.header_pos = 0;
            self.header_len = 512;
            return Ok(512);
        }

        self.consecutive_zero_blocks = 0;
        self.header_count += 1;
        if self.header_count > self.max_headers {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "tar header count exceeds archive entry limit",
            ));
        }

        let mut hdr = tar::Header::new_old();
        hdr.as_mut_bytes().copy_from_slice(&self.header_buf);
        let etype = hdr.entry_type();
        let size = hdr.size().map_err(|e| {
            io::Error::new(
                io::ErrorKind::InvalidData,
                format!("invalid tar header size: {e}"),
            )
        })?;

        let is_ext_header = matches!(
            etype,
            tar::EntryType::GNULongName
                | tar::EntryType::GNULongLink
                | tar::EntryType::XHeader
                | tar::EntryType::XGlobalHeader
        );

        if is_ext_header {
            self.consecutive_ext_headers += 1;
            if self.consecutive_ext_headers > MAX_CONSECUTIVE_EXT_HEADERS {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "too many consecutive tar extended metadata headers",
                ));
            }
            if size > MAX_TAR_EXT_HEADER_BYTES {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    format!(
                        "tar extended metadata header ({etype:?}) size {size} exceeds {MAX_TAR_EXT_HEADER_BYTES} bytes"
                    ),
                ));
            }
        } else {
            self.consecutive_ext_headers = 0;
            if etype.is_file() {
                if size > self.max_file_bytes {
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidData,
                        format!(
                            "tar regular file size {size} exceeds limit {}",
                            self.max_file_bytes
                        ),
                    ));
                }
            } else if size != 0 {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    format!("non-regular tar entry ({etype:?}) declares non-zero size {size}"),
                ));
            }
        }

        let padded = size
            .checked_add(511)
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "tar entry size overflow"))?
            & !511u64;
        self.remaining_data_bytes = padded;
        self.header_pos = 0;
        self.header_len = 512;
        Ok(512)
    }
}

impl<R: Read> Read for GuardedTarReader<R> {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        if out.is_empty() {
            return Ok(0);
        }
        if self.header_pos < self.header_len {
            let avail = self.header_len - self.header_pos;
            let take = avail.min(out.len());
            out[..take].copy_from_slice(&self.header_buf[self.header_pos..self.header_pos + take]);
            self.header_pos += take;
            return Ok(take);
        }
        if self.remaining_data_bytes > 0 {
            let to_read = (out.len() as u64).min(self.remaining_data_bytes) as usize;
            let n = self.inner.read(&mut out[..to_read])?;
            self.remaining_data_bytes -= n as u64;
            self.account_bytes(n as u64)?;
            return Ok(n);
        }
        if self.read_next_header_block()? == 0 {
            return Ok(0);
        }
        let avail = self.header_len - self.header_pos;
        let take = avail.min(out.len());
        out[..take].copy_from_slice(&self.header_buf[self.header_pos..self.header_pos + take]);
        self.header_pos += take;
        Ok(take)
    }
}

/// Inspect and fully verify a `.fur` v1 archive without extracting to any target root.
/// If `stage_dest` is `Some(dir)`, regular files are also written safely into `stage_dest`
/// while streaming and hashing every byte.
pub fn verify_and_optionally_stage(
    archive_path: &Path,
    opts: &VerifyOptions,
    limits: ArchiveLimits,
    stage_dest: Option<&Path>,
) -> FurResult<VerifiedPackage> {
    let mut f = File::open(archive_path)?;
    let (archive_sha256, _) = sha256_reader(&mut f)?;
    f.rewind()?;
    let decoder = zstd::stream::read::Decoder::new(f)
        .map_err(|e| FurError::CorruptArchive(format!("zstd decode init failed: {e}")))?;
    let guarded = GuardedTarReader::new(decoder, limits);
    let mut tar_archive = tar::Archive::new(guarded);

    let mut info_bytes: Option<Vec<u8>> = None;
    let mut files_bytes: Option<Vec<u8>> = None;
    let mut sig_bytes: Option<Vec<u8>> = None;
    let mut info: Option<FurInfo> = None;
    let mut expected_by_path: Option<BTreeMap<String, FileEntry>> = None;
    let mut seen_payload: BTreeSet<String> = BTreeSet::new();
    let mut total_payload = 0u64;
    let mut metadata_finalized = false;
    let mut info_sha = String::new();
    let mut files_sha = String::new();
    let mut parsed_sig: Option<FurSignature> = None;
    let mut entry_count = 0usize;

    let raw_entries = tar_archive
        .entries()
        .map_err(|e| FurError::CorruptArchive(format!("failed reading tar stream: {e}")))?;

    for item in raw_entries {
        let mut entry =
            item.map_err(|e| FurError::CorruptArchive(format!("corrupt tar entry: {e}")))?;
        entry_count += 1;
        if entry_count > limits.max_entries + 8 {
            return Err(FurError::LimitExceeded(format!(
                "archive entry count exceeds maximum {}",
                limits.max_entries
            )));
        }

        let raw_path_bytes = entry.path_bytes();
        let raw_path = String::from_utf8(raw_path_bytes.to_vec())
            .map_err(|_| FurError::CorruptArchive("non-UTF-8 tar entry path".to_string()))?;
        let etype = entry.header().entry_type();
        let entry_size = entry.header().size().map_err(|e| {
            FurError::CorruptArchive(format!("invalid tar size for '{raw_path}': {e}"))
        })?;

        if raw_path == ENTRY_FURINFO {
            if !etype.is_file() {
                return Err(FurError::CorruptArchive(
                    ".FURINFO.toml must be a regular file".to_string(),
                ));
            }
            if metadata_finalized || info_bytes.is_some() {
                return Err(FurError::CorruptArchive(
                    "duplicate or out-of-order .FURINFO.toml".to_string(),
                ));
            }
            if entry_size > limits.max_metadata_bytes {
                return Err(FurError::LimitExceeded(
                    ".FURINFO.toml exceeds max_metadata_bytes".to_string(),
                ));
            }
            let mut buf = Vec::with_capacity(entry_size as usize);
            entry.read_to_end(&mut buf)?;
            info_bytes = Some(buf);
            continue;
        }

        if raw_path == ENTRY_FURFILES {
            if !etype.is_file() {
                return Err(FurError::CorruptArchive(
                    ".FURFILES.sha256 must be a regular file".to_string(),
                ));
            }
            if metadata_finalized || files_bytes.is_some() {
                return Err(FurError::CorruptArchive(
                    "duplicate or out-of-order .FURFILES.sha256".to_string(),
                ));
            }
            if entry_size > limits.max_metadata_bytes {
                return Err(FurError::LimitExceeded(
                    ".FURFILES.sha256 exceeds max_metadata_bytes".to_string(),
                ));
            }
            let mut buf = Vec::with_capacity(entry_size as usize);
            entry.read_to_end(&mut buf)?;
            files_bytes = Some(buf);
            continue;
        }

        if raw_path == ENTRY_FURSIGN {
            if !etype.is_file() {
                return Err(FurError::CorruptArchive(
                    ".FURSIGN.ed25519 must be a regular file".to_string(),
                ));
            }
            if metadata_finalized || sig_bytes.is_some() {
                return Err(FurError::CorruptArchive(
                    "duplicate or out-of-order .FURSIGN.ed25519".to_string(),
                ));
            }
            if entry_size > 65536 {
                return Err(FurError::LimitExceeded(
                    ".FURSIGN.ed25519 exceeds 64 KiB".to_string(),
                ));
            }
            let mut buf = Vec::with_capacity(entry_size as usize);
            entry.read_to_end(&mut buf)?;
            sig_bytes = Some(buf);
            continue;
        }

        // First payload entry encountered: finalize and verify metadata + signature BEFORE touching payload
        if !metadata_finalized {
            finalize_metadata(
                &info_bytes,
                &files_bytes,
                &sig_bytes,
                opts,
                limits,
                &mut info,
                &mut expected_by_path,
                &mut info_sha,
                &mut files_sha,
                &mut parsed_sig,
            )?;
            metadata_finalized = true;
        }

        let Some(rel_raw) = raw_path.strip_prefix(DATA_PREFIX) else {
            return Err(FurError::CorruptArchive(format!(
                "unexpected top-level entry '{raw_path}' outside '{DATA_PREFIX}'"
            )));
        };
        let norm_rel = normalize_rel_path(rel_raw)?;
        if !seen_payload.insert(norm_rel.clone()) {
            return Err(FurError::EntryParityMismatch(format!(
                "duplicate payload entry '{norm_rel}'"
            )));
        }

        let expected = expected_by_path
            .as_ref()
            .and_then(|m| m.get(&norm_rel))
            .ok_or_else(|| {
                FurError::EntryParityMismatch(format!(
                    "payload entry '{norm_rel}' is not declared in .FURFILES.sha256"
                ))
            })?;

        let raw_mode = entry.header().mode().map_err(|e| {
            FurError::CorruptArchive(format!("invalid mode for '{norm_rel}': {e}"))
        })? & 0o7777;
        if !(opts.allow_privileged_bits || limits.allow_privileged_bits)
            && (raw_mode & 0o6000) != 0
        {
            return Err(FurError::PrivilegedModeForbidden {
                path: norm_rel,
                mode: format!("{:04o}", raw_mode),
            });
        }

        match etype {
            tar::EntryType::Directory => {
                if entry_size != 0 {
                    return Err(FurError::CorruptArchive(format!(
                        "directory '{norm_rel}' has non-zero tar payload size {entry_size}"
                    )));
                }
                if expected.entry_type != FileEntryType::Dir {
                    return Err(FurError::EntryParityMismatch(format!(
                        "entry '{norm_rel}' is dir in tar but {:?} in manifest",
                        expected.entry_type
                    )));
                }
                if raw_mode != expected.parsed_mode()? {
                    return Err(FurError::EntryParityMismatch(format!(
                        "dir '{norm_rel}' mode {:04o} != manifest {}",
                        raw_mode, expected.mode
                    )));
                }
            }
            tar::EntryType::Symlink => {
                if entry_size != 0 {
                    return Err(FurError::CorruptArchive(format!(
                        "symlink '{norm_rel}' has non-zero tar payload size {entry_size}"
                    )));
                }
                if expected.entry_type != FileEntryType::Symlink {
                    return Err(FurError::EntryParityMismatch(format!(
                        "entry '{norm_rel}' is symlink in tar but {:?} in manifest",
                        expected.entry_type
                    )));
                }
                let link_target = entry
                    .link_name()
                    .map_err(|e| {
                        FurError::CorruptArchive(format!("invalid symlink '{norm_rel}': {e}"))
                    })?
                    .ok_or_else(|| {
                        FurError::CorruptArchive(format!("symlink '{norm_rel}' missing link target"))
                    })?
                    .to_string_lossy()
                    .to_string();
                validate_symlink_target(&norm_rel, &link_target)?;
                if expected.target.as_deref() != Some(link_target.as_str()) {
                    return Err(FurError::EntryParityMismatch(format!(
                        "symlink '{norm_rel}' target '{link_target}' != manifest {:?}",
                        expected.target
                    )));
                }
            }
            tar::EntryType::Regular => {
                if expected.entry_type != FileEntryType::File {
                    return Err(FurError::EntryParityMismatch(format!(
                        "entry '{norm_rel}' is file in tar but {:?} in manifest",
                        expected.entry_type
                    )));
                }
                if raw_mode != expected.parsed_mode()? {
                    return Err(FurError::EntryParityMismatch(format!(
                        "file '{norm_rel}' mode {:04o} != manifest {}",
                        raw_mode, expected.mode
                    )));
                }
                if entry_size > limits.max_file_bytes {
                    return Err(FurError::LimitExceeded(format!(
                        "file '{norm_rel}' size {entry_size} exceeds limit {}",
                        limits.max_file_bytes
                    )));
                }
                total_payload = total_payload
                    .checked_add(entry_size)
                    .ok_or_else(|| FurError::LimitExceeded("total payload overflow".to_string()))?;
                if total_payload > limits.max_total_bytes {
                    return Err(FurError::LimitExceeded(format!(
                        "total payload {total_payload} exceeds limit {}",
                        limits.max_total_bytes
                    )));
                }

                let mut stage_writer: Option<File> = if let Some(sdir) = stage_dest {
                    let dest = sdir.join(&norm_rel);
                    if let Some(p) = dest.parent() {
                        fs::create_dir_all(p)?;
                    }
                    Some(File::create(&dest)?)
                } else {
                    None
                };

                let mut hasher = Sha256::new();
                let mut buf = [0u8; 65536];
                let mut actual_size = 0u64;
                loop {
                    let n = entry.read(&mut buf)?;
                    if n == 0 {
                        break;
                    }
                    hasher.update(&buf[..n]);
                    if let Some(ref mut w) = stage_writer {
                        w.write_all(&buf[..n])?;
                    }
                    actual_size += n as u64;
                    if actual_size > limits.max_file_bytes {
                        return Err(FurError::LimitExceeded(format!(
                            "decompressed file '{norm_rel}' exceeded max_file_bytes"
                        )));
                    }
                }
                if let Some(mut w) = stage_writer {
                    w.flush()?;
                    #[cfg(unix)]
                    {
                        use std::os::unix::fs::PermissionsExt;
                        let dest = stage_dest.unwrap().join(&norm_rel);
                        fs::set_permissions(&dest, fs::Permissions::from_mode(raw_mode))?;
                    }
                    #[cfg(not(target_os = "linux"))]
                    w.sync_all()?;
                }
                if actual_size != expected.size {
                    return Err(FurError::EntryParityMismatch(format!(
                        "file '{norm_rel}' size {actual_size} != manifest {}",
                        expected.size
                    )));
                }
                let actual_sha = hex::encode(hasher.finalize());
                let exp_sha = expected.sha256.as_deref().unwrap_or("");
                if actual_sha != exp_sha {
                    return Err(FurError::HashMismatch {
                        path: norm_rel,
                        expected: exp_sha.to_string(),
                        actual: actual_sha,
                    });
                }
            }
            other => {
                return Err(FurError::UnsupportedFileType {
                    path: norm_rel,
                    kind: format!("{:?}", other),
                });
            }
        }
    }

    // Handle empty-payload meta-packages (no `data/` entries)
    if !metadata_finalized {
        finalize_metadata(
            &info_bytes,
            &files_bytes,
            &sig_bytes,
            opts,
            limits,
            &mut info,
            &mut expected_by_path,
            &mut info_sha,
            &mut files_sha,
            &mut parsed_sig,
        )?;
    }

    let expected_map = expected_by_path.unwrap();
    for path in expected_map.keys() {
        if !seen_payload.contains(path) {
            return Err(FurError::EntryParityMismatch(format!(
                "manifest entry '{path}' missing from archive data/"
            )));
        }
    }

    // Flush the entire private staging filesystem once per archive on Linux. All
    // payload data and permission changes must be durable before committing SQLite.
    #[cfg(target_os = "linux")]
    if let Some(stage) = stage_dest {
        use std::os::fd::AsRawFd;
        let dir = File::open(stage)?;
        if unsafe { libc::syncfs(dir.as_raw_fd()) } != 0 {
            return Err(std::io::Error::last_os_error().into());
        }
    }

    let files: Vec<FileEntry> = expected_map.into_values().collect();
    Ok(VerifiedPackage {
        info: info.unwrap(),
        files,
        signature: parsed_sig,
        archive_sha256,
        info_sha256: info_sha,
        files_sha256: files_sha,
        total_payload_bytes: total_payload,
    })
}

#[allow(clippy::too_many_arguments)]
fn finalize_metadata(
    info_bytes: &Option<Vec<u8>>,
    files_bytes: &Option<Vec<u8>>,
    sig_bytes: &Option<Vec<u8>>,
    opts: &VerifyOptions,
    limits: ArchiveLimits,
    info_out: &mut Option<FurInfo>,
    expected_out: &mut Option<BTreeMap<String, FileEntry>>,
    info_sha_out: &mut String,
    files_sha_out: &mut String,
    parsed_sig_out: &mut Option<FurSignature>,
) -> FurResult<()> {
    let ib = info_bytes
        .as_ref()
        .ok_or_else(|| FurError::CorruptArchive("missing .FURINFO.toml before data/".to_string()))?;
    let fb = files_bytes.as_ref().ok_or_else(|| {
        FurError::CorruptArchive("missing .FURFILES.sha256 before data/".to_string())
    })?;

    let info_str = std::str::from_utf8(ib)
        .map_err(|_| FurError::CorruptArchive(".FURINFO.toml is not valid UTF-8".to_string()))?;
    let files_str = std::str::from_utf8(fb).map_err(|_| {
        FurError::CorruptArchive(".FURFILES.sha256 is not valid UTF-8".to_string())
    })?;

    let parsed_info: FurInfo = toml::from_str(info_str)
        .map_err(|e| FurError::InvalidMetadata(format!("invalid .FURINFO.toml: {e}")))?;
    parsed_info.validate()?;

    let allow_priv = opts.allow_privileged_bits || limits.allow_privileged_bits;
    let parsed_files = parse_files_manifest(files_str, allow_priv)?;

    let i_sha = sha256_bytes(ib);
    let f_sha = sha256_bytes(fb);

    let parsed_sig = if let Some(sb) = sig_bytes {
        let s_str = std::str::from_utf8(sb).map_err(|_| {
            FurError::SignatureInvalid(".FURSIGN.ed25519 is not valid UTF-8".to_string())
        })?;
        let sig: FurSignature = serde_json::from_str(s_str)
            .map_err(|e| FurError::SignatureInvalid(format!("invalid .FURSIGN.ed25519: {e}")))?;
        if let Some(pk) = &opts.verifying_key_hex {
            verify_fur_signature(pk, &sig, &i_sha, &f_sha)?;
        } else if !opts.allow_unsigned {
            return Err(FurError::SignatureInvalid(
                "package has signature but no trusted public key was provided".to_string(),
            ));
        }
        Some(sig)
    } else {
        if !opts.allow_unsigned {
            return Err(FurError::UnsignedPackage(parsed_info.package_id()));
        }
        None
    };

    let mut map = BTreeMap::new();
    for entry in parsed_files {
        map.insert(entry.path.clone(), entry);
    }

    *info_out = Some(parsed_info);
    *expected_out = Some(map);
    *info_sha_out = i_sha;
    *files_sha_out = f_sha;
    *parsed_sig_out = parsed_sig;
    Ok(())
}

pub fn verify_package(
    archive_path: &Path,
    opts: &VerifyOptions,
    limits: ArchiveLimits,
) -> FurResult<VerifiedPackage> {
    verify_and_optionally_stage(archive_path, opts, limits, None)
}
