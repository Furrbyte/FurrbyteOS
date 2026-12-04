"""TOML manifest parsing, schema validation, and deterministic DAG ordering."""

from __future__ import annotations

import heapq
import re
import tomllib
from pathlib import Path

from furrbyte_build.models import BuildStep, ManifestReport, SourceEntry

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_FINGERPRINT_RE = re.compile(r"^[0-9A-F]{40}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VALID_VERIFICATION_STATUSES = {"pinned", "pending-pin"}
_VALID_SIGNATURE_TYPES = {"gpg-detached", "gpg-tar-sign", "none"}
_VALID_PROVENANCE_METHODS = {
    "gpg-detached",
    "gpg-tar-sign",
    "pypi-api-sha256",
    "cpan-sha256",
    "upstream-cross-verified",
    "manual-diff-audit",
}


def load_sources_lock(path: Path) -> tuple[int | None, list[SourceEntry]]:
    """Parse `sources.lock` TOML and return `(schema_version, entries)`."""
    with open(path, "rb") as fh:
        data = tomllib.load(fh)

    schema_version = data.get("schema_version")
    raw_sources = data.get("sources", [])
    if not isinstance(raw_sources, list):
        raise ValueError("Expected 'sources' array of tables in sources.lock")

    entries: list[SourceEntry] = []
    for item in raw_sources:
        entries.append(
            SourceEntry(
                id=str(item.get("id", "")),
                name=str(item.get("name", "")),
                version=str(item.get("version", "")),
                filename=str(item.get("filename", "")),
                urls=[str(u) for u in item.get("urls", [])],
                license=str(item.get("license", "")),
                verification_status=str(item.get("verification_status", "")),
                sha256=str(item.get("sha256", "")),
                signature_type=str(item.get("signature_type", "")),
                signature_url=str(item.get("signature_url", "")),
                notes=str(item.get("notes", "")),
                provenance_method=str(item.get("provenance_method", "")),
                provenance_reference=str(item.get("provenance_reference", "")),
                gpg_fingerprint=str(item.get("gpg_fingerprint", "")),
                provenance_verified_at=str(item.get("provenance_verified_at", "")),
                allow_expired_key=bool(item.get("allow_expired_key", False)),
            )
        )
    return schema_version, entries


def load_build_plan(path: Path) -> tuple[int | None, list[str], list[BuildStep]]:
    """Parse `m1-build-plan.toml` and return `(schema_version, stages, steps)`."""
    with open(path, "rb") as fh:
        data = tomllib.load(fh)

    schema_version = data.get("schema_version")
    stages = [str(s) for s in data.get("stages", [])]
    raw_steps = data.get("steps", [])
    if not isinstance(raw_steps, list):
        raise ValueError("Expected 'steps' array of tables in m1-build-plan.toml")

    steps: list[BuildStep] = []
    for item in raw_steps:
        steps.append(
            BuildStep(
                id=str(item.get("id", "")),
                stage=str(item.get("stage", "")),
                order_hint=int(item.get("order_hint", 0)),
                sources=[str(s) for s in item.get("sources", [])],
                depends_on=[str(d) for d in item.get("depends_on", [])],
                target=str(item.get("target", "")),
                recipe_status=str(item.get("recipe_status", "")),
                description=str(item.get("description", "")),
            )
        )
    return schema_version, stages, steps


def validate_manifests(sources_path: Path, plan_path: Path | None) -> ManifestReport:
    """Validate `sources.lock`, `m1-build-plan.toml`, references, stage monotonicity, and acyclicity."""
    errors: list[str] = []
    warnings: list[str] = []

    try:
        src_schema, sources = load_sources_lock(sources_path)
    except (OSError, tomllib.TOMLDecodeError, ValueError, TypeError) as exc:
        return ManifestReport(
            valid=False,
            errors=[f"Failed to load sources manifest {sources_path}: {exc}"],
            warnings=[],
            total_sources=0,
            pinned_sources=0,
            pending_pin_sources=0,
            total_steps=0,
            stages=[],
            build_order=[],
        )

    try:
        plan_schema, stages, steps = load_build_plan(plan_path) if plan_path is not None else (1, [], [])
    except (OSError, tomllib.TOMLDecodeError, ValueError, TypeError) as exc:
        return ManifestReport(
            valid=False,
            errors=[f"Failed to load build plan {plan_path}: {exc}"],
            warnings=[],
            total_sources=len(sources),
            pinned_sources=0,
            pending_pin_sources=0,
            total_steps=0,
            stages=[],
            build_order=[],
        )

    if src_schema != 1:
        errors.append(f"Unsupported sources.lock schema_version={src_schema!r} (expected 1).")
    if plan_schema != 1:
        errors.append(f"Unsupported m1-build-plan.toml schema_version={plan_schema!r} (expected 1).")
    if plan_path is not None and not stages:
        errors.append("Build plan must define a non-empty 'stages' list.")

    seen_source_ids: set[str] = set()
    seen_filenames: set[str] = set()
    pinned_count = 0
    pending_count = 0

    for idx, src in enumerate(sources):
        prefix = f"sources[{idx}] ({src.id or '<missing-id>'})"
        if not src.id:
            errors.append(f"{prefix}: missing non-empty 'id'.")
        elif src.id in seen_source_ids:
            errors.append(f"{prefix}: duplicate source id '{src.id}'.")
        else:
            seen_source_ids.add(src.id)

        if not src.name:
            errors.append(f"{prefix}: missing 'name'.")
        if not src.version:
            errors.append(f"{prefix}: missing 'version'.")
        if not src.license:
            errors.append(f"{prefix}: missing SPDX 'license'.")

        if not src.filename:
            errors.append(f"{prefix}: missing 'filename'.")
        elif "/" in src.filename or "\\" in src.filename or ".." in src.filename:
            errors.append(f"{prefix}: filename '{src.filename}' must be a basename without path separators or '..'.")
        elif src.filename in seen_filenames:
            errors.append(f"{prefix}: duplicate filename '{src.filename}'.")
        else:
            seen_filenames.add(src.filename)

        if not src.urls:
            errors.append(f"{prefix}: 'urls' must contain at least one HTTPS URL.")
        else:
            for url in src.urls:
                if not url.startswith("https://"):
                    errors.append(f"{prefix}: insecure or invalid URL '{url}' (HTTPS required).")

        if src.verification_status not in _VALID_VERIFICATION_STATUSES:
            errors.append(
                f"{prefix}: invalid verification_status '{src.verification_status}' "
                f"(expected one of {sorted(_VALID_VERIFICATION_STATUSES)})."
            )
        elif src.verification_status == "pinned":
            pinned_count += 1
            if not _SHA256_RE.match(src.sha256):
                errors.append(
                    f"{prefix}: verification_status='pinned' requires 64 lowercase hex sha256."
                )
            if src.provenance_method not in _VALID_PROVENANCE_METHODS:
                errors.append(
                    f"{prefix}: verification_status='pinned' requires valid provenance_method "
                    f"(one of {sorted(_VALID_PROVENANCE_METHODS)})."
                )
            if not src.provenance_reference.strip():
                errors.append(
                    f"{prefix}: verification_status='pinned' requires non-empty provenance_reference."
                )
            if not _DATE_RE.match(src.provenance_verified_at):
                errors.append(
                    f"{prefix}: verification_status='pinned' requires provenance_verified_at in YYYY-MM-DD format."
                )
            if src.signature_type != "none" and not _FINGERPRINT_RE.match(src.gpg_fingerprint):
                errors.append(
                    f"{prefix}: signed pinned source requires 40-char uppercase hex gpg_fingerprint."
                )
        else:
            pending_count += 1
            if src.sha256 != "":
                errors.append(
                    f"{prefix}: verification_status='pending-pin' must have empty sha256 (got {src.sha256!r})."
                )

        if src.signature_type not in _VALID_SIGNATURE_TYPES:
            errors.append(
                f"{prefix}: invalid signature_type '{src.signature_type}' "
                f"(expected one of {sorted(_VALID_SIGNATURE_TYPES)})."
            )
        elif src.signature_type != "none":
            if not src.signature_url.startswith("https://"):
                errors.append(
                    f"{prefix}: signature_type='{src.signature_type}' requires an https:// signature_url."
                )
        elif src.signature_url:
            errors.append(f"{prefix}: signature_url must be empty when signature_type='none'.")

        if src.allow_expired_key and src.signature_type == "none":
            errors.append(
                f"{prefix}: allow_expired_key=true is not permitted when signature_type='none'."
            )

    if pending_count > 0:
        warnings.append(
            f"{pending_count}/{len(sources)} source entries have verification_status='pending-pin'."
        )

    stage_index = {name: i for i, name in enumerate(stages)}
    step_map: dict[str, BuildStep] = {}
    used_sources: set[str] = set()

    for idx, step in enumerate(steps):
        prefix = f"steps[{idx}] ({step.id or '<missing-id>'})"
        if not step.id:
            errors.append(f"{prefix}: missing non-empty 'id'.")
            continue
        if step.id in step_map:
            errors.append(f"{prefix}: duplicate step id '{step.id}'.")
            continue
        step_map[step.id] = step

        if step.stage not in stage_index:
            errors.append(f"{prefix}: unknown stage '{step.stage}'.")

        for src_id in step.sources:
            if src_id not in seen_source_ids:
                errors.append(f"{prefix}: references unknown source id '{src_id}'.")
            else:
                used_sources.add(src_id)

    unused_sources = sorted(seen_source_ids - used_sources)
    if plan_path is not None and unused_sources:
        errors.append(
            f"Orphan source(s) in sources.lock not referenced by any build step: {', '.join(unused_sources)}"
        )

    # Validate dependency links and stage monotonicity.
    indegree: dict[str, int] = {sid: 0 for sid in step_map}
    dependents: dict[str, list[str]] = {sid: [] for sid in step_map}

    for step_id, step in step_map.items():
        for dep_id in step.depends_on:
            if dep_id == step_id:
                errors.append(f"Step '{step_id}' cannot depend on itself.")
                continue
            if dep_id not in step_map:
                errors.append(f"Step '{step_id}' depends on unknown step '{dep_id}'.")
                continue
            dep_step = step_map[dep_id]
            if step.stage in stage_index and dep_step.stage in stage_index:
                if stage_index[dep_step.stage] > stage_index[step.stage]:
                    errors.append(
                        f"Stage ordering violation: step '{step_id}' (stage '{step.stage}') "
                        f"depends on later-stage step '{dep_id}' (stage '{dep_step.stage}')."
                    )
            indegree[step_id] += 1
            dependents[dep_id].append(step_id)

    # Deterministic topological sort via Kahn's algorithm with min-heap on (stage_idx, order_hint, id).
    heap: list[tuple[int, int, str]] = []
    for step_id, deg in indegree.items():
        if deg == 0:
            st = step_map[step_id]
            heapq.heappush(heap, (stage_index.get(st.stage, 999), st.order_hint, step_id))

    build_order: list[str] = []
    while heap:
        _, _, current_id = heapq.heappop(heap)
        build_order.append(current_id)
        for next_id in dependents[current_id]:
            indegree[next_id] -= 1
            if indegree[next_id] == 0:
                nxt = step_map[next_id]
                heapq.heappush(heap, (stage_index.get(nxt.stage, 999), nxt.order_hint, next_id))

    if len(build_order) != len(step_map):
        cycle_nodes = sorted(sid for sid, deg in indegree.items() if deg > 0)
        errors.append(f"Dependency cycle detected involving steps: {', '.join(cycle_nodes)}")
        build_order = []

    return ManifestReport(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        total_sources=len(sources),
        pinned_sources=pinned_count,
        pending_pin_sources=pending_count,
        total_steps=len(steps),
        stages=stages,
        build_order=build_order,
    )
