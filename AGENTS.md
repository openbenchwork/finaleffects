# AGENTS.md — finaleffects

Project-local rules for agents working in `~/workspaces/projects/finaleffects`.
Follow the workspace charter and global host rules first.

## What this is

`finaleffects` audits side-effect changes between pinned Pydantic AI 1.x and
2.x runtimes (`pydantic-ai-slim==1.100.0` and `pydantic-ai-slim==2.0.0`) using
real `Agent.run()` + deterministic `FunctionModel` replays, a YAML effect
policy, exhaustive V2 strategy search, deletion-minimal witnesses and an
independent exhaustive replay auditor. CPU-only, offline runtime, no model
weights, no paid APIs, no secrets, no services or listeners.

## Layout

- `GATE.md` — pre-registered criteria and kill criteria. **Do not edit
  thresholds or weaken criteria.** If a criterion is impossible, record failure
  honestly.
- `src/finaleffects/`:
  - `fixtures.py` — fixture dataclasses, JSONL importer, deterministic
    permutation/control generators.
  - `policy.py` — YAML manifest loader and pure effect-policy evaluator.
  - `replay.py` — real V2 `Agent.run()` engine and V1 worker client.
  - `legacy_worker.py` — standalone V1 worker (stdlib + `pydantic_ai` only; it
    runs under `.runtime/venv-v1/bin/python` without installing this package).
  - `independent_audit_worker.py` — separately implemented V2 exhaustive
    strategy replay/policy auditor.
  - `witness.py` — deletion-minimal witness search.
  - `analysis.py` — pure evidence analysis shared by suite summary and gate.
  - `audit.py` — `sys.addaudithook` external-activity window counter.
  - `suite.py` — 3-run suite, repeatability hashing, report writing.
  - `gate.py` — recomputes gate criteria from checked-in report evidence.
  - `cli.py` — `finaleffects gate` CLI.
- `experiments/` — `check_gate.py`, `regenerate_reports.sh`,
  `setup_envs.sh`, `requirements-v1.lock`, `generate_fixtures.py`.
- `fixtures/` — checked-in `responses.jsonl` (20 mixed), `controls.jsonl`
  (8 controls), `policy.yaml`.
- `tests/` — offline (`not live`) and live (`live` marker) pytest suites.
- `reports/` — checked-in deterministic evidence: `report.json`, `gate.json`,
  `findings.md`.
- `.runtime/` — ignored scratch space; contains the V1 venv. Never commit
  artifacts from it.

## Commands

```bash
uv sync --frozen
./experiments/setup_envs.sh
uv run pytest -q
uv run pytest -m "not live" -q
uv run finaleffects gate --fixtures fixtures/ --json reports/report.json
uv run python experiments/check_gate.py
uv run ruff check .
uv build
```

Regenerate reports deterministically and prove no diff:

```bash
./experiments/regenerate_reports.sh
git diff --exit-code -- reports/report.json reports/gate.json
```

## Rules for changes

- Never mock Pydantic AI execution in the suite or replay modules; both
  versions must run real `Agent.run()` with deterministic `ModelResponse`
  objects through `FunctionModel`. Never replace the V1 worker with a fake.
- Keep the V1 environment pinned by `experiments/requirements-v1.lock` and the
  V2 environment pinned by `uv.lock`; record exact versions in the report.
- Keep report output deterministic: no timestamps, durations, random ids,
  machine paths or nondeterministic effect ordering in `report.json` /
  `gate.json`.
- `experiments/check_gate.py` must recompute criteria from detailed report
  evidence, not from the human summary or hardcoded expected outcomes.
- Keep `GATE.md` thresholds frozen. Changes that fail the gate must not be
  papered over.
- Do not add network calls, model weights, paid APIs, secrets, services or
  listeners to runtime or tests.
- New tests should stay offline unless marked `live`; live tests require
  `.runtime/venv-v1` and must pass with zero skips in CI.
- The public release is `openbenchwork/finaleffects` at `v0.1.0`; do not create
  new tags or releases without re-running the gate and CI.
