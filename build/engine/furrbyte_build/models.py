"""Structured data models for furrbyte_build reports and manifests."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class CheckStatus(str, Enum):
    """Outcome status for host, workspace, and verification checks."""

    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    SKIP = "SKIP"


def _serialize(obj: Any) -> Any:
    """Convert dataclasses and enums recursively into JSON-serializable values."""
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, list):
        return [_serialize(item) for item in obj]
    if isinstance(obj, dict):
        return {str(k): _serialize(v) for k, v in obj.items()}
    return obj


@dataclass(slots=True)
class CheckResult:
    """Single validation check output."""

    id: str
    status: CheckStatus
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class HostReport:
    """Aggregated host build readiness report."""

    host_os: str
    architecture: str
    kernel_version: str
    uid: int | None
    passed: bool
    checks: list[CheckResult]
    summary: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class SourceEntry:
    """Single upstream source declaration parsed from sources.lock."""

    id: str
    name: str
    version: str
    filename: str
    urls: list[str]
    license: str
    verification_status: str
    sha256: str
    signature_type: str
    signature_url: str
    notes: str = ""
    provenance_method: str = ""
    provenance_reference: str = ""
    gpg_fingerprint: str = ""
    provenance_verified_at: str = ""
    allow_expired_key: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class BuildStep:
    """Single M1 build DAG node parsed from m1-build-plan.toml."""

    id: str
    stage: str
    order_hint: int
    sources: list[str]
    depends_on: list[str]
    target: str
    recipe_status: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class ManifestReport:
    """Validation and topological build order report for M1 manifests."""

    valid: bool
    errors: list[str]
    warnings: list[str]
    total_sources: int
    pinned_sources: int
    pending_pin_sources: int
    total_steps: int
    stages: list[str]
    build_order: list[str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class ArtifactVerification:
    """Verification result for one source artifact."""

    id: str
    filename: str
    status: CheckStatus
    reason: str
    expected_sha256: str = ""
    actual_sha256: str = ""
    signature_status: str = "not-checked"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class VerificationReport:
    """Aggregated fail-closed source verification report."""

    passed: bool
    sources_dir: str
    verify_signatures: bool
    total: int
    passed_count: int
    failed_count: int
    results: list[ArtifactVerification]
    manifest_errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class WorkspaceValidationResult:
    """Outcome of external build workspace safety validation and initialization."""

    valid: bool
    workspace_path: str
    repo_root: str
    errors: list[str]
    warnings: list[str]
    free_bytes: int | None = None
    initialized: bool = False
    manifest_path: str | None = None
    env_profile: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class FetchItem:
    """Download outcome for one upstream artifact or signature."""

    id: str
    filename: str
    url: str
    status: CheckStatus
    message: str
    bytes_written: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class FetchReport:
    """Aggregated HTTPS fetch report for upstream sources."""

    passed: bool
    sources_dir: str
    total: int
    succeeded_count: int
    failed_count: int
    items: list[FetchItem]

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class StepPhaseResult:
    """Outcome of a single phase within a build step."""

    phase: str
    status: CheckStatus
    returncode: int
    duration_seconds: float
    log_path: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class StepBuildResult:
    """Outcome of executing or reusing one M1 build step."""

    step_id: str
    status: str  # "built" | "skipped" | "failed"
    input_fingerprint: str
    recipe_path: str
    recipe_sha256: str
    sources: dict[str, dict[str, str]]
    phases: list[StepPhaseResult] = field(default_factory=list)
    message: str = ""
    build_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class ToolchainBuildReport:
    """Aggregated execution report for M1.2 cross-toolchain build."""

    passed: bool
    stage: str
    workspace: str
    lfs_root: str
    tools_root: str
    target_triplet: str
    jobs: int
    manifest_path: str
    steps: list[StepBuildResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))


@dataclass(slots=True)
class ToolchainVerifyReport:
    """Aggregated verification report for built M1.2 cross-toolchain."""

    passed: bool
    workspace: str
    lfs_root: str
    tools_root: str
    target_triplet: str
    checks: list[CheckResult] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    artifacts: dict[str, dict[str, Any]] = field(default_factory=dict)
    host_tool_deps: list[str] = field(default_factory=list)
    log_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dictionary."""
        return _serialize(asdict(self))
