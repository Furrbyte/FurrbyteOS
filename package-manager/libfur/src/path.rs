use crate::error::{FurError, FurResult};
use std::path::{Path, PathBuf};

/// Reserved manager state prefixes that no package may ever own or overwrite.
pub const RESERVED_PREFIXES: &[&str] = &["var/lib/furpkg"];

/// Normalize a package-relative POSIX path, rejecting absolute paths, `.`, `..`,
/// empty components, backslashes, NUL bytes, and reserved manager paths.
pub fn normalize_rel_path(raw: &str) -> FurResult<String> {
    if raw.is_empty() {
        return Err(FurError::InvalidPath {
            path: raw.to_string(),
            reason: "path is empty".to_string(),
        });
    }
    if raw.contains('\0') {
        return Err(FurError::InvalidPath {
            path: raw.to_string(),
            reason: "contains NUL byte".to_string(),
        });
    }
    if raw.contains('\\') {
        return Err(FurError::InvalidPath {
            path: raw.to_string(),
            reason: "backslashes are forbidden in POSIX package paths".to_string(),
        });
    }
    if raw.starts_with('/') {
        return Err(FurError::InvalidPath {
            path: raw.to_string(),
            reason: "leading '/' is forbidden; package paths must be relative".to_string(),
        });
    }

    let trimmed = raw.trim_end_matches('/');
    if trimmed.is_empty() {
        return Err(FurError::InvalidPath {
            path: raw.to_string(),
            reason: "path resolves to root".to_string(),
        });
    }

    let mut parts: Vec<&str> = Vec::new();
    for seg in trimmed.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." {
            return Err(FurError::InvalidPath {
                path: raw.to_string(),
                reason: format!("forbidden path segment '{seg}'"),
            });
        }
        parts.push(seg);
    }

    let norm = parts.join("/");
    if is_reserved_path(&norm) {
        return Err(FurError::ReservedPath(norm));
    }
    Ok(norm)
}

pub fn is_reserved_path(norm_rel: &str) -> bool {
    RESERVED_PREFIXES
        .iter()
        .any(|prefix| norm_rel == *prefix || norm_rel.starts_with(&format!("{prefix}/")))
}

/// Validate that a symlink located at `link_rel` with target `target` cannot escape the target root.
///
/// Absolute targets (e.g. `/usr/bin/gzip` or `/lib64/ld-linux-x86-64.so.2`) are checked lexically
/// as rooted inside `<root>` (so they cannot contain `..` escaping above `/`), and relative
/// targets are resolved against `link_rel`'s parent directory, failing if `..` pops above root.
pub fn validate_symlink_target(link_rel: &str, target: &str) -> FurResult<()> {
    if target.is_empty() {
        return Err(FurError::InvalidPath {
            path: link_rel.to_string(),
            reason: "symlink target is empty".to_string(),
        });
    }
    if target.contains('\0') {
        return Err(FurError::InvalidPath {
            path: link_rel.to_string(),
            reason: "symlink target contains NUL byte".to_string(),
        });
    }

    let mut stack: Vec<&str> = Vec::new();
    if !target.starts_with('/') {
        if let Some((parent, _)) = link_rel.rsplit_once('/') {
            for seg in parent.split('/') {
                if !seg.is_empty() {
                    stack.push(seg);
                }
            }
        }
    }

    for seg in target.split('/') {
        match seg {
            "" | "." => continue,
            ".." => {
                if stack.pop().is_none() {
                    return Err(FurError::PathEscape {
                        path: link_rel.to_string(),
                        detail: format!("symlink target '{target}' escapes target root"),
                    });
                }
            }
            other => stack.push(other),
        }
    }

    let resolved = stack.join("/");
    if is_reserved_path(&resolved) {
        return Err(FurError::ReservedPath(resolved));
    }
    Ok(())
}

/// Resolve `rel` under `root`, verifying component-by-component with `symlink_metadata` (`lstat`)
/// that no existing parent directory component is a symlink that could redirect writes outside `root`.
pub fn safe_join_no_parent_symlink_escape(root: &Path, norm_rel: &str) -> FurResult<PathBuf> {
    let rel = normalize_rel_path(norm_rel)?;
    let mut path = root.to_path_buf();
    let mut parts = Path::new(&rel).components().peekable();
    while let Some(part) = parts.next() {
        path.push(part);
        if parts.peek().is_none() { break; }
        match std::fs::symlink_metadata(&path) {
            Ok(meta) if meta.is_symlink() => return Err(FurError::PathEscape {
                path: rel,
                detail: format!("package paths must use the real parent directory: {}", path.display()),
            }),
            Ok(_) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(e.into()),
        }
    }
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_and_rejects_bad_paths() {
        assert_eq!(normalize_rel_path("usr/bin/gzip").unwrap(), "usr/bin/gzip");
        assert_eq!(normalize_rel_path("usr/bin/").unwrap(), "usr/bin");
        assert!(normalize_rel_path("/etc/passwd").is_err());
        assert!(normalize_rel_path("../etc/passwd").is_err());
        assert!(normalize_rel_path("usr/../etc/passwd").is_err());
        assert!(normalize_rel_path("usr/./bin").is_err());
        assert!(normalize_rel_path("var/lib/furpkg/state.db").is_err());
        assert!(normalize_rel_path("var/lib/furpkg").is_err());
    }

    #[test]
    fn symlink_escape_rejected() {
        assert!(validate_symlink_target("usr/bin/gunzip", "gzip").is_ok());
        assert!(validate_symlink_target("usr/lib/libfoo.so", "../lib/libfoo.so.1").is_ok());
        assert!(validate_symlink_target("usr/bin/bad", "../../../etc/shadow").is_err());
        assert!(validate_symlink_target("usr/bin/bad2", "/../../etc/shadow").is_err());
        assert!(validate_symlink_target("usr/bin/bad3", "/var/lib/furpkg/state.db").is_err());
    }
}
