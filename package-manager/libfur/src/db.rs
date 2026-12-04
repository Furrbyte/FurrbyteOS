use crate::error::{FurError, FurResult};
use crate::metadata::{FileEntry, FileEntryType, FurInfo};
use chrono::Utc;
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use std::fs::{self, File, OpenOptions};
use std::path::{Path, PathBuf};

pub const STATE_REL_DIR: &str = "var/lib/furpkg";
pub const ROOT_MARKER_FILE: &str = "root.toml";
pub const DB_FILE: &str = "state.db";
pub const LOCK_FILE: &str = "lock";
pub const REPO_LOCK_FILE: &str = ".furrepo.lock";
pub const TX_DIR: &str = "tx";
pub const ACTIVE_TX_FILE: &str = "tx/active.json";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RootMarker {
    pub schema_version: u32,
    pub initialized_at_utc: String,
    pub root_kind: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstalledPackage {
    pub name: String,
    pub version: String,
    pub release: u64,
    pub architecture: String,
    pub description: String,
    pub license: String,
    pub upstream_url: String,
    pub build_source_id: String,
    pub build_epoch: i64,
    pub archive_sha256: String,
    pub installed_at_utc: String,
    pub dependencies: Vec<String>,
    pub conflicts: Vec<String>,
    pub provides: Vec<String>,
    pub replaces: Vec<String>,
    pub config_files: Vec<String>,
    pub triggers: Vec<String>,
}

impl InstalledPackage {
    pub fn package_id(&self) -> String {
        format!(
            "{}-{}-{}-{}",
            self.name, self.version, self.release, self.architecture
        )
    }
}

pub fn state_dir(root: &Path) -> PathBuf {
    root.join(STATE_REL_DIR)
}

pub fn check_root_safety(root: &Path, allow_live_root: bool) -> FurResult<()> {
    let canonical = fs::canonicalize(root).unwrap_or_else(|_| root.to_path_buf());
    if canonical == Path::new("/") && !allow_live_root {
        return Err(FurError::LiveRootForbidden);
    }
    Ok(())
}

/// Initialize a target root directory with `<root>/var/lib/furpkg/{root.toml,state.db,tx/}`.
pub fn init_root(root: &Path, allow_live_root: bool) -> FurResult<PathBuf> {
    fs::create_dir_all(root)?;
    check_root_safety(root, allow_live_root)?;

    let sdir = state_dir(root);
    fs::create_dir_all(sdir.join(TX_DIR))?;

    let marker_path = sdir.join(ROOT_MARKER_FILE);
    if !marker_path.exists() {
        let marker = RootMarker {
            schema_version: 1,
            initialized_at_utc: Utc::now().to_rfc3339(),
            root_kind: if allow_live_root {
                "live-root".to_string()
            } else {
                "isolated-root".to_string()
            },
        };
        let toml_str = toml::to_string_pretty(&marker)
            .map_err(|e| FurError::InvalidMetadata(e.to_string()))?;
        fs::write(&marker_path, toml_str)?;
    }

    let conn = open_connection(&sdir.join(DB_FILE))?;
    migrate_schema(&conn)?;
    Ok(sdir)
}

pub fn ensure_initialized_root(root: &Path, allow_live_root: bool) -> FurResult<PathBuf> {
    check_root_safety(root, allow_live_root)?;
    let sdir = state_dir(root);
    if !sdir.join(ROOT_MARKER_FILE).is_file() || !sdir.join(DB_FILE).is_file() {
        return Err(FurError::RootNotInitialized(root.to_path_buf()));
    }
    Ok(sdir)
}

pub struct RootLock {
    _file: File,
}

impl RootLock {
    pub fn acquire(root: &Path, allow_live_root: bool) -> FurResult<Self> {
        let sdir = ensure_initialized_root(root, allow_live_root)?;
        let lock_path = sdir.join(LOCK_FILE);
        let file = acquire_exclusive_lock_file(&lock_path)?;
        Ok(Self { _file: file })
    }
}

/// Exclusive non-blocking lock on `<repo_dir>/.furrepo.lock` (mode `0o600`) serializing all
/// mutating `furrepo` operations (`init`, `add`, `rotate-root`, `refresh`).
pub struct RepoLock {
    _file: File,
}

impl RepoLock {
    pub fn acquire(repo_dir: &Path) -> FurResult<Self> {
        let lock_path = repo_dir.join(REPO_LOCK_FILE);
        let file = acquire_exclusive_lock_file(&lock_path)?;
        Ok(Self { _file: file })
    }
}

fn acquire_exclusive_lock_file(lock_path: &Path) -> FurResult<File> {
    let mut opts = OpenOptions::new();
    opts.create(true).read(true).write(true).truncate(false);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    let file = opts.open(lock_path)?;

    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        use std::os::unix::io::AsRawFd;
        // Tighten pre-existing lock files (e.g. from older installs with 0644) to 0600 so
        // unprivileged local users cannot open a read-only fd and take flock(2) on them.
        file.set_permissions(fs::Permissions::from_mode(0o600))?;
        let rc = unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) };
        if rc != 0 {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::EWOULDBLOCK) {
                return Err(FurError::LockBusy(lock_path.to_path_buf()));
            }
            return Err(FurError::Io(err));
        }
    }

    Ok(file)
}

pub fn open_db(root: &Path, allow_live_root: bool) -> FurResult<Connection> {
    let sdir = ensure_initialized_root(root, allow_live_root)?;
    let conn = open_connection(&sdir.join(DB_FILE))?;
    migrate_schema(&conn)?;
    Ok(conn)
}

fn open_connection(db_path: &Path) -> FurResult<Connection> {
    let conn = Connection::open(db_path)?;
    conn.pragma_update(None, "journal_mode", "WAL")?;
    conn.pragma_update(None, "synchronous", "FULL")?;
    conn.pragma_update(None, "foreign_keys", "ON")?;
    Ok(conn)
}

fn migrate_schema(conn: &Connection) -> FurResult<()> {
    conn.execute_batch(
        r#"
        CREATE TABLE IF NOT EXISTS packages (
            name TEXT PRIMARY KEY,
            version TEXT NOT NULL,
            release INTEGER NOT NULL,
            architecture TEXT NOT NULL,
            description TEXT NOT NULL,
            license TEXT NOT NULL,
            upstream_url TEXT NOT NULL,
            build_source_id TEXT NOT NULL,
            build_epoch INTEGER NOT NULL,
            archive_sha256 TEXT NOT NULL,
            installed_at_utc TEXT NOT NULL,
            dependencies_json TEXT NOT NULL,
            conflicts_json TEXT NOT NULL,
            provides_json TEXT NOT NULL,
            replaces_json TEXT NOT NULL,
            config_files_json TEXT NOT NULL,
            triggers_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS files (
            path TEXT NOT NULL,
            package_name TEXT NOT NULL,
            entry_type TEXT NOT NULL,
            mode TEXT NOT NULL,
            uid INTEGER NOT NULL,
            gid INTEGER NOT NULL,
            size INTEGER NOT NULL,
            sha256 TEXT,
            target TEXT,
            is_config INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (path, package_name),
            FOREIGN KEY (package_name) REFERENCES packages(name) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_files_path ON files(path);
        CREATE INDEX IF NOT EXISTS idx_files_pkg ON files(package_name);

        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tx_id TEXT NOT NULL,
            action TEXT NOT NULL,
            package_name TEXT NOT NULL,
            old_version TEXT,
            new_version TEXT,
            recorded_at_utc TEXT NOT NULL
        );
        "#,
    )?;
    Ok(())
}

pub fn list_packages(conn: &Connection) -> FurResult<Vec<InstalledPackage>> {
    let mut stmt = conn.prepare(
        "SELECT name, version, release, architecture, description, license, upstream_url,
                build_source_id, build_epoch, archive_sha256, installed_at_utc,
                dependencies_json, conflicts_json, provides_json, replaces_json,
                config_files_json, triggers_json
         FROM packages ORDER BY name ASC",
    )?;
    let rows = stmt.query_map([], row_to_installed_package)?;
    let mut out = Vec::new();
    for r in rows {
        out.push(r?);
    }
    Ok(out)
}

pub fn get_package(conn: &Connection, name: &str) -> FurResult<Option<InstalledPackage>> {
    let mut stmt = conn.prepare(
        "SELECT name, version, release, architecture, description, license, upstream_url,
                build_source_id, build_epoch, archive_sha256, installed_at_utc,
                dependencies_json, conflicts_json, provides_json, replaces_json,
                config_files_json, triggers_json
         FROM packages WHERE name = ?1",
    )?;
    let res = stmt.query_row([name], row_to_installed_package).optional()?;
    Ok(res)
}

fn row_to_installed_package(row: &rusqlite::Row<'_>) -> rusqlite::Result<InstalledPackage> {
    let parse_vec = |idx: usize| -> rusqlite::Result<Vec<String>> {
        let s: String = row.get(idx)?;
        Ok(serde_json::from_str(&s).unwrap_or_default())
    };
    Ok(InstalledPackage {
        name: row.get(0)?,
        version: row.get(1)?,
        release: row.get::<_, i64>(2)? as u64,
        architecture: row.get(3)?,
        description: row.get(4)?,
        license: row.get(5)?,
        upstream_url: row.get(6)?,
        build_source_id: row.get(7)?,
        build_epoch: row.get(8)?,
        archive_sha256: row.get(9)?,
        installed_at_utc: row.get(10)?,
        dependencies: parse_vec(11)?,
        conflicts: parse_vec(12)?,
        provides: parse_vec(13)?,
        replaces: parse_vec(14)?,
        config_files: parse_vec(15)?,
        triggers: parse_vec(16)?,
    })
}

pub fn get_package_files(conn: &Connection, pkg_name: &str) -> FurResult<Vec<FileEntry>> {
    let mut stmt = conn.prepare(
        "SELECT path, entry_type, mode, uid, gid, size, sha256, target
         FROM files WHERE package_name = ?1 ORDER BY path ASC",
    )?;
    let rows = stmt.query_map([pkg_name], |row| {
        let et_str: String = row.get(1)?;
        let entry_type = match et_str.as_str() {
            "dir" => FileEntryType::Dir,
            "symlink" => FileEntryType::Symlink,
            _ => FileEntryType::File,
        };
        Ok(FileEntry {
            path: row.get(0)?,
            entry_type,
            mode: row.get(2)?,
            uid: row.get::<_, i64>(3)? as u32,
            gid: row.get::<_, i64>(4)? as u32,
            size: row.get::<_, i64>(5)? as u64,
            sha256: row.get(6)?,
            target: row.get(7)?,
        })
    })?;
    let mut out = Vec::new();
    for r in rows {
        out.push(r?);
    }
    Ok(out)
}

/// Find non-directory owners of `path` other than `exclude_pkg`.
/// Shared directories may be co-owned by multiple packages, while files and symlinks have a single owner.
pub fn find_conflicting_file_owner(
    conn: &Connection,
    path: &str,
    incoming_type: FileEntryType,
    exclude_pkg: Option<&str>,
) -> FurResult<Option<String>> {
    let mut stmt = conn.prepare("SELECT package_name, entry_type FROM files WHERE path = ?1")?;
    let rows = stmt.query_map([path], |row| {
        Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
    })?;
    for r in rows {
        let (owner, owner_type) = r?;
        if exclude_pkg == Some(owner.as_str()) {
            continue;
        }
        // Two packages may share a directory; any file/symlink clash or dir-vs-non-dir clash conflicts!
        if !(incoming_type == FileEntryType::Dir && owner_type == "dir") {
            return Ok(Some(owner));
        }
    }
    Ok(None)
}

pub fn count_other_owners(conn: &Connection, path: &str, exclude_pkg: &str) -> FurResult<usize> {
    let count: i64 = conn.query_row(
        "SELECT COUNT(*) FROM files WHERE path = ?1 AND package_name != ?2",
        params![path, exclude_pkg],
        |row| row.get(0),
    )?;
    Ok(count as usize)
}

pub fn commit_install_or_upgrade(
    conn: &mut Connection,
    tx_id: &str,
    action: &str,
    info: &FurInfo,
    archive_sha256: &str,
    files: &[FileEntry],
    old_version: Option<&str>,
) -> FurResult<()> {
    let tx = conn.savepoint()?;
    tx.execute("DELETE FROM files WHERE package_name = ?1", [&info.name])?;
    tx.execute("DELETE FROM packages WHERE name = ?1", [&info.name])?;

    let now = Utc::now().to_rfc3339();
    let cfg_set: std::collections::BTreeSet<&str> =
        info.config_files.iter().map(|s| s.as_str()).collect();

    tx.execute(
        "INSERT INTO packages (
            name, version, release, architecture, description, license, upstream_url,
            build_source_id, build_epoch, archive_sha256, installed_at_utc,
            dependencies_json, conflicts_json, provides_json, replaces_json,
            config_files_json, triggers_json
         ) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12,?13,?14,?15,?16,?17)",
        params![
            info.name,
            info.version,
            info.release as i64,
            info.architecture,
            info.description,
            info.license,
            info.upstream_url,
            info.build_source_id,
            info.build_epoch,
            archive_sha256,
            now,
            serde_json::to_string(&info.dependencies).unwrap_or_else(|_| "[]".into()),
            serde_json::to_string(&info.conflicts).unwrap_or_else(|_| "[]".into()),
            serde_json::to_string(&info.provides).unwrap_or_else(|_| "[]".into()),
            serde_json::to_string(&info.replaces).unwrap_or_else(|_| "[]".into()),
            serde_json::to_string(&info.config_files).unwrap_or_else(|_| "[]".into()),
            serde_json::to_string(&info.triggers).unwrap_or_else(|_| "[]".into()),
        ],
    )?;

    {
        let mut fstmt = tx.prepare(
            "INSERT INTO files (
                path, package_name, entry_type, mode, uid, gid, size, sha256, target, is_config
             ) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10)",
        )?;
        for entry in files {
            let et_str = match entry.entry_type {
                FileEntryType::File => "file",
                FileEntryType::Dir => "dir",
                FileEntryType::Symlink => "symlink",
            };
            let is_cfg: i64 = if cfg_set.contains(entry.path.as_str()) {
                1
            } else {
                0
            };
            fstmt.execute(params![
                entry.path,
                info.name,
                et_str,
                entry.mode,
                entry.uid as i64,
                entry.gid as i64,
                entry.size as i64,
                entry.sha256,
                entry.target,
                is_cfg,
            ])?;
        }
    }

    let new_ver = format!("{}-{}", info.version, info.release);
    tx.execute(
        "INSERT INTO history (tx_id, action, package_name, old_version, new_version, recorded_at_utc)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
        params![tx_id, action, info.name, old_version, new_ver, now],
    )?;

    tx.commit()?;
    Ok(())
}

pub fn commit_remove(
    conn: &mut Connection,
    tx_id: &str,
    pkg_name: &str,
    old_version: &str,
) -> FurResult<()> {
    let tx = conn.savepoint()?;
    tx.execute("DELETE FROM files WHERE package_name = ?1", [pkg_name])?;
    tx.execute("DELETE FROM packages WHERE name = ?1", [pkg_name])?;
    let now = Utc::now().to_rfc3339();
    tx.execute(
        "INSERT INTO history (tx_id, action, package_name, old_version, new_version, recorded_at_utc)
         VALUES (?1, 'remove', ?2, ?3, NULL, ?4)",
        params![tx_id, pkg_name, old_version, now],
    )?;
    tx.commit()?;
    Ok(())
}
