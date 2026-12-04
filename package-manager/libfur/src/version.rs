use crate::error::{FurError, FurResult};
use std::cmp::Ordering;
use std::fmt;

/// Non-SemVer-tolerant upstream version + Furrbyte release identifier.
///
/// Format: `[epoch:]upstream[-release]`
/// Upstream segments follow RPM/Debian/Arch-style alphanumeric comparison with `~` sorting
/// before empty/any character (pre-releases like `1.0~rc1 < 1.0`).
#[derive(Debug, Clone, Eq)]
pub struct FurVersion {
    pub epoch: u64,
    pub upstream: String,
    pub release: Option<u64>,
}

impl FurVersion {
    pub fn parse(raw: &str) -> FurResult<Self> {
        let s = raw.trim();
        if s.is_empty() {
            return Err(FurError::VersionError(
                raw.to_string(),
                "version is empty".to_string(),
            ));
        }

        let (epoch, rest) = if let Some((ep, tail)) = s.split_once(':') {
            let ep_num = ep.parse::<u64>().map_err(|_| {
                FurError::VersionError(raw.to_string(), format!("invalid epoch '{ep}'"))
            })?;
            (ep_num, tail)
        } else {
            (0, s)
        };

        if rest.is_empty() {
            return Err(FurError::VersionError(
                raw.to_string(),
                "missing upstream version".to_string(),
            ));
        }

        // Split trailing `-<release>` only if the part after the last '-' is purely numeric
        let (upstream, release) = if let Some((u, r)) = rest.rsplit_once('-') {
            if !u.is_empty() && !r.is_empty() && r.chars().all(|c| c.is_ascii_digit()) {
                let rel_num = r.parse::<u64>().map_err(|_| {
                    FurError::VersionError(raw.to_string(), format!("invalid release '{r}'"))
                })?;
                (u.to_string(), Some(rel_num))
            } else {
                (rest.to_string(), None)
            }
        } else {
            (rest.to_string(), None)
        };

        if !upstream
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '+' | '~' | '-'))
        {
            return Err(FurError::VersionError(
                raw.to_string(),
                "contains unsupported characters".to_string(),
            ));
        }

        Ok(Self {
            epoch,
            upstream,
            release,
        })
    }

    pub fn from_parts(version: &str, release: u64) -> FurResult<Self> {
        Self::parse(version)?;
        Self::parse(&format!("{version}-{release}"))
    }
}

impl fmt::Display for FurVersion {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.epoch > 0 {
            write!(f, "{}:", self.epoch)?;
        }
        write!(f, "{}", self.upstream)?;
        if let Some(rel) = self.release {
            write!(f, "-{rel}")?;
        }
        Ok(())
    }
}

impl PartialEq for FurVersion {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other) == Ordering::Equal
    }
}

impl Ord for FurVersion {
    fn cmp(&self, other: &Self) -> Ordering {
        self.epoch
            .cmp(&other.epoch)
            .then_with(|| compare_upstream(&self.upstream, &other.upstream))
            .then_with(|| self.release.cmp(&other.release))
    }
}

impl PartialOrd for FurVersion {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// Compare two upstream version strings (non-SemVer safe: supports `2025c`, `1.14`, `2.46.0`,
/// `6.18.10`, `1.0~rc1`, `3.6.1`, `1.0_p1`, etc.).
pub fn compare_upstream(a: &str, b: &str) -> Ordering {
    let ab = a.as_bytes();
    let bb = b.as_bytes();
    let mut i = 0;
    let mut j = 0;

    while i < ab.len() || j < bb.len() {
        // Skip non-alphanumeric separators (`.`, `_`, `+`, `-`)
        while i < ab.len() && !ab[i].is_ascii_alphanumeric() && ab[i] != b'~' {
            i += 1;
        }
        while j < bb.len() && !bb[j].is_ascii_alphanumeric() && bb[j] != b'~' {
            j += 1;
        }

        // Handle `~` first: `~` sorts before everything, including end-of-string
        let a_tilde = ab.get(i) == Some(&b'~');
        let b_tilde = bb.get(j) == Some(&b'~');
        if a_tilde || b_tilde {
            if a_tilde && b_tilde {
                i += 1;
                j += 1;
                continue;
            }
            return if a_tilde {
                Ordering::Less
            } else {
                Ordering::Greater
            };
        }

        if i >= ab.len() || j >= bb.len() {
            break;
        }

        let a_is_digit = ab[i].is_ascii_digit();
        let b_is_digit = bb[j].is_ascii_digit();

        if a_is_digit && b_is_digit {
            let a_start = i;
            while i < ab.len() && ab[i].is_ascii_digit() {
                i += 1;
            }
            let b_start = j;
            while j < bb.len() && bb[j].is_ascii_digit() {
                j += 1;
            }
            let a_seg = trim_leading_zeros(&ab[a_start..i]);
            let b_seg = trim_leading_zeros(&bb[b_start..j]);
            match a_seg.len().cmp(&b_seg.len()).then_with(|| a_seg.cmp(b_seg)) {
                Ordering::Equal => continue,
                non_eq => return non_eq,
            }
        } else if a_is_digit != b_is_digit {
            // Numeric segments sort newer than alphabetic segments (e.g. `1.0.1 > 1.0a`)
            return if a_is_digit {
                Ordering::Greater
            } else {
                Ordering::Less
            };
        } else {
            let a_start = i;
            while i < ab.len() && ab[i].is_ascii_alphabetic() {
                i += 1;
            }
            let b_start = j;
            while j < bb.len() && bb[j].is_ascii_alphabetic() {
                j += 1;
            }
            match ab[a_start..i].cmp(&bb[b_start..j]) {
                Ordering::Equal => continue,
                non_eq => return non_eq,
            }
        }
    }

    // Handle remaining tail (check for `~` again!)
    if i < ab.len() {
        if ab[i] == b'~' {
            return Ordering::Less;
        }
        return Ordering::Greater;
    }
    if j < bb.len() {
        if bb[j] == b'~' {
            return Ordering::Greater;
        }
        return Ordering::Less;
    }
    Ordering::Equal
}

fn trim_leading_zeros(bytes: &[u8]) -> &[u8] {
    let mut k = 0;
    while k < bytes.len() && bytes[k] == b'0' {
        k += 1;
    }
    &bytes[k..]
}

#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub enum VersionOp {
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
}

#[derive(Debug, Clone, Eq, PartialEq)]
pub struct VersionConstraint {
    pub op: VersionOp,
    pub version: FurVersion,
}

impl VersionConstraint {
    pub fn matches(&self, candidate: &FurVersion) -> bool {
        let ord = if self.version.release.is_none() {
            let candidate_no_rel = FurVersion {
                epoch: candidate.epoch,
                upstream: candidate.upstream.clone(),
                release: None,
            };
            candidate_no_rel.cmp(&self.version)
        } else {
            candidate.cmp(&self.version)
        };
        match self.op {
            VersionOp::Eq => ord == Ordering::Equal,
            VersionOp::Ne => ord != Ordering::Equal,
            VersionOp::Lt => ord == Ordering::Less,
            VersionOp::Le => ord != Ordering::Greater,
            VersionOp::Gt => ord == Ordering::Greater,
            VersionOp::Ge => ord != Ordering::Less,
        }
    }
}

#[derive(Debug, Clone, Eq, PartialEq)]
pub struct DependencySpec {
    pub name: String,
    pub constraint: Option<VersionConstraint>,
}

impl DependencySpec {
    /// Parse `"glibc >= 2.43"`, `"bash"`, `"zlib = 1.3.2-1"`, `"foo<2.0"`.
    pub fn parse(raw: &str) -> FurResult<Self> {
        let s = raw.trim();
        if s.is_empty() {
            return Err(FurError::VersionError(
                raw.to_string(),
                "empty dependency spec".to_string(),
            ));
        }

        let ops = [
            (">=", VersionOp::Ge),
            ("<=", VersionOp::Le),
            ("!=", VersionOp::Ne),
            ("==", VersionOp::Eq),
            ("=", VersionOp::Eq),
            (">", VersionOp::Gt),
            ("<", VersionOp::Lt),
        ];

        for (tok, op) in ops {
            if let Some((lhs, rhs)) = s.split_once(tok) {
                let name = lhs.trim().to_string();
                validate_pkg_name(&name)?;
                let version = FurVersion::parse(rhs.trim())?;
                return Ok(Self {
                    name,
                    constraint: Some(VersionConstraint { op, version }),
                });
            }
        }

        validate_pkg_name(s)?;
        Ok(Self {
            name: s.to_string(),
            constraint: None,
        })
    }

    pub fn is_satisfied_by(&self, pkg_name: &str, ver: &FurVersion) -> bool {
        if self.name != pkg_name {
            return false;
        }
        match &self.constraint {
            Some(c) => c.matches(ver),
            None => true,
        }
    }
}

pub fn validate_pkg_name(name: &str) -> FurResult<()> {
    if name.is_empty() || name.len() > 128 {
        return Err(FurError::InvalidMetadata(format!(
            "invalid package name length: '{name}'"
        )));
    }
    let first = name.as_bytes()[0];
    if !first.is_ascii_lowercase() && !first.is_ascii_digit() {
        return Err(FurError::InvalidMetadata(format!(
            "package name '{name}' must start with lowercase ASCII letter or digit"
        )));
    }
    if !name
        .chars()
        .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c, '-' | '_' | '+' | '.'))
    {
        return Err(FurError::InvalidMetadata(format!(
            "package name '{name}' contains invalid characters"
        )));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compares_non_semver_versions() {
        let v = |s: &str| FurVersion::parse(s).unwrap();
        assert!(v("1.~a") < v("1.~b"));
        assert!(FurVersion::from_parts("2024-05", 1).unwrap() < FurVersion::from_parts("2024-06", 1).unwrap());
        assert!(v("1.14") > v("1.9"));
        assert!(v("2025c") > v("2025b"));
        assert!(v("1.0~rc1") < v("1.0"));
        assert!(v("1.14-2") > v("1.14-1"));
        assert!(v("1:0.9") > v("9.9"));
        assert!(v("2.46.0") > v("2.45"));
        // Strict total order: None < Some(1) < Some(2)
        assert_eq!(v("1.14-1").cmp(&v("1.14")), Ordering::Greater);
        assert_eq!(v("1.14").cmp(&v("1.14-1")), Ordering::Less);
        assert_ne!(v("1.14-1"), v("1.14"));
    }

    #[test]
    fn fur_version_ord_is_total_and_consistent_with_eq() {
        let v = |s: &str| FurVersion::parse(s).unwrap();
        let samples = vec![
            v("1.0~rc1"),
            v("1.0~rc1-1"),
            v("1.0"),
            v("1.00"),
            v("1.0-1"),
            v("1.0-2"),
            v("1.1"),
            v("1:0.1"),
            v("1:0.1-1"),
        ];

        // Reflexivity, antisymmetry, Eq consistency, and transitivity across all triples
        for a in &samples {
            assert_eq!(a.cmp(a), Ordering::Equal);
            assert_eq!(a, a);
            for b in &samples {
                let ab = a.cmp(b);
                let ba = b.cmp(a);
                assert_eq!(ab, ba.reverse(), "antisymmetry failed for {a} vs {b}");
                assert_eq!(ab == Ordering::Equal, a == b, "Ord/Eq mismatch for {a} vs {b}");
                for c in &samples {
                    if ab != Ordering::Greater && b.cmp(c) != Ordering::Greater {
                        assert_ne!(
                            a.cmp(c),
                            Ordering::Greater,
                            "transitivity failed for {a} <= {b} <= {c}"
                        );
                    }
                }
            }
        }

        // Sorting the pathological vector from Issue #19 produces a fully sorted result
        let mut to_sort = vec![
            v("1.0-2"),
            v("1.0"),
            v("1.0-1"),
            v("1.0"),
            v("1.0-2"),
            v("1.0-1"),
        ];
        to_sort.sort();
        assert_eq!(
            to_sort,
            vec![
                v("1.0"),
                v("1.0"),
                v("1.0-1"),
                v("1.0-1"),
                v("1.0-2"),
                v("1.0-2"),
            ]
        );
        for w in to_sort.windows(2) {
            assert!(w[0] <= w[1]);
        }
    }

    #[test]
    fn parses_dependency_specs() {
        let d = DependencySpec::parse("glibc >= 2.43").unwrap();
        assert_eq!(d.name, "glibc");
        assert!(d.is_satisfied_by("glibc", &FurVersion::from_parts("2.43", 1).unwrap()));
        assert!(d.is_satisfied_by("glibc", &FurVersion::from_parts("2.44", 1).unwrap()));
        assert!(!d.is_satisfied_by("glibc", &FurVersion::from_parts("2.42", 1).unwrap()));

        // Release-omitted constraints match any release of that upstream version
        let eq_no_rel = DependencySpec::parse("zlib = 1.14").unwrap();
        assert!(eq_no_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.14", 1).unwrap()));
        assert!(eq_no_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.14", 5).unwrap()));
        assert!(!eq_no_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.15", 1).unwrap()));

        let le_no_rel = DependencySpec::parse("zlib <= 1.14").unwrap();
        assert!(le_no_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.14", 9).unwrap()));
        assert!(!le_no_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.15", 1).unwrap()));

        let gt_no_rel = DependencySpec::parse("zlib > 1.14").unwrap();
        assert!(!gt_no_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.14", 9).unwrap()));
        assert!(gt_no_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.15", 1).unwrap()));

        // Release-qualified constraints enforce exact release ordering
        let ge_with_rel = DependencySpec::parse("zlib >= 1.14-2").unwrap();
        assert!(!ge_with_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.14", 1).unwrap()));
        assert!(ge_with_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.14", 2).unwrap()));
        assert!(ge_with_rel.is_satisfied_by("zlib", &FurVersion::from_parts("1.14", 3).unwrap()));
        assert!(!ge_with_rel.is_satisfied_by("zlib", &FurVersion::parse("1.14").unwrap()));
    }
}
