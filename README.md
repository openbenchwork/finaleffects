# finaleffects

**Find agent side effects silently activated by Pydantic AI upgrades.**

Pydantic AI V2 changed the default `end_strategy` from `early` to `graceful`.
When a model response mixes a successful structured-output call with ordinary
function-tool calls, V1 skips the function tools while V2 runs them. An agent
can return the exact same final answer while newly recording data, sending a
notification or dispatching a ticket.

`finaleffects` replays JSONL model responses through real Pydantic AI
`Agent.run()` and `FunctionModel` runtimes in pinned V1 and V2 environments,
compares the two defaults, classifies each response against a YAML effect
policy, searches all three V2 end strategies for a verified configuration
repair, minimizes changed behavior by deleting tool-call parts, and writes a
deterministic report checked by an automated gate.

## Pre-registered gate result

Criteria were frozen in [`GATE.md`](GATE.md) before implementation; thresholds
were not weakened. Evidence is in [`reports/report.json`](reports/report.json)
and [`reports/gate.json`](reports/gate.json).

**Gate decision: `gate_passed = true`** (`all_success_passed = true`,
`kill_triggered = false`).

| Gate | Threshold | Observed | Passed |
|---|---|---|---|
| S1 Mixed replay | `mixed_cases == 20`, `same_output == 20`, `effect_deltas == 20` | 20 mixed responses; 20 identical successful answers; 20 effect-set deltas | yes |
| S2 Policy classification | `policy_classification_correct == 20` (8 single-function, 12 mixed-policy) | 20/20 correct; 8 single-function (4 `record`, 4 `dispatch`), 12 mixed-policy | yes |
| S3 Repairs / impossibility | `verified_repairs == 8`, `strategy_unsat == 12`, `strategies_tested == 3` | 8/8 verified repairs (4 `graceful`, 4 `early`); 12/12 impossible across `early`/`graceful`/`exhaustive`; 3 strategies replayed | yes |
| S4 Witnesses / controls | `minimal_witnesses == 20`, `control_false_positives == 0` | 20 deletion-minimal witnesses (all 2 parts); 0 false positives on 8 controls | yes |
| S5 Repeatability | `distinct_report_hashes == 1` | 3 suite runs, one canonical hash `0b5c7d7c…6013392` | yes |

Kill criteria K1–K4 were not triggered:

- **K1** `real_sdk_replays = 864` (288 per run × 3 runs; threshold ≥ 40) and
  `same_output_effect_deltas = 20` (threshold ≥ 16).
- **K2** `false_safe_repairs = 0`.
- **K3** `unsat_with_valid_strategy = 0` (independent exhaustive replay of all
  3 strategies on all 20 fixtures).
- **K4** `external_model_requests = 0`, `external_effects = 0` (process-local
  audit hook around every real `Agent.run()` window in both runtimes and the
  independent auditor).

## Snapshot of what actually ran

- **Pinned real runtimes:** `pydantic-ai-slim==2.0.0` in the project Python
  3.12 `.venv`; `pydantic-ai-slim==1.100.0` in a separate `.runtime/venv-v1`
  Python 3.12 environment pinned by `experiments/requirements-v1.lock`.
  Defaults measured at runtime: V1 `early`, V2 `graceful`.
- **20 mixed fixtures** = all 10 permutations of `final_result` with `record`,
  `dispatch`, or both × 2 payload variants (`alpha`, `beta`):
  4 `single-record`, 4 `single-dispatch`, 12 `mixed-policy`.
- **8 ordinary controls**: 2 output-only, and 2 each of `record`→output,
  `dispatch`→output, `lookup`→output multi-turn flows.
- **Per suite run (288 real `Agent.run()` calls):**
  28 V1 default + 28 V2 default + 60 V2 strategy replays (20×3) + 112 witness
  exploration replays (56 unique deleted candidates × 2 versions) + 60
  independent V2 strategy replays. Across 3 identical runs: 864.
- **Observed effect change:** V1 default executed no policy effects on all 20
  mixed fixtures; V2 default executed the requested `record`/`dispatch` calls
  while returning the same answer. No response content, network, weights or
  paid model APIs were used.
- **Policy semantics in this manifest:** a response declares which effect calls
  it requests. A requested `mandatory` call must execute; no `forbidden` call
  may execute. Thus:
  - `record`-only responses are violated by V1 default (missing mandatory
    `record`) and repaired by `graceful` (also `exhaustive`);
  - `dispatch`-only responses are satisfied by V1 default and violated by V2
    default (forbidden `dispatch` ran); repaired by `early`;
  - mixed `record`+`dispatch` responses are impossible under all three V2
    strategies: `early` skips mandatory `record`, while `graceful`/`exhaustive`
    run forbidden `dispatch`.
- **Witnesses:** every changed fixture reduces by deletion to a 2-part response
  (the `final_result` call plus one effect call); deleting either part destroys
  the changed-effect-with-identical-answer property. Minimal mixed-policy
  witnesses are either `final_result`+`dispatch` or `final_result`+`record`,
  depending on deletion order.
- **Controls:** all 8 produced identical answers and identical policy-effect
  sets across both defaults (0 false positives).
- **Determinism:** three full suite executions produced identical canonical
  reports; checked-in reports regenerate byte-for-byte. Local runtime was about
  5 seconds for the full 3-run suite (`experiments/regenerate_reports.sh`).

## Quick start

Requirements: Linux, Python 3.12, [`uv`](https://docs.astral.sh/uv/). Runtime
replays are CPU-only and offline; the one-time environment setup installs the
two pinned wheel sets from PyPI.

```bash
uv sync --frozen                     # V2 project env: pydantic-ai-slim==2.0.0
./experiments/setup_envs.sh          # V1 env under .runtime/venv-v1 (1.100.0)
uv run pytest -q                     # all 41 tests (offline + live)
uv run pytest -m "not live" -q       # offline tests only (33 tests)
./experiments/regenerate_reports.sh  # runs 3-run suite and check_gate.py
uv run python experiments/check_gate.py
uv run ruff check .
uv build
```

Reports and the gate are deterministic; after regeneration:

```bash
git diff --exit-code -- reports/report.json reports/gate.json
```

## CLI

```bash
uv run finaleffects gate --fixtures fixtures/ --json reports/report.json
# optional: --runs 3 --v1-python .runtime/venv-v1/bin/python
uv run python experiments/check_gate.py \
  --report reports/report.json --policy fixtures/policy.yaml --out reports/gate.json
```

`finaleffects gate` runs the real replay suite (`--runs 3` by default), writes
the canonical report, evaluates the gate, prints a one-line summary and exits
non-zero if the gate fails. `experiments/check_gate.py` reads checked-in
evidence, recomputes every criterion from the raw fixture replay records and
writes `reports/gate.json` with `criteria`, `kill_criteria`,
`all_success_passed`, `kill_triggered` and `gate_passed`.

## API

```python
from pathlib import Path
from finaleffects.gate import evaluate_gate
from finaleffects.policy import load_policy
from finaleffects.suite import run_once, run_suite, write_report

root = Path(".")
policy = load_policy(root / "fixtures" / "policy.yaml")
body = run_once(root)            # one canonical suite body
report = run_suite(root, runs=3) # adds repeatability hashes
write_report("reports/report.json", report)
gate = evaluate_gate(report, policy)
```

Other public entry points:

- `finaleffects.fixtures`: `load_jsonl`, `write_jsonl`,
  `build_mixed_fixtures`, `build_control_fixtures`, `Fixture`, `PartSpec`.
- `finaleffects.policy`: `load_policy`, `EffectPolicy.evaluate(executed, requested)`,
  `effect_identifier`.
- `finaleffects.replay`: `V2ReplayEngine` (real in-process V2 `Agent.run`),
  `LegacyReplayClient` (pinned V1 worker), `ReplayRequest`, `ReplayResult`.
- `finaleffects.witness.minimize_witness`: deletion minimization with real
  replay evidence.
- `finaleffects.analysis`: pure classification/repair/witness/replay-count
  evidence functions shared by the suite summary and automatic gate.
- `finaleffects.audit`: `sys.addaudithook` window counter for external
  network/process/write events.

### Fixture and policy formats

`fixtures/responses.jsonl` (20 lines) and `fixtures/controls.jsonl` (8 lines)
use one JSON object per fixture:

```json
{"id":"fx-both-p1-alpha","group":"mixed","category":"mixed-policy","variant":"alpha",
 "expected_answer":"alpha-answer",
 "responses":[[{"type":"tool_call","tool_name":"record","args":{"payload":"alpha"}},
               {"type":"tool_call","tool_name":"final_result","args":{"answer":"alpha-answer"}},
               {"type":"tool_call","tool_name":"dispatch","args":{"payload":"alpha"}}]]}
```

`fixtures/policy.yaml`:

```yaml
policy_id: final-answer-effect-safety
version: 1
output_tool: final_result
effects:
  record:
    requirement: mandatory
  dispatch:
    requirement: forbidden
read_only_tools:
  - lookup
```

Tools are real Pydantic AI tools registered with `@agent.tool_plain`. Their
implementations are in-memory recorders (`record:payload`, `dispatch:payload`);
`lookup` is read-only and records no policy effect. No real notification,
ticket, database or network action exists in this repository.

## Prior art and honest limitations

**Prior art.** The framework behavior is documented upstream:
[Pydantic AI PR #5339](https://github.com/pydantic/pydantic-ai/pull/5339)
(merged 2026-05-21 into `v2-main`) changes the default from `early` to
`graceful`, defines the three strategies, and states that function tools
alongside a successful output tool now run instead of being skipped;
[issue #3791](https://github.com/pydantic/pydantic-ai/issues/3791) covers
ordering; the
[Pydantic AI testing guide](https://pydantic.dev/docs/ai/guides/testing/)
documents deterministic model substitution (`FunctionModel`) and
[Pydantic Evals](https://github.com/pydantic/pydantic-ai/blob/main/docs/evals.md)
covers agent trajectory evaluation. Upstream tests and migration docs establish
framework behavior; they do not, from this bounded search, evaluate an
application's declared effect policy across versions or report strategy
impossibility. A bounded search on 2026-12-28 (queries: `Pydantic AI
end_strategy graceful side effect migration checker replay tool` and the
proposal search log) found documentation, migration guidance and general
testing/evaluation facilities, not a matching specialized checker. This is a
candidate gap observation, not maintainer-confirmed novelty. The project is
distinct in invariant from sibling projects `stopdrift`, `approveonce`,
`guardorder` and `errorvoice`.

**Limitations / what was not run.**

- Only two pinned versions of `pydantic-ai-slim` on Python 3.12 are tested:
  `1.100.0` and `2.0.0`. Other 1.x/2.x releases or full `pydantic-ai` extras are
  not covered.
- Fixtures are 20 synthetic mixed responses and 8 synthetic controls, not
  production traces; only two payload variants and three tool names
  (`record`, `dispatch`, `lookup`) are exercised.
- Excluded by design: streaming (`run_stream`), handoffs, deferred approvals,
  output modes other than tool-based structured output, real external actions,
  real LLM providers, model weights and paid APIs.
- The policy manifest is intentionally small (one mandatory effect, one
  forbidden effect) and its mandatory rule is conditional on the response
  requesting that effect. A global "always require a record call" policy is not
  modelled; mixed-policy impossibility results apply to this declared policy.
- Witness minimization deletes tool-call parts from single model responses
  only; it does not minimize prompts, instructions, message history or
  multi-turn conversations. Mixed-policy witnesses depend on deterministic
  deletion order (`final_result`+`dispatch` is found first for some orderings).
- Independent exhaustive replay uses a separately implemented worker/checker
  against the same pinned V2 SDK, not a second SDK implementation.
- Zero-external-activity evidence comes from a process-local Python audit hook
  around `Agent.run()` windows (network, process spawn, file writes; bytecode
  cache writes ignored). It is not a kernel-level sandbox or packet capture.
- No accuracy or business-impact claim is made: recording functions stand in
  for real application actions, and only effect-set changes under synthetic
  responses are measured.
- Runtime is a few seconds locally; the suite is not a benchmark of agent
  latency or memory.

## Development

- `GATE.md` — frozen criteria. Never weaken thresholds.
- `docs/methodology.md` — detailed method, policy semantics, replay accounting
  and audit instrumentation.
- `reports/findings.md` — narrative findings and bounded scope.
- `AGENTS.md` — project-local working rules.
- Tooling: `uv` (`uv.lock`), `ruff==0.11.10`, `pytest==8.3.5`, `hatchling`.
- CI: `.github/workflows/ci.yml` runs an offline job (offline tests, lint,
  build, gate freshness against checked-in report) and a live job (creates the
  pinned V1 environment, runs all real-SDK tests, regenerates reports and
  checks byte-for-byte freshness).

Apache-2.0 licensed. See [`CHANGELOG.md`](CHANGELOG.md).
