# Changelog

## v0.1.0 — 2026-12-28

Initial release of `finaleffects`.

### Added

- Real cross-version replay of mixed final-output + function-tool responses on
  pinned `pydantic-ai-slim==1.100.0` (V1 environment) and
  `pydantic-ai-slim==2.0.0` (V2 environment), using real `Agent.run()` and
  `FunctionModel` with deterministic `ModelResponse`/`ToolCallPart` objects.
- JSONL response importer and YAML effect-policy manifest with `mandatory`
  `record` and `forbidden` `dispatch` effect rules.
- Deterministic fixture generators: 20 mixed responses (all permutations of a
  final-output call with `record`, `dispatch`, or both × 2 payload variants)
  and 8 ordinary controls.
- Exhaustive V2 strategy replay (`early`, `graceful`, `exhaustive`), verified
  configuration repairs for the 8 satisfiable single-function fixtures, and
  impossibility evidence for the 12 mixed-policy fixtures checked by an
  independently implemented exhaustive replay worker.
- Deletion-minimal witness search with real replay evidence and auditable
  exploration counts.
- Process-local audit hook proving zero external model requests and external
  effects during replay windows.
- Automated gate `experiments/check_gate.py` emitting `reports/gate.json` from
  checked-in evidence; pre-registered criteria in `GATE.md` passed
  (`gate_passed = true`, no kill criteria triggered).
- Deterministic 3-run suite report (`reports/report.json`) with one canonical
  SHA-256 hash, CLI (`finaleffects gate`), docs, and offline + live CI jobs.

### Pinned versions

- `pydantic-ai-slim==1.100.0` (V1 worker environment, Python 3.12)
- `pydantic-ai-slim==2.0.0` (project environment, Python 3.12)
- `pyyaml==6.0.3`, `pytest==8.3.5`, `ruff==0.11.10`

### Limitations

Bounded synthetic fixtures only; excludes streaming, handoffs, deferred
approvals and real external actions. See README and `docs/methodology.md`.
