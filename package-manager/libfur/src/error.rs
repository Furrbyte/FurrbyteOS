use std::path::PathBuf;
use thiserror::Error;

pub type FurResult<T> = Result<T, FurError>;

#[derive(Debug, Error)]
pub enum FurError {
    #[error("invalid path '{path}': {reason}")]
    InvalidPath { path: String, reason: String },

    #[error("path '{path}' escapes target root via '{detail}'")]
    PathEscape { path: String, detail: String },

    #[error("reserved manager path cannot be owned by a package: '{0}'")]
    ReservedPath(String),

    #[error("invalid package metadata: {0}")]
    InvalidMetadata(String),

    #[error("corrupt or malformed .fur archive: {0}")]
    CorruptArchive(String),

    #[error("SHA-256 mismatch for '{path}': expected {expected}, got {actual}")]
    HashMismatch {
        path: String,
        expected: String,
        actual: String,
    },

    #[error("manifest/payload parity mismatch: {0}")]
    EntryParityMismatch(String),

    #[error("unsupported file type for '{path}': {kind}")]
    UnsupportedFileType { path: String, kind: String },

    #[error("privileged mode bits {mode} forbidden for '{path}'")]
    PrivilegedModeForbidden { path: String, mode: String },

    #[error("package limit exceeded: {0}")]
    LimitExceeded(String),

    #[error("unsigned package rejected (pass --allow-unsigned only in development mode): {0}")]
    UnsignedPackage(String),

    #[error("Ed25519 signature verification failed: {0}")]
    SignatureInvalid(String),

    #[error("target root '{0}' is not initialized (run 'furpkg init --root <dir>')")]
    RootNotInitialized(PathBuf),

    #[error("refusing to operate directly on live root '/' without --allow-live-root")]
    LiveRootForbidden,

    #[error("file ownership conflict on '{path}': already owned by '{owner}'")]
    OwnershipConflict { path: String, owner: String },

    #[error("unmanaged file already exists on disk at '{0}'")]
    UnmanagedConflict(String),

    #[error("refusing to remove user-modified file '{path}' (use --force-remove-modified or mark as config_files)")]
    UserModifiedFile { path: String },

    #[error("unfinished transaction '{tx_id}' (state={state}) blocks mutation; run 'furpkg recover --root <dir>' first")]
    IncompleteTransaction { tx_id: String, state: String },

    #[error("state lock is already held by another furpkg process: {0}")]
    LockBusy(PathBuf),

    #[error("package '{0}' is not installed")]
    PackageNotInstalled(String),

    #[error("package '{0}' is already installed (use upgrade)")]
    PackageAlreadyInstalled(String),

    #[error("dependency / conflict error: {0}")]
    DependencyError(String),

    #[error("invalid version or constraint '{0}': {1}")]
    VersionError(String, String),

    #[error("repository / TUF verification error: {0}")]
    RepoError(String),

    #[error("injected test fault triggered at '{0}'")]
    InjectedFault(String),

    #[error("database error: {0}")]
    Database(#[from] rusqlite::Error),

    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
}
