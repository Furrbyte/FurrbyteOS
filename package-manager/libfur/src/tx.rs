use crate::archive::{sha256_file, verify_and_optionally_stage, VerifiedPackage, VerifyOptions};
use crate::db::{
    commit_install_or_upgrade, commit_remove, count_other_owners, ensure_initialized_root,
    find_conflicting_file_owner, get_package, get_package_files, list_packages, open_db,
    state_dir, InstalledPackage, RootLock, ACTIVE_TX_FILE, TX_DIR,
};
use crate::error::{FurError, FurResult};
use crate::metadata::{ArchiveLimits, FileEntry, FileEntryType};
use crate::path::{normalize_rel_path, safe_join_no_parent_symlink_escape};
use crate::planner::{plan_install_or_upgrade, plan_remove};
use crate::triggers::{run_declarative_triggers, TriggerOutcome};
use chrono::Utc;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, Copy, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "UPPERCASE")]
pub enum TxState {
    Prepared,
    Applying,
    Committed,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ActiveTransaction {
    pub schema_version: u32,
    pub tx_id: String,
    pub action: String, // "install" | "upgrade" | "remove"
    pub package_name: String,
    pub state: TxState,
    pub created_at_utc: String,
    pub staging_dir: Option<String>,
    pub backup_dir: String,
    /// Paths backed up from target root before mutation (relpaths)
    pub backed_up_paths: Vec<String>,
    /// Newly placed target paths (relpaths) to remove on rollback
    pub placed_paths: Vec<String>,
    /// Newly created directories (relpaths, deepest-last) to prune on rollback
    pub created_dirs: Vec<String>,
    /// Paths that should be deleted after commit (obsolete files on upgrade or removed files)
    pub obsolete_paths: Vec<String>,
    /// Directories to try pruning after commit (empty dirs after remove/upgrade)
    pub obsolete_dirs: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TxOptions {
    pub allow_live_root: bool,
    pub allow_unsigned: bool,
    pub verifying_key_hex: Option<String>,
    pub allow_privileged_bits: bool,
    pub preserve_modified: bool,
    pub force_remove_modified: bool,
}

impl Default for TxOptions {
    fn default() -> Self {
        Self {
            allow_live_root: false,
            allow_unsigned: false,
            verifying_key_hex: None,
            allow_privileged_bits: false,
            preserve_modified: false,
            force_remove_modified: false,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PackageOpSummary {
    pub tx_id: String,
    pub action: String,
    pub package_name: String,
    pub old_version: Option<String>,
    pub new_version: Option<String>,
    pub files_affected: usize,
    pub preserved_files: Vec<String>,
    pub config_notices: Vec<String>,
    pub triggers: Vec<TriggerOutcome>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VerifyInstalledIssue {
    pub package_name: String,
    pub path: String,
    pub issue: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VerifyInstalledReport {
    pub root: String,
    pub packages_checked: usize,
    pub files_checked: usize,
    pub passed: bool,
    pub issues: Vec<VerifyInstalledIssue>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RecoverReport {
    pub root: String,
    pub recovered: bool,
    pub tx_id: Option<String>,
    pub previous_state: Option<String>,
    pub resolution: String,
    pub restored_paths: Vec<String>,
    pub cleaned_paths: Vec<String>,
}

fn check_injected_fault(point: &str) -> FurResult<()> {
    if let Ok(val) = std::env::var("FURPKG_INJECT_FAULT") {
        if val.trim() == point {
            return Err(FurError::InjectedFault(point.to_string()));
        }
    }
    Ok(())
}

fn active_tx_path(root: &Path) -> PathBuf {
    state_dir(root).join(ACTIVE_TX_FILE)
}

fn ensure_no_active_tx(root: &Path) -> FurResult<()> {
    let p = active_tx_path(root);
    if p.exists() {
        let raw = fs::read_to_string(&p)?;
        let tx: ActiveTransaction = serde_json::from_str(&raw).map_err(|e| {
            FurError::CorruptArchive(format!("corrupt active transaction journal: {e}"))
        })?;
        return Err(FurError::IncompleteTransaction {
            tx_id: tx.tx_id,
            state: format!("{:?}", tx.state),
        });
    }
    Ok(())
}

fn write_active_tx(root: &Path, tx: &ActiveTransaction) -> FurResult<()> {
    let p = active_tx_path(root);
    if let Some(parent) = p.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp = p.with_extension("json.tmp");
    let data = serde_json::to_string_pretty(tx)
        .map_err(|e| FurError::InvalidMetadata(e.to_string()))?
        + "\n";
    {
        let mut f = File::create(&tmp)?;
        f.write_all(data.as_bytes())?;
        f.flush()?;
        f.sync_all()?;
    }
    fs::rename(&tmp, &p)?;
    sync_dir(p.parent().unwrap())?;
    Ok(())
}

fn sync_dir(dir: &Path) -> FurResult<()> {
    #[cfg(unix)]
    {
        if let Ok(f) = File::open(dir) {
            let _ = f.sync_all();
        }
    }
    #[cfg(not(unix))]
    {
        let _ = dir;
    }
    Ok(())
}

fn new_tx_id(action: &str, pkg: &str) -> String {
    let ts = Utc::now().format("%Y%m%dT%H%M%S%.6fZ");
    let pid = std::process::id();
    format!("{ts}-{pid}-{action}-{pkg}")
}

fn is_live_root(root: &Path) -> bool {
    fs::canonicalize(root)
        .map(|p| p == Path::new("/"))
        .unwrap_or(false)
}

/// Install one or more `.fur` archives (fails if any is already installed).
pub fn install_packages(
    root: &Path,
    archives: &[PathBuf],
    opts: &TxOptions,
    limits: ArchiveLimits,
) -> FurResult<Vec<PackageOpSummary>> {
    apply_install_or_upgrade(root, archives, opts, limits, false)
}

/// Upgrade (or install) one or more `.fur` archives cleanly with config preservation & rollback safety.
pub fn upgrade_packages(
    root: &Path,
    archives: &[PathBuf],
    opts: &TxOptions,
    limits: ArchiveLimits,
) -> FurResult<Vec<PackageOpSummary>> {
    apply_install_or_upgrade(root, archives, opts, limits, true)
}

fn apply_install_or_upgrade(
    root: &Path,
    archives: &[PathBuf],
    opts: &TxOptions,
    limits: ArchiveLimits,
    allow_upgrade: bool,
) -> FurResult<Vec<PackageOpSummary>> {
    if archives.is_empty() {
        return Err(FurError::InvalidMetadata(
            "no .fur archive paths provided".to_string(),
        ));
    }
    let _sdir = ensure_initialized_root(root, opts.allow_live_root)?;
    let _lock = RootLock::acquire(root, opts.allow_live_root)?;
    ensure_no_active_tx(root)?;

    let verify_opts = VerifyOptions {
        allow_unsigned: opts.allow_unsigned,
        verifying_key_hex: opts.verifying_key_hex.clone(),
        allow_privileged_bits: opts.allow_privileged_bits,
    };

    // 1. Pre-flight verify ALL archives completely before mutating anything
    let mut verified_pkgs: Vec<VerifiedPackage> = Vec::with_capacity(archives.len());
    for path in archives {
        verified_pkgs.push(verify_and_optionally_stage(path, &verify_opts, limits, None)?);
    }

    let mut conn = open_db(root, opts.allow_live_root)?;
    let installed = list_packages(&conn)?;
    let plan = plan_install_or_upgrade(&installed, &verified_pkgs, allow_upgrade)?;

    // 2. Pre-flight conflict check across all planned steps BEFORE touching disk
    let mut batch_claimed_non_dirs: BTreeMap<String, String> = BTreeMap::new();
    for step in &plan {
        let pkg = &verified_pkgs[step.index];
        let exclude = if step.is_upgrade {
            Some(pkg.info.name.as_str())
        } else {
            None
        };
        let old_owned: BTreeSet<String> = if step.is_upgrade {
            get_package_files(&conn, &pkg.info.name)?
                .into_iter()
                .map(|f| f.path)
                .collect()
        } else {
            BTreeSet::new()
        };

        for entry in &pkg.files {
            if let Some(owner) =
                find_conflicting_file_owner(&conn, &entry.path, entry.entry_type, exclude)?
            {
                return Err(FurError::OwnershipConflict {
                    path: entry.path.clone(),
                    owner,
                });
            }
            if entry.entry_type != FileEntryType::Dir {
                if let Some(other) = batch_claimed_non_dirs.insert(entry.path.clone(), pkg.info.name.clone()) {
                    return Err(FurError::OwnershipConflict {
                        path: entry.path.clone(),
                        owner: other,
                    });
                }
            }

            // Check safe target path (no parent symlink escape) & unmanaged file conflict
            let target_abs = safe_join_no_parent_symlink_escape(root, &entry.path)?;
            if let Ok(meta) = fs::symlink_metadata(&target_abs) {
                match entry.entry_type {
                    FileEntryType::Dir => {
                        if !meta.file_type().is_dir() {
                            return Err(FurError::UnmanagedConflict(entry.path.clone()));
                        }
                    }
                    FileEntryType::File | FileEntryType::Symlink => {
                        if !old_owned.contains(&entry.path) {
                            return Err(FurError::UnmanagedConflict(entry.path.clone()));
                        }
                    }
                }
            }
        }
    }

    // 3. Execute each planned package in its own journaled two-phase transaction
    let live = is_live_root(root);
    let total_steps = plan.len();
    let mut summaries = Vec::with_capacity(total_steps);
    if total_steps > 0 {
        crate::progress::emit_line(&format!(
            "Unpacking & installing {} package(s)...",
            total_steps
        ));
    }
    for (step_idx, step) in plan.into_iter().enumerate() {
        let archive_path = &archives[step.index];
        let pkg = &verified_pkgs[step.index];
        let action = if step.is_upgrade { "upgrade" } else { "install" };
        let verb = if step.is_upgrade { "Upgrading" } else { "Installing" };
        let num = step_idx + 1;
        let pct = (((step_idx * 100) / total_steps.max(1)).min(99)) as u8;
        let bar = crate::progress::render_bar(pct, 20);
        let ver_desc = if let Some(ref old_v) = step.old_version {
            format!("{old_v} -> {}-{}", pkg.info.version, pkg.info.release)
        } else {
            format!("{}-{}", pkg.info.version, pkg.info.release)
        };
        crate::progress::emit_inplace(&format!(
            "[{num:>2}/{total_steps}] {bar} {pct:>3}% {verb} {} {ver_desc} ({} files)...",
            pkg.info.name,
            pkg.files.len()
        ));
        let summary = execute_single_install_or_upgrade(
            root,
            &mut conn,
            archive_path,
            pkg,
            action,
            step.old_version.as_deref(),
            &verify_opts,
            limits,
            live,
        )?;
        let done_pct = (((num * 100) / total_steps.max(1)).min(100)) as u8;
        let done_bar = crate::progress::render_bar(done_pct, 20);
        crate::progress::finish_line(&format!(
            "[{num:>2}/{total_steps}] {done_bar} {done_pct:>3}% {verb} {} {ver_desc} ({} files) OK",
            pkg.info.name,
            pkg.files.len()
        ));
        summaries.push(summary);
    }

    Ok(summaries)
}

#[allow(clippy::too_many_arguments)]
fn execute_single_install_or_upgrade(
    root: &Path,
    conn: &mut rusqlite::Connection,
    archive_path: &Path,
    pkg: &VerifiedPackage,
    action: &str,
    old_version: Option<&str>,
    verify_opts: &VerifyOptions,
    limits: ArchiveLimits,
    live: bool,
) -> FurResult<PackageOpSummary> {
    let tx_id = new_tx_id(action, &pkg.info.name);
    let tx_base = state_dir(root).join(TX_DIR);
    let staging_rel = format!("staging/{tx_id}");
    let backup_rel = format!("backup/{tx_id}");
    let staging_abs = tx_base.join(&staging_rel);
    let backup_abs = tx_base.join(&backup_rel);
    fs::create_dir_all(&staging_abs)?;
    fs::create_dir_all(&backup_abs)?;

    // Stage payload onto target root filesystem while re-verifying every byte
    let _staged_verified =
        verify_and_optionally_stage(archive_path, verify_opts, limits, Some(&staging_abs))?;

    let old_files_map: BTreeMap<String, FileEntry> = if action == "upgrade" {
        get_package_files(conn, &pkg.info.name)?
            .into_iter()
            .map(|f| (f.path.clone(), f))
            .collect()
    } else {
        BTreeMap::new()
    };

    let new_paths: BTreeSet<String> = pkg.files.iter().map(|f| f.path.clone()).collect();
    let cfg_set: BTreeSet<&str> = pkg.info.config_files.iter().map(|s| s.as_str()).collect();

    // Determine obsolete files & dirs (owned by old package, absent from new package)
    let mut obsolete_paths = Vec::new();
    let mut obsolete_dirs = Vec::new();
    let mut preserved_files = Vec::new();
    let mut config_notices = Vec::new();

    for (old_path, old_entry) in &old_files_map {
        if !new_paths.contains(old_path) {
            if old_entry.entry_type == FileEntryType::Dir {
                if count_other_owners(conn, old_path, &pkg.info.name)? == 0 {
                    obsolete_dirs.push(old_path.clone());
                }
            } else {
                // If user modified a config file that was removed in new version, preserve it!
                if cfg_set.contains(old_path.as_str()) && is_entry_modified_on_disk(root, old_entry)? {
                    preserved_files.push(old_path.clone());
                } else {
                    obsolete_paths.push(old_path.clone());
                }
            }
        }
    }
    obsolete_dirs.sort_by(|a, b| b.len().cmp(&a.len()).then_with(|| b.cmp(a)));

    // Write PREPARED WAL journal
    let mut tx = ActiveTransaction {
        schema_version: 1,
        tx_id: tx_id.clone(),
        action: action.to_string(),
        package_name: pkg.info.name.clone(),
        state: TxState::Prepared,
        created_at_utc: Utc::now().to_rfc3339(),
        staging_dir: Some(staging_rel),
        backup_dir: backup_rel,
        backed_up_paths: Vec::new(),
        placed_paths: Vec::new(),
        created_dirs: Vec::new(),
        obsolete_paths: obsolete_paths.clone(),
        obsolete_dirs: obsolete_dirs.clone(),
    };
    write_active_tx(root, &tx)?;
    check_injected_fault("after_prepare")?;

    // Transition -> APPLYING
    tx.state = TxState::Applying;
    write_active_tx(root, &tx)?;

    // 1. Create directories (shallowest first)
    let mut dir_entries: Vec<&FileEntry> = pkg
        .files
        .iter()
        .filter(|e| e.entry_type == FileEntryType::Dir)
        .collect();
    dir_entries.sort_by(|a, b| a.path.len().cmp(&b.path.len()).then_with(|| a.path.cmp(&b.path)));
    for entry in dir_entries {
        let abs = safe_join_no_parent_symlink_escape(root, &entry.path)?;
        if !abs.exists() {
            create_dir_tracking(root, &entry.path, entry.parsed_mode()?, &mut tx.created_dirs)?;
        }
    }
    write_active_tx(root, &tx)?;

    // 2. Place files and symlinks (backing up any existing target path first)
    let non_dirs: Vec<&FileEntry> = pkg
        .files
        .iter()
        .filter(|e| e.entry_type != FileEntryType::Dir)
        .collect();
    let midpoint = (non_dirs.len() / 2).max(1);

    for (idx, entry) in non_dirs.iter().enumerate() {
        if idx == midpoint {
            write_active_tx(root, &tx)?;
            check_injected_fault("mid_apply")?;
        }
        let _target_abs = safe_join_no_parent_symlink_escape(root, &entry.path)?;
        if let Some(parent_rel) = entry.path.rsplit_once('/').map(|(p, _)| p) {
            create_dir_tracking(root, parent_rel, 0o755, &mut tx.created_dirs)?;
        }

        // Check config preservation on upgrade:
        // If this path is a declared config_file, already existed in old package, was modified by user,
        // AND the new package's sha256 differs from old package's sha256 -> keep user file, write `.furnew`!
        let mut actual_rel = entry.path.clone();
        if action == "upgrade" && cfg_set.contains(entry.path.as_str()) {
            if let Some(old_entry) = old_files_map.get(&entry.path) {
                if old_entry.sha256 != entry.sha256 && is_entry_modified_on_disk(root, old_entry)? {
                    actual_rel = format!("{}.furnew", entry.path);
                    config_notices.push(format!(
                        "preserved user-modified '{}'; installed new default at '{}'",
                        entry.path, actual_rel
                    ));
                    preserved_files.push(entry.path.clone());
                }
            }
        }

        let actual_abs = safe_join_no_parent_symlink_escape(root, &actual_rel)?;

        // Back up existing path if present before replacing
        if fs::symlink_metadata(&actual_abs).is_ok() {
            backup_path_to(&actual_abs, &backup_abs.join(&actual_rel))?;
            tx.backed_up_paths.push(actual_rel.clone());
        }

        match entry.entry_type {
            FileEntryType::File => {
                let staged_file = staging_abs.join(&entry.path);
                move_path_exdev_safe(&staged_file, &actual_abs)?;
                tx.placed_paths.push(actual_rel.clone());
            }
            FileEntryType::Symlink => {
                let link_target = entry.target.as_deref().unwrap_or("");
                create_symlink(link_target, &actual_abs)?;
                tx.placed_paths.push(actual_rel.clone());
            }
            FileEntryType::Dir => unreachable!(),
        }
    }

    // Back up obsolete files so rollback can restore them if SQLite commit fails
    for obs in &obsolete_paths {
        let obs_abs = safe_join_no_parent_symlink_escape(root, obs)?;
        if fs::symlink_metadata(&obs_abs).is_ok() {
            backup_path_to(&obs_abs, &backup_abs.join(obs))?;
            tx.backed_up_paths.push(obs.clone());
        }
    }

    write_active_tx(root, &tx)?;
    check_injected_fault("before_db_commit")?;

    // 3. Commit SQLite state DB transaction
    commit_install_or_upgrade(
        conn,
        &tx_id,
        action,
        &pkg.info,
        &pkg.archive_sha256,
        &pkg.files,
        old_version,
    )?;

    // 4. Transition journal -> COMMITTED
    tx.state = TxState::Committed;
    write_active_tx(root, &tx)?;
    check_injected_fault("after_db_commit")?;

    // 5. Finalize post-commit cleanup (prune obsolete dirs & delete staging/backup/journal)
    finalize_committed_tx(root, &tx)?;

    // 6. Execute declarative triggers
    let triggers = run_declarative_triggers(root, &pkg.info.triggers, live)?;

    Ok(PackageOpSummary {
        tx_id,
        action: action.to_string(),
        package_name: pkg.info.name.clone(),
        old_version: old_version.map(|s| s.to_string()),
        new_version: Some(format!("{}-{}", pkg.info.version, pkg.info.release)),
        files_affected: pkg.files.len(),
        preserved_files,
        config_notices,
        triggers,
    })
}

/// Remove one or more installed packages safely with reverse-dependency check and user-modification protection.
pub fn remove_packages(
    root: &Path,
    names: &[String],
    opts: &TxOptions,
) -> FurResult<Vec<PackageOpSummary>> {
    if names.is_empty() {
        return Err(FurError::InvalidMetadata(
            "no package names provided for removal".to_string(),
        ));
    }
    let _sdir = ensure_initialized_root(root, opts.allow_live_root)?;
    let _lock = RootLock::acquire(root, opts.allow_live_root)?;
    ensure_no_active_tx(root)?;

    let mut conn = open_db(root, opts.allow_live_root)?;
    let installed = list_packages(&conn)?;
    let ordered = plan_remove(&installed, names)?;

    // Pre-flight check user-modified files across all targets before mutating disk
    let mut files_by_pkg: BTreeMap<String, (InstalledPackage, Vec<FileEntry>)> = BTreeMap::new();
    for name in &ordered {
        let pkg = get_package(&conn, name)?
            .ok_or_else(|| FurError::PackageNotInstalled(name.clone()))?;
        let files = get_package_files(&conn, name)?;
        let cfg_set: BTreeSet<&str> = pkg.config_files.iter().map(|s| s.as_str()).collect();

        for entry in &files {
            if entry.entry_type == FileEntryType::Dir {
                continue;
            }
            if is_entry_modified_on_disk(root, entry)? {
                let is_cfg = cfg_set.contains(entry.path.as_str());
                if !is_cfg && !opts.preserve_modified && !opts.force_remove_modified {
                    return Err(FurError::UserModifiedFile {
                        path: entry.path.clone(),
                    });
                }
            }
        }
        files_by_pkg.insert(name.clone(), (pkg, files));
    }

    let live = is_live_root(root);
    let mut summaries = Vec::with_capacity(ordered.len());
    for name in ordered {
        let (pkg, files) = files_by_pkg.remove(&name).unwrap();
        let summary = execute_single_remove(root, &mut conn, &pkg, &files, opts, live)?;
        summaries.push(summary);
    }

    Ok(summaries)
}

fn execute_single_remove(
    root: &Path,
    conn: &mut rusqlite::Connection,
    pkg: &InstalledPackage,
    files: &[FileEntry],
    opts: &TxOptions,
    live: bool,
) -> FurResult<PackageOpSummary> {
    let tx_id = new_tx_id("remove", &pkg.name);
    let tx_base = state_dir(root).join(TX_DIR);
    let backup_rel = format!("backup/{tx_id}");
    let backup_abs = tx_base.join(&backup_rel);
    fs::create_dir_all(&backup_abs)?;

    let cfg_set: BTreeSet<&str> = pkg.config_files.iter().map(|s| s.as_str()).collect();
    let mut to_remove_files = Vec::new();
    let mut to_prune_dirs = Vec::new();
    let mut preserved_files = Vec::new();

    for entry in files {
        if entry.entry_type == FileEntryType::Dir {
            if count_other_owners(conn, &entry.path, &pkg.name)? == 0 {
                to_prune_dirs.push(entry.path.clone());
            }
        } else {
            let modified = is_entry_modified_on_disk(root, entry)?;
            let is_cfg = cfg_set.contains(entry.path.as_str());
            if modified && (is_cfg || opts.preserve_modified) && !opts.force_remove_modified {
                preserved_files.push(entry.path.clone());
            } else {
                to_remove_files.push(entry.path.clone());
            }
        }
    }
    to_prune_dirs.sort_by(|a, b| b.len().cmp(&a.len()).then_with(|| b.cmp(a)));

    let mut tx = ActiveTransaction {
        schema_version: 1,
        tx_id: tx_id.clone(),
        action: "remove".to_string(),
        package_name: pkg.name.clone(),
        state: TxState::Prepared,
        created_at_utc: Utc::now().to_rfc3339(),
        staging_dir: None,
        backup_dir: backup_rel,
        backed_up_paths: Vec::new(),
        placed_paths: Vec::new(),
        created_dirs: Vec::new(),
        obsolete_paths: to_remove_files.clone(),
        obsolete_dirs: to_prune_dirs.clone(),
    };
    write_active_tx(root, &tx)?;
    check_injected_fault("after_prepare")?;

    tx.state = TxState::Applying;
    write_active_tx(root, &tx)?;

    let midpoint = (to_remove_files.len() / 2).max(1);
    for (idx, rel) in to_remove_files.iter().enumerate() {
        if idx == midpoint {
            write_active_tx(root, &tx)?;
            check_injected_fault("mid_apply")?;
        }
        let abs = safe_join_no_parent_symlink_escape(root, rel)?;
        if fs::symlink_metadata(&abs).is_ok() {
            backup_path_to(&abs, &backup_abs.join(rel))?;
            tx.backed_up_paths.push(rel.clone());
        }
    }

    write_active_tx(root, &tx)?;
    check_injected_fault("before_db_commit")?;

    let old_ver = format!("{}-{}", pkg.version, pkg.release);
    commit_remove(conn, &tx_id, &pkg.name, &old_ver)?;

    tx.state = TxState::Committed;
    write_active_tx(root, &tx)?;
    check_injected_fault("after_db_commit")?;

    finalize_committed_tx(root, &tx)?;
    let triggers = run_declarative_triggers(root, &pkg.triggers, live)?;

    Ok(PackageOpSummary {
        tx_id,
        action: "remove".to_string(),
        package_name: pkg.name.clone(),
        old_version: Some(old_ver),
        new_version: None,
        files_affected: to_remove_files.len(),
        preserved_files,
        config_notices: Vec::new(),
        triggers,
    })
}

/// Verify on-disk integrity of one or all installed packages against `state.db`.
pub fn verify_installed(
    root: &Path,
    package_name: Option<&str>,
    allow_live_root: bool,
) -> FurResult<VerifyInstalledReport> {
    let conn = open_db(root, allow_live_root)?;
    let pkgs = if let Some(name) = package_name {
        let p = get_package(&conn, name)?
            .ok_or_else(|| FurError::PackageNotInstalled(name.to_string()))?;
        vec![p]
    } else {
        list_packages(&conn)?
    };

    let mut files_checked = 0usize;
    let mut issues = Vec::new();

    for pkg in &pkgs {
        let files = get_package_files(&conn, &pkg.name)?;
        for entry in files {
            files_checked += 1;
            let abs = match safe_join_no_parent_symlink_escape(root, &entry.path) {
                Ok(p) => p,
                Err(e) => {
                    issues.push(VerifyInstalledIssue {
                        package_name: pkg.name.clone(),
                        path: entry.path,
                        issue: e.to_string(),
                    });
                    continue;
                }
            };
            let Ok(meta) = fs::symlink_metadata(&abs) else {
                issues.push(VerifyInstalledIssue {
                    package_name: pkg.name.clone(),
                    path: entry.path,
                    issue: "missing from target root".to_string(),
                });
                continue;
            };

            match entry.entry_type {
                FileEntryType::Dir => {
                    if !meta.file_type().is_dir() {
                        issues.push(VerifyInstalledIssue {
                            package_name: pkg.name.clone(),
                            path: entry.path,
                            issue: "expected directory on disk".to_string(),
                        });
                    }
                }
                FileEntryType::Symlink => {
                    if !meta.file_type().is_symlink() {
                        issues.push(VerifyInstalledIssue {
                            package_name: pkg.name.clone(),
                            path: entry.path,
                            issue: "expected symlink on disk".to_string(),
                        });
                    } else if let Ok(link) = fs::read_link(&abs) {
                        let actual = link.to_string_lossy().to_string();
                        if entry.target.as_deref() != Some(actual.as_str()) {
                            issues.push(VerifyInstalledIssue {
                                package_name: pkg.name.clone(),
                                path: entry.path,
                                issue: format!(
                                    "symlink target mismatch: expected {:?}, got '{actual}'",
                                    entry.target
                                ),
                            });
                        }
                    }
                }
                FileEntryType::File => {
                    if !meta.file_type().is_file() {
                        issues.push(VerifyInstalledIssue {
                            package_name: pkg.name.clone(),
                            path: entry.path,
                            issue: "expected regular file on disk".to_string(),
                        });
                    } else {
                        match sha256_file(&abs) {
                            Ok((actual_sha, actual_size)) => {
                                if actual_size != entry.size
                                    || entry.sha256.as_deref() != Some(actual_sha.as_str())
                                {
                                    issues.push(VerifyInstalledIssue {
                                        package_name: pkg.name.clone(),
                                        path: entry.path,
                                        issue: format!(
                                            "content modified: expected sha256={:?} size={}, got sha256={} size={}",
                                            entry.sha256, entry.size, actual_sha, actual_size
                                        ),
                                    });
                                }
                            }
                            Err(e) => issues.push(VerifyInstalledIssue {
                                package_name: pkg.name.clone(),
                                path: entry.path,
                                issue: format!("failed reading file: {e}"),
                            }),
                        }
                    }
                }
            }
        }
    }

    Ok(VerifyInstalledReport {
        root: root.display().to_string(),
        packages_checked: pkgs.len(),
        files_checked,
        passed: issues.is_empty(),
        issues,
    })
}

/// Deterministically recover an interrupted transaction according to `tx/active.json`.
pub fn recover_root(root: &Path, allow_live_root: bool) -> FurResult<RecoverReport> {
    let _sdir = ensure_initialized_root(root, allow_live_root)?;
    let _lock = RootLock::acquire(root, allow_live_root)?;

    let journal_path = active_tx_path(root);
    if !journal_path.exists() {
        return Ok(RecoverReport {
            root: root.display().to_string(),
            recovered: false,
            tx_id: None,
            previous_state: None,
            resolution: "no active transaction; root is clean".to_string(),
            restored_paths: Vec::new(),
            cleaned_paths: Vec::new(),
        });
    }

    let raw = fs::read_to_string(&journal_path)?;
    let tx: ActiveTransaction = serde_json::from_str(&raw).map_err(|e| {
        FurError::CorruptArchive(format!("cannot parse active transaction journal: {e}"))
    })?;

    let tx_base = state_dir(root).join(TX_DIR);
    let backup_abs = tx_base.join(&tx.backup_dir);
    let mut restored_paths = Vec::new();
    let mut cleaned_paths = Vec::new();

    let resolution = match tx.state {
        TxState::Prepared => {
            cleanup_tx_dirs(root, &tx)?;
            "aborted PREPARED transaction before filesystem mutation".to_string()
        }
        TxState::Applying => {
            // Roll back: remove newly placed files, restore backups, prune newly created empty dirs
            let backup_set: BTreeSet<&str> = tx.backed_up_paths.iter().map(|s| s.as_str()).collect();
            for rel in tx.placed_paths.iter().rev() {
                let abs = safe_join_no_parent_symlink_escape(root, rel)?;
                if fs::symlink_metadata(&abs).is_ok() {
                    let _ = fs::remove_file(&abs);
                    if !backup_set.contains(rel.as_str()) {
                        cleaned_paths.push(rel.clone());
                    }
                }
            }
            for rel in &tx.backed_up_paths {
                let src = backup_abs.join(rel);
                if fs::symlink_metadata(&src).is_ok() {
                    let dst = safe_join_no_parent_symlink_escape(root, rel)?;
                    if let Some(p) = dst.parent() {
                        fs::create_dir_all(p)?;
                    }
                    if fs::symlink_metadata(&dst).is_ok() {
                        let _ = fs::remove_file(&dst);
                    }
                    move_path_exdev_safe(&src, &dst)?;
                    restored_paths.push(rel.clone());
                }
            }
            let mut dirs = tx.created_dirs.clone();
            dirs.sort_by(|a, b| b.len().cmp(&a.len()).then_with(|| b.cmp(a)));
            for rel in dirs {
                if let Ok(abs) = safe_join_no_parent_symlink_escape(root, &rel) {
                    let _ = fs::remove_dir(&abs);
                }
            }
            cleanup_tx_dirs(root, &tx)?;
            "rolled back uncommitted APPLYING transaction; filesystem matches pre-transaction SQLite state".to_string()
        }
        TxState::Committed => {
            // Roll forward: finish removing any leftover obsolete files & dirs, then clear tx
            for rel in &tx.obsolete_paths {
                let abs = safe_join_no_parent_symlink_escape(root, rel)?;
                if fs::symlink_metadata(&abs).is_ok() {
                    let _ = fs::remove_file(&abs);
                    cleaned_paths.push(rel.clone());
                }
            }
            finalize_committed_tx(root, &tx)?;
            "rolled forward COMMITTED transaction and completed post-commit cleanup".to_string()
        }
    };

    Ok(RecoverReport {
        root: root.display().to_string(),
        recovered: true,
        tx_id: Some(tx.tx_id),
        previous_state: Some(format!("{:?}", tx.state)),
        resolution,
        restored_paths,
        cleaned_paths,
    })
}

fn finalize_committed_tx(root: &Path, tx: &ActiveTransaction) -> FurResult<()> {
    for rel in &tx.obsolete_dirs {
        if let Ok(abs) = safe_join_no_parent_symlink_escape(root, rel) {
            let _ = fs::remove_dir(&abs);
        }
    }
    cleanup_tx_dirs(root, tx)
}

fn cleanup_tx_dirs(root: &Path, tx: &ActiveTransaction) -> FurResult<()> {
    let tx_base = state_dir(root).join(TX_DIR);
    if let Some(s) = &tx.staging_dir {
        let sp = tx_base.join(s);
        if sp.exists() {
            let _ = fs::remove_dir_all(&sp);
        }
    }
    let bp = tx_base.join(&tx.backup_dir);
    if bp.exists() {
        let _ = fs::remove_dir_all(&bp);
    }
    let jp = active_tx_path(root);
    if jp.exists() {
        fs::remove_file(&jp)?;
    }
    Ok(())
}

/// Rename `src` -> `dst`, falling back to atomic copy+rename when crossing mount boundaries (EXDEV),
/// such as Btrfs subvolumes (`@` -> `@home`, `@var-log`) or separate `/boot` partitions.
fn move_path_exdev_safe(src: &Path, dst: &Path) -> FurResult<()> {
    match fs::rename(src, dst) {
        Ok(()) => Ok(()),
        Err(e) if e.raw_os_error() == Some(18) => {
            let meta = fs::symlink_metadata(src)?;
            let parent = dst.parent().ok_or_else(|| {
                std::io::Error::new(std::io::ErrorKind::InvalidInput, "destination has no parent")
            })?;
            let fname = dst
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or("entry");
            let tmp = parent.join(format!(".furpkg-xdev-{fname}.tmp"));
            let _ = fs::remove_file(&tmp);
            if meta.file_type().is_symlink() {
                let target = fs::read_link(src)?;
                std::os::unix::fs::symlink(&target, &tmp)?;
            } else {
                fs::copy(src, &tmp)?;
                fs::set_permissions(&tmp, meta.permissions())?;
            }
            fs::rename(&tmp, dst)?;
            let _ = fs::remove_file(src);
            Ok(())
        }
        Err(e) => Err(e.into()),
    }
}

fn backup_path_to(src: &Path, dst: &Path) -> FurResult<()> {
    if let Some(p) = dst.parent() {
        fs::create_dir_all(p)?;
    }
    move_path_exdev_safe(src, dst)?;
    Ok(())
}

fn create_dir_tracking(
    root: &Path,
    norm_rel: &str,
    mode: u32,
    created_dirs: &mut Vec<String>,
) -> FurResult<()> {
    let norm = normalize_rel_path(norm_rel)?;
    let mut cur_rel = String::new();
    let segments: Vec<&str> = norm.split('/').collect();
    for (idx, seg) in segments.iter().enumerate() {
        if !cur_rel.is_empty() {
            cur_rel.push('/');
        }
        cur_rel.push_str(seg);
        let abs = safe_join_no_parent_symlink_escape(root, &cur_rel)?;
        if fs::symlink_metadata(&abs).is_err() {
            fs::create_dir(&abs)?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let dir_mode = if idx + 1 == segments.len() { mode } else { 0o755 };
                fs::set_permissions(&abs, fs::Permissions::from_mode(dir_mode))?;
            }
            if !created_dirs.contains(&cur_rel) {
                created_dirs.push(cur_rel.clone());
            }
        }
    }
    Ok(())
}

fn create_symlink(target: &str, link_abs: &Path) -> FurResult<()> {
    #[cfg(unix)]
    {
        std::os::unix::fs::symlink(target, link_abs)?;
        Ok(())
    }
    #[cfg(not(unix))]
    {
        let _ = (target, link_abs);
        Err(FurError::UnsupportedFileType {
            path: link_abs.display().to_string(),
            kind: "symlink creation requires Unix target".to_string(),
        })
    }
}

fn is_entry_modified_on_disk(root: &Path, entry: &FileEntry) -> FurResult<bool> {
    let abs = safe_join_no_parent_symlink_escape(root, &entry.path)?;
    let Ok(meta) = fs::symlink_metadata(&abs) else {
        return Ok(false);
    };
    match entry.entry_type {
        FileEntryType::Dir => Ok(false),
        FileEntryType::Symlink => {
            if !meta.file_type().is_symlink() {
                return Ok(true);
            }
            let target = fs::read_link(&abs)?.to_string_lossy().to_string();
            Ok(entry.target.as_deref() != Some(target.as_str()))
        }
        FileEntryType::File => {
            if !meta.file_type().is_file() {
                return Ok(true);
            }
            let (sha, size) = sha256_file(&abs)?;
            Ok(size != entry.size || entry.sha256.as_deref() != Some(sha.as_str()))
        }
    }
}
