use crate::archive::VerifiedPackage;
use crate::db::InstalledPackage;
use crate::error::{FurError, FurResult};
use crate::version::{DependencySpec, FurVersion};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Clone, Eq, PartialEq)]
pub struct PlannedInstallStep {
    pub index: usize,
    pub package_name: String,
    pub is_upgrade: bool,
    pub old_version: Option<String>,
    pub new_version: String,
}

/// Deterministic dependency & conflict planner for a batch of verified `.fur` packages.
///
/// Validates:
/// 1. No duplicate package names in the requested batch.
/// 2. In `install` mode, packages must not already be installed; in `upgrade` mode, packages may
///    upgrade existing packages or install newly required ones.
/// 3. All dependencies of incoming packages (and remaining installed packages after upgrades) are
///    satisfied by the resulting post-transaction package set (including `provides`).
/// 4. No bidirectional `conflicts` between resulting packages.
/// 5. Deterministic topological order (dependencies installed before dependents; cycle detection).
pub fn plan_install_or_upgrade(
    installed: &[InstalledPackage],
    incoming: &[VerifiedPackage],
    allow_upgrade: bool,
) -> FurResult<Vec<PlannedInstallStep>> {
    let mut installed_map: BTreeMap<String, &InstalledPackage> = BTreeMap::new();
    for pkg in installed {
        installed_map.insert(pkg.name.clone(), pkg);
    }

    let mut incoming_by_name: BTreeMap<String, (usize, &VerifiedPackage)> = BTreeMap::new();
    for (idx, pkg) in incoming.iter().enumerate() {
        let name = pkg.info.name.clone();
        if incoming_by_name.contains_key(&name) {
            return Err(FurError::DependencyError(format!(
                "duplicate package '{name}' in transaction request"
            )));
        }
        if !allow_upgrade && installed_map.contains_key(&name) {
            return Err(FurError::PackageAlreadyInstalled(name));
        }
        if let Some(old) = installed_map.get(&name) {
            if pkg.info.parsed_version()? < FurVersion::from_parts(&old.version, old.release)? {
                return Err(FurError::DependencyError(format!("refusing downgrade of {name}")));
            }
        }
        incoming_by_name.insert(name, (idx, pkg));
    }

    // Build post-transaction effective package map (name -> (FurVersion, provides, deps, conflicts))
    let mut final_versions: BTreeMap<String, FurVersion> = BTreeMap::new();
    let mut final_provides: BTreeMap<String, Vec<(String, FurVersion)>> = BTreeMap::new();
    let mut final_conflicts: BTreeMap<String, Vec<DependencySpec>> = BTreeMap::new();
    let mut final_deps: BTreeMap<String, Vec<DependencySpec>> = BTreeMap::new();

    for pkg in installed {
        if incoming_by_name.contains_key(&pkg.name) {
            continue;
        }
        let ver = FurVersion::from_parts(&pkg.version, pkg.release)?;
        final_versions.insert(pkg.name.clone(), ver.clone());
        register_provides(&pkg.name, &ver, &pkg.provides, &mut final_provides)?;
        final_deps.insert(
            pkg.name.clone(),
            pkg.dependencies
                .iter()
                .map(|d| DependencySpec::parse(d))
                .collect::<FurResult<Vec<_>>>()?,
        );
        final_conflicts.insert(
            pkg.name.clone(),
            pkg.conflicts
                .iter()
                .map(|c| DependencySpec::parse(c))
                .collect::<FurResult<Vec<_>>>()?,
        );
    }

    for (name, (_, pkg)) in &incoming_by_name {
        let ver = pkg.info.parsed_version()?;
        final_versions.insert(name.clone(), ver.clone());
        register_provides(name, &ver, &pkg.info.provides, &mut final_provides)?;
        final_deps.insert(name.clone(), pkg.info.parsed_dependencies()?);
        final_conflicts.insert(name.clone(), pkg.info.parsed_conflicts()?);
    }

    // Check every conflict across the resulting package set
    for (pkg_name, confs) in &final_conflicts {
        for conf in confs {
            for (other_name, other_ver) in &final_versions {
                if other_name == pkg_name {
                    continue;
                }
                if conf.is_satisfied_by(other_name, other_ver) {
                    return Err(FurError::DependencyError(format!(
                        "conflict: '{pkg_name}' conflicts with '{other_name}' ({other_ver})"
                    )));
                }
            }
            if let Some(providers) = final_provides.get(&conf.name) {
                for (owner, pver) in providers {
                    if owner != pkg_name && conf.is_satisfied_by(&conf.name, pver) {
                        return Err(FurError::DependencyError(format!(
                            "conflict: '{pkg_name}' conflicts with virtual '{}' provided by '{owner}'",
                            conf.name
                        )));
                    }
                }
            }
        }
    }

    // Verify every dependency in final_deps is satisfied by final_versions or final_provides
    for (pkg_name, deps) in &final_deps {
        for dep in deps {
            if !is_dep_satisfied(dep, &final_versions, &final_provides) {
                return Err(FurError::DependencyError(format!(
                    "unsatisfied dependency '{}' required by '{pkg_name}'",
                    format_dep(dep)
                )));
            }
        }
    }

    // Topological sort of incoming packages (Kahn's algorithm, lexicographical tie-break)
    let mut in_degree: BTreeMap<String, usize> = BTreeMap::new();
    let mut dependents: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for name in incoming_by_name.keys() {
        in_degree.insert(name.clone(), 0);
    }

    for (name, (_, pkg)) in &incoming_by_name {
        let deps = pkg.info.parsed_dependencies()?;
        let mut seen_edges = BTreeSet::new();
        for dep in deps {
            // Find matching incoming package (direct or via provides)
            let mut dep_target: Option<String> = None;
            if incoming_by_name.contains_key(&dep.name) && dep.name != *name {
                dep_target = Some(dep.name.clone());
            } else if let Some(providers) = final_provides.get(&dep.name) {
                for (owner, pver) in providers {
                    if owner != name
                        && incoming_by_name.contains_key(owner)
                        && dep.is_satisfied_by(&dep.name, pver)
                    {
                        dep_target = Some(owner.clone());
                        break;
                    }
                }
            }
            if let Some(target) = dep_target {
                if seen_edges.insert(target.clone()) {
                    *in_degree.get_mut(name).unwrap() += 1;
                    dependents.entry(target).or_default().push(name.clone());
                }
            }
        }
    }

    let mut ready: BTreeSet<String> = in_degree
        .iter()
        .filter(|(_, deg)| **deg == 0)
        .map(|(k, _)| k.clone())
        .collect();
    let mut ordered: Vec<String> = Vec::with_capacity(incoming_by_name.len());

    while let Some(next) = ready.pop_first() {
        ordered.push(next.clone());
        if let Some(children) = dependents.get(&next) {
            for child in children {
                let d = in_degree.get_mut(child).unwrap();
                *d -= 1;
                if *d == 0 {
                    ready.insert(child.clone());
                }
            }
        }
    }

    if ordered.len() != incoming_by_name.len() {
        let cyclic: Vec<String> = in_degree
            .into_iter()
            .filter(|(_, deg)| *deg > 0)
            .map(|(k, _)| k)
            .collect();
        return Err(FurError::DependencyError(format!(
            "circular dependency among incoming packages: {}",
            cyclic.join(", ")
        )));
    }

    let mut plan = Vec::with_capacity(ordered.len());
    for name in ordered {
        let (idx, pkg) = incoming_by_name[&name];
        let old = installed_map.get(&name);
        plan.push(PlannedInstallStep {
            index: idx,
            package_name: name,
            is_upgrade: old.is_some(),
            old_version: old.map(|p| format!("{}-{}", p.version, p.release)),
            new_version: format!("{}-{}", pkg.info.version, pkg.info.release),
        });
    }
    Ok(plan)
}

/// Plan removal of `targets`, refusing if any remaining installed package depends on them.
/// Returns targets ordered so dependents are removed before their dependencies.
pub fn plan_remove(installed: &[InstalledPackage], targets: &[String]) -> FurResult<Vec<String>> {
    let mut installed_map: BTreeMap<String, &InstalledPackage> = BTreeMap::new();
    for pkg in installed {
        installed_map.insert(pkg.name.clone(), pkg);
    }

    let mut remove_set: BTreeSet<String> = BTreeSet::new();
    for t in targets {
        if !installed_map.contains_key(t) {
            return Err(FurError::PackageNotInstalled(t.clone()));
        }
        remove_set.insert(t.clone());
    }

    // Build remaining set after removing `remove_set`
    let mut remaining_versions: BTreeMap<String, FurVersion> = BTreeMap::new();
    let mut remaining_provides: BTreeMap<String, Vec<(String, FurVersion)>> = BTreeMap::new();
    for pkg in installed {
        if remove_set.contains(&pkg.name) {
            continue;
        }
        let ver = FurVersion::from_parts(&pkg.version, pkg.release)?;
        remaining_versions.insert(pkg.name.clone(), ver.clone());
        register_provides(&pkg.name, &ver, &pkg.provides, &mut remaining_provides)?;
    }

    // Check every remaining package still has all dependencies satisfied
    for pkg in installed {
        if remove_set.contains(&pkg.name) {
            continue;
        }
        for dep_raw in &pkg.dependencies {
            let dep = DependencySpec::parse(dep_raw)?;
            if !is_dep_satisfied(&dep, &remaining_versions, &remaining_provides) {
                return Err(FurError::DependencyError(format!(
                    "cannot remove '{}': required by installed package '{}' (dependency '{}')",
                    dep.name, pkg.name, dep_raw
                )));
            }
        }
    }

    // Order removals: dependents before dependencies
    let mut in_degree: BTreeMap<String, usize> = BTreeMap::new();
    let mut edges: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for name in &remove_set {
        in_degree.insert(name.clone(), 0);
    }
    for name in &remove_set {
        let pkg = installed_map[name];
        for dep_raw in &pkg.dependencies {
            let dep = DependencySpec::parse(dep_raw)?;
            if remove_set.contains(&dep.name) && dep.name != *name {
                // `name` must be removed BEFORE `dep.name`
                *in_degree.get_mut(&dep.name).unwrap() += 1;
                edges.entry(name.clone()).or_default().push(dep.name);
            }
        }
    }

    let mut ready: BTreeSet<String> = in_degree
        .iter()
        .filter(|(_, d)| **d == 0)
        .map(|(k, _)| k.clone())
        .collect();
    let mut ordered = Vec::new();
    while let Some(next) = ready.pop_first() {
        ordered.push(next.clone());
        if let Some(children) = edges.get(&next) {
            for c in children {
                let d = in_degree.get_mut(c).unwrap();
                *d -= 1;
                if *d == 0 {
                    ready.insert(c.clone());
                }
            }
        }
    }
    // In case of mutual dependency inside the removed batch, append any remainder deterministically
    for name in &remove_set {
        if !ordered.contains(name) {
            ordered.push(name.clone());
        }
    }
    Ok(ordered)
}

fn register_provides(
    owner: &str,
    owner_ver: &FurVersion,
    provides: &[String],
    out: &mut BTreeMap<String, Vec<(String, FurVersion)>>,
) -> FurResult<()> {
    for raw in provides {
        let spec = DependencySpec::parse(raw)?;
        let pver = spec
            .constraint
            .map(|c| c.version)
            .unwrap_or_else(|| owner_ver.clone());
        out.entry(spec.name)
            .or_default()
            .push((owner.to_string(), pver));
    }
    Ok(())
}

fn is_dep_satisfied(
    dep: &DependencySpec,
    versions: &BTreeMap<String, FurVersion>,
    provides: &BTreeMap<String, Vec<(String, FurVersion)>>,
) -> bool {
    if let Some(v) = versions.get(&dep.name) {
        if dep.is_satisfied_by(&dep.name, v) {
            return true;
        }
    }
    if let Some(providers) = provides.get(&dep.name) {
        for (_, pver) in providers {
            if dep.is_satisfied_by(&dep.name, pver) {
                return true;
            }
        }
    }
    false
}

fn format_dep(dep: &DependencySpec) -> String {
    match &dep.constraint {
        None => dep.name.clone(),
        Some(c) => {
            let op = match c.op {
                crate::version::VersionOp::Eq => "=",
                crate::version::VersionOp::Ne => "!=",
                crate::version::VersionOp::Lt => "<",
                crate::version::VersionOp::Le => "<=",
                crate::version::VersionOp::Gt => ">",
                crate::version::VersionOp::Ge => ">=",
            };
            format!("{} {op} {}", dep.name, c.version)
        }
    }
}
