use crate::error::{FurError, FurResult};
use crate::path::{normalize_rel_path, validate_symlink_target};
use crate::version::{validate_pkg_name, DependencySpec, FurVersion};
use serde::{Deserialize, Serialize};

pub const FUR_SCHEMA_VERSION: u32 = 1;

pub const ALLOWED_ARCHITECTURES: &[&str] = &["x86_64", "any"];
pub const ALLOWED_TRIGGERS: &[&str] = &[
    "ldconfig",
    "systemd-tmpfiles",
    "depmod",
    "update-ca-trust",
    "glib-compile-schemas",
];

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct FurInfo {
    pub schema_version: u32,
    pub name: String,
    pub version: String,
    pub release: u64,
    pub architecture: String,
    pub description: String,
    pub license: String,
    #[serde(default)]
    pub upstream_url: String,
    #[serde(default)]
    pub build_source_id: String,
    pub build_epoch: i64,
    #[serde(default)]
    pub dependencies: Vec<String>,
    #[serde(default)]
    pub conflicts: Vec<String>,
    #[serde(default)]
    pub provides: Vec<String>,
    #[serde(default)]
    pub replaces: Vec<String>,
    #[serde(default)]
    pub config_files: Vec<String>,
    #[serde(default)]
    pub triggers: Vec<String>,
}

impl FurInfo {
    pub fn package_id(&self) -> String {
        format!("{}-{}-{}-{}", self.name, self.version, self.release, self.architecture)
    }

    pub fn parsed_version(&self) -> FurResult<FurVersion> {
        FurVersion::from_parts(&self.version, self.release)
    }

    pub fn parsed_dependencies(&self) -> FurResult<Vec<DependencySpec>> {
        self.dependencies
            .iter()
            .map(|d| DependencySpec::parse(d))
            .collect()
    }

    pub fn parsed_conflicts(&self) -> FurResult<Vec<DependencySpec>> {
        self.conflicts
            .iter()
            .map(|d| DependencySpec::parse(d))
            .collect()
    }

    pub fn validate(&self) -> FurResult<()> {
        if self.schema_version != FUR_SCHEMA_VERSION {
            return Err(FurError::InvalidMetadata(format!(
                "unsupported schema_version {} (expected {})",
                self.schema_version, FUR_SCHEMA_VERSION
            )));
        }
        validate_pkg_name(&self.name)?;
        if self.release == 0 {
            return Err(FurError::InvalidMetadata("release must be >= 1".to_string()));
        }
        let _ = self.parsed_version()?;
        if !ALLOWED_ARCHITECTURES.contains(&self.architecture.as_str()) {
            return Err(FurError::InvalidMetadata(format!(
                "unsupported architecture '{}'",
                self.architecture
            )));
        }
        if self.description.trim().is_empty() {
            return Err(FurError::InvalidMetadata(
                "description must not be empty".to_string(),
            ));
        }
        if self.license.trim().is_empty() {
            return Err(FurError::InvalidMetadata(
                "license must not be empty".to_string(),
            ));
        }
        for dep in &self.dependencies {
            DependencySpec::parse(dep)?;
        }
        for conf in &self.conflicts {
            DependencySpec::parse(conf)?;
        }
        for prov in &self.provides {
            DependencySpec::parse(prov)?;
        }
        for rep in &self.replaces {
            DependencySpec::parse(rep)?;
        }
        for cfg in &self.config_files {
            let norm = normalize_rel_path(cfg)?;
            if norm != *cfg {
                return Err(FurError::InvalidMetadata(format!(
                    "config_files entry '{cfg}' must be normalized ('{norm}')"
                )));
            }
        }
        for trig in &self.triggers {
            if !ALLOWED_TRIGGERS.contains(&trig.as_str()) {
                return Err(FurError::InvalidMetadata(format!(
                    "unknown/disallowed trigger '{trig}'"
                )));
            }
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum FileEntryType {
    File,
    Dir,
    Symlink,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct FileEntry {
    pub path: String,
    pub entry_type: FileEntryType,
    pub mode: String,
    pub uid: u32,
    pub gid: u32,
    pub size: u64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub sha256: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target: Option<String>,
}

impl FileEntry {
    pub fn parsed_mode(&self) -> FurResult<u32> {
        let trimmed = self.mode.trim_start_matches("0o");
        u32::from_str_radix(trimmed, 8).map_err(|_| {
            FurError::InvalidMetadata(format!(
                "invalid octal mode '{}' for '{}'",
                self.mode, self.path
            ))
        })
    }

    pub fn validate(&self, allow_privileged_bits: bool) -> FurResult<()> {
        let norm = normalize_rel_path(&self.path)?;
        if norm != self.path {
            return Err(FurError::InvalidPath {
                path: self.path.clone(),
                reason: format!("expected normalized path '{norm}'"),
            });
        }
        let mode_bits = self.parsed_mode()?;
        if !allow_privileged_bits && (mode_bits & 0o6000) != 0 {
            return Err(FurError::PrivilegedModeForbidden {
                path: self.path.clone(),
                mode: self.mode.clone(),
            });
        }
        match self.entry_type {
            FileEntryType::File => {
                let Some(digest) = &self.sha256 else {
                    return Err(FurError::InvalidMetadata(format!(
                        "regular file '{}' missing sha256",
                        self.path
                    )));
                };
                if digest.len() != 64 || !digest.chars().all(|c| c.is_ascii_hexdigit()) {
                    return Err(FurError::InvalidMetadata(format!(
                        "invalid sha256 '{}' for '{}'",
                        digest, self.path
                    )));
                }
                if self.target.is_some() {
                    return Err(FurError::InvalidMetadata(format!(
                        "regular file '{}' must not have symlink target",
                        self.path
                    )));
                }
            }
            FileEntryType::Dir => {
                if self.size != 0 || self.sha256.is_some() || self.target.is_some() {
                    return Err(FurError::InvalidMetadata(format!(
                        "directory '{}' must have size=0 and no sha256/target",
                        self.path
                    )));
                }
            }
            FileEntryType::Symlink => {
                let Some(target) = &self.target else {
                    return Err(FurError::InvalidMetadata(format!(
                        "symlink '{}' missing target",
                        self.path
                    )));
                };
                validate_symlink_target(&self.path, target)?;
                if self.sha256.is_some() {
                    return Err(FurError::InvalidMetadata(format!(
                        "symlink '{}' must not have sha256",
                        self.path
                    )));
                }
            }
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
pub struct FurSignature {
    pub schema_version: u32,
    pub algorithm: String,
    pub key_id: String,
    pub info_sha256: String,
    pub files_sha256: String,
    pub signature_hex: String,
}

#[derive(Debug, Clone, Copy)]
pub struct ArchiveLimits {
    pub max_metadata_bytes: u64,
    pub max_entries: usize,
    pub max_file_bytes: u64,
    pub max_total_bytes: u64,
    pub allow_privileged_bits: bool,
}

impl Default for ArchiveLimits {
    fn default() -> Self {
        Self {
            max_metadata_bytes: 32 * 1024 * 1024,
            max_entries: 200_000,
            max_file_bytes: 2 * 1024 * 1024 * 1024,
            max_total_bytes: 4 * 1024 * 1024 * 1024,
            allow_privileged_bits: false,
        }
    }
}

/// Serialize file inventory canonically (one JSON line per entry, sorted by path, LF).
pub fn serialize_files_manifest(entries: &[FileEntry]) -> FurResult<String> {
    let mut sorted = entries.to_vec();
    sorted.sort_by(|a, b| a.path.cmp(&b.path));
    let mut out = String::new();
    for entry in &sorted {
        let line = serde_json::to_string(entry)
            .map_err(|e| FurError::InvalidMetadata(format!("failed serializing file entry: {e}")))?;
        out.push_str(&line);
        out.push('\n');
    }
    Ok(out)
}

pub fn parse_files_manifest(raw: &str, allow_privileged_bits: bool) -> FurResult<Vec<FileEntry>> {
    let mut entries = Vec::new();
    let mut seen = std::collections::BTreeSet::new();
    for (idx, line) in raw.lines().enumerate() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let entry: FileEntry = serde_json::from_str(trimmed).map_err(|e| {
            FurError::InvalidMetadata(format!("invalid .FURFILES.sha256 line {}: {e}", idx + 1))
        })?;
        entry.validate(allow_privileged_bits)?;
        if !seen.insert(entry.path.clone()) {
            return Err(FurError::InvalidMetadata(format!(
                "duplicate path '{}' in .FURFILES.sha256",
                entry.path
            )));
        }
        entries.push(entry);
    }
    Ok(entries)
}
