# Contributing to Furrbyte Linux

Thank you for contributing to **Furrbyte Linux** (`Furrbyte/FurrbyteOS`). Please read our [Architecture Overview](docs/architecture/overview.md), [Engineering Principles](docs/architecture/overview.md#engineering-principles), and [Code of Conduct](CODE_OF_CONDUCT.md) before opening a pull request.

## Engineering Rules

1. **Correctness and reproducibility before speed or convenience.**
2. **No fabricated results or placeholders presented as complete.** Never mark skipped or unrun tests as passing. Update [`docs/development/current-status.md`](docs/development/current-status.md) truthfully when deliverables change.
3. **Architecture changes require an ADR.** Any change to fixed architectural decisions or significant subsystem design must be documented under [`docs/architecture/design-decisions/`](docs/architecture/design-decisions/README.md).
4. **Never commit build artifacts, upstream tarballs, or private keys.** Build output lives in an external workspace outside this repository.
5. **Never execute build recipes as host `root` or write to host OS paths.**
6. **LF line endings everywhere.** All `.sh`, `.py`, `.toml`, `.lock`, `.md`, and config files must use LF (`\n`).

## Workflow

1. Inspect existing architecture docs and ADRs relevant to your subsystem.
2. Branch off `main` or `develop` using `feature/<name>` or `fix/<name>`.
3. Write automated tests alongside implementation changes.
4. Run the verification checks before opening a PR:
   ```bash
   python -m pytest -v
   PYTHONPATH=build/engine python -m furrbyte_build manifest-check --print-order
   ```
5. Ensure shell scripts pass `bash -n` and contain no CRLF bytes.
6. Document any remaining limitations or unresolved questions honestly.

## Licensing Notice

Per-component licensing (Furrbyte-authored build tooling, recipes, documentation, and package metadata vs. upstream open-source licenses) is tracked as an open architectural decision in [Unresolved Question Q6](docs/architecture/unresolved-questions.md#q6-per-component-licensing-policy). Until finalized in an ADR, contributors should clarify licensing expectations with maintainers before submitting substantial new subsystems.
