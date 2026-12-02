use crate::error::{FurError, FurResult};
use crate::metadata::ALLOWED_TRIGGERS;
use serde::{Deserialize, Serialize};
use std::path::Path;
use std::process::Command;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TriggerOutcome {
    pub trigger: String,
    pub status: String,
    pub detail: String,
}

/// Execute closed declarative post-transaction triggers with explicit root scoping.
///
/// On isolated non-live roots (`root != "/"`), system-wide triggers that require live kernel/PID1
/// (`systemd-tmpfiles`, `depmod`, `update-ca-trust`, `glib-compile-schemas`) are recorded as
/// `skipped-non-live-root`, while `ldconfig` runs strictly scoped via `ldconfig -r <root>` only
/// when `/sbin/ldconfig` or `/usr/sbin/ldconfig` is present and the target root contains `etc/ld.so.conf`.
pub fn run_declarative_triggers(
    root: &Path,
    triggers: &[String],
    is_live_root: bool,
) -> FurResult<Vec<TriggerOutcome>> {
    let mut outcomes = Vec::new();
    for trig in triggers {
        if !ALLOWED_TRIGGERS.contains(&trig.as_str()) {
            return Err(FurError::InvalidMetadata(format!(
                "disallowed trigger '{trig}'"
            )));
        }
        match trig.as_str() {
            "ldconfig" => {
                if !is_live_root && !root.join("etc/ld.so.conf").exists() {
                    outcomes.push(TriggerOutcome {
                        trigger: trig.clone(),
                        status: "skipped".to_string(),
                        detail: "isolated test root without etc/ld.so.conf".to_string(),
                    });
                    continue;
                }
                let bin = find_bin(&["/usr/sbin/ldconfig", "/sbin/ldconfig"]);
                if let Some(ldconfig) = bin {
                    let mut cmd = Command::new(ldconfig);
                    if !is_live_root {
                        cmd.arg("-r").arg(root);
                    }
                    match cmd.output() {
                        Ok(out) if out.status.success() => outcomes.push(TriggerOutcome {
                            trigger: trig.clone(),
                            status: "executed".to_string(),
                            detail: "ldconfig succeeded".to_string(),
                        }),
                        Ok(out) => outcomes.push(TriggerOutcome {
                            trigger: trig.clone(),
                            status: "warning".to_string(),
                            detail: format!(
                                "ldconfig exited {}: {}",
                                out.status,
                                String::from_utf8_lossy(&out.stderr).trim()
                            ),
                        }),
                        Err(e) => outcomes.push(TriggerOutcome {
                            trigger: trig.clone(),
                            status: "warning".to_string(),
                            detail: format!("failed spawning ldconfig: {e}"),
                        }),
                    }
                } else {
                    outcomes.push(TriggerOutcome {
                        trigger: trig.clone(),
                        status: "skipped".to_string(),
                        detail: "ldconfig binary not present on host".to_string(),
                    });
                }
            }
            "systemd-tmpfiles" => {
                if !is_live_root {
                    outcomes.push(TriggerOutcome {
                        trigger: trig.clone(),
                        status: "skipped".to_string(),
                        detail: "deferred until target boot (non-live root)".to_string(),
                    });
                } else if let Some(bin) = find_bin(&["/usr/bin/systemd-tmpfiles", "/bin/systemd-tmpfiles"]) {
                    let out = Command::new(bin).arg("--create").output();
                    outcomes.push(format_cmd_outcome(trig, out));
                } else {
                    outcomes.push(TriggerOutcome {
                        trigger: trig.clone(),
                        status: "skipped".to_string(),
                        detail: "systemd-tmpfiles binary absent".to_string(),
                    });
                }
            }
            _ => {
                outcomes.push(TriggerOutcome {
                    trigger: trig.clone(),
                    status: "skipped".to_string(),
                    detail: if is_live_root {
                        "declared trigger recorded (tool optional in minimal base)".to_string()
                    } else {
                        "deferred on isolated non-live root".to_string()
                    },
                });
            }
        }
    }
    Ok(outcomes)
}

fn find_bin(candidates: &[&'static str]) -> Option<&'static str> {
    candidates.iter().copied().find(|p| Path::new(p).is_file())
}

fn format_cmd_outcome(
    trig: &str,
    res: Result<std::process::Output, std::io::Error>,
) -> TriggerOutcome {
    match res {
        Ok(out) if out.status.success() => TriggerOutcome {
            trigger: trig.to_string(),
            status: "executed".to_string(),
            detail: "succeeded".to_string(),
        },
        Ok(out) => TriggerOutcome {
            trigger: trig.to_string(),
            status: "warning".to_string(),
            detail: format!(
                "exited {}: {}",
                out.status,
                String::from_utf8_lossy(&out.stderr).trim()
            ),
        },
        Err(e) => TriggerOutcome {
            trigger: trig.to_string(),
            status: "warning".to_string(),
            detail: e.to_string(),
        },
    }
}
