# Methodology

This document describes exactly what `finaleffects` replays, classifies,
minimizes and audits, and how `experiments/check_gate.py` recomputes every
pre-registered criterion from checked-in evidence.

## 1. Pinned runtimes and offline boundary

Two separate Python 3.12 virtual environments are used:

| Runtime | Location | Pinned package | Purpose |
|---|---|---|---|
| V1 | `.runtime/venv-v1` (ignored, created by `experiments/setup_envs.sh`) | `pydantic-ai-slim==1.100.0` plus exact transitive pins in `experiments/requirements-v1.lock` | real V1 `Agent.run()` replays |
| V2 | project `.venv` (created by `uv sync --frozen` from `uv.lock`) | `pydantic-ai-slim==2.0.0` | real V2 `Agent.run()` replays, suite, gate, CLI |

The V1 environment runs `src/finaleffects/legacy_worker.py` directly with
`.runtime/venv-v1/bin/python`. That worker imports only the standard library,
`pydantic` and `pydantic_ai`, and communicates with the suite through
newline-delimited JSON on stdin/stdout. The V2 engine imports
`pydantic_ai.Agent`, `FunctionModel`, `UsageLimits`, `ModelResponse` and
`ToolCallPart` directly. Both environments are installed from PyPI during
setup; replay execution makes no model/network requests, loads no weights and
uses no secrets or paid APIs. The installed versions are reported from runtime
introspection in `report.json` (`versions`), not hardcoded into results.

## 2. Real SDK execution, not mocked agents

Every replay constructs a fresh `Agent(FunctionModel(respond), output_type=FinalAnswer, ...)`:

- `FinalAnswer` is a Pydantic model with one `answer: str` field, so Pydantic AI
  advertises a structured output tool named `final_result`.
- `respond(messages, info)` returns a deterministic `ModelResponse` whose parts
  are `ToolCallPart(tool_name=..., args=..., tool_call_id=...)` with
  deterministic ids `call-{response_index}-{part_index}`. For multi-turn control
  fixtures, successive model requests return successive fixture responses; if
  the model is called beyond the fixture, the last response repeats.
- Tools are registered with `@agent.tool_plain`:
  - `record(payload: str) -> str` appends `record:{payload}` to an in-memory
    effect list and returns `recorded:{payload}`.
  - `dispatch(payload: str) -> str` appends `dispatch:{payload}` and returns
    `dispatched:{payload}`.
  - `lookup(key: str) -> str` returns `looked-up:{key}` and records no policy
    effect (read-only control tool).
- `Agent.run("go", usage_limits=UsageLimits(request_limit=max(2, len(responses)+1)))`
  is executed on a private asyncio event loop. A response without a valid
  output tool call repeats and hits the request limit (`UsageLimitExceeded`),
  which is recorded as `success: false` with the deterministic exception class
  name. This matters for witness deletion tests that remove the final-output
  call.
- When `end_strategy` is omitted from `Agent(...)`, the installed runtime's
  default is used (measured: V1 `early`, V2 `graceful`). Explicit strategy
  replays pass `end_strategy` only for V2 (`early`, `graceful`, `exhaustive`).
  The defaults are also read from `inspect.signature(Agent.__init__)` and
  recorded in `versions`.

The effect list returned in a result is sorted for canonical reporting.
`effects` therefore represents the observed effect multiset in deterministic
order; policy and delta checks compare sets.

## 3. Fixtures and policy manifest

`experiments/generate_fixtures.py` deterministically writes:

- `fixtures/responses.jsonl` — 20 mixed fixtures: for each payload variant
  (`alpha` with answer `alpha-answer`, `beta` with `beta-answer`), all
  permutations of a final-output call with:
  - `record` only (2 permutations) → `single-record`,
  - `dispatch` only (2 permutations) → `single-dispatch`,
  - `record` and `dispatch` (6 permutations) → `mixed-policy`.

  Total: (2 + 2 + 6) × 2 = 20. Every response contains exactly one
  `final_result` call. 8 fixtures are single-function (4 `record`, 4
  `dispatch`) and 12 are mixed-policy, matching the pre-registered wording.
- `fixtures/controls.jsonl` — 8 ordinary controls:
  - 2 output-only responses;
  - 2 `record`-then-output multi-turn responses;
  - 2 `dispatch`-then-output multi-turn responses;
  - 2 `lookup`-then-output multi-turn responses.

`fixtures/policy.yaml` declares the effect policy manifest:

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

**Policy semantics.** A response declares the effect calls it requested
(its `record`/`dispatch` tool calls). The policy is evaluated against a replay's
executed effect list as follows:

- every requested call whose tool is `mandatory` must appear in executed
  effects (identity includes payload, e.g. `record:alpha`); otherwise failure
  `missing_mandatory:<effect>`;
- every executed effect whose tool is `forbidden` is a failure
  `forbidden_executed:<effect>`;
- a mandatory tool that the response never requested imposes no requirement on
  that response.

The conditional mandatory rule is required by the proposal's fixture design:
dispatch-only responses contain no `record` call to execute, yet the proposal
requires all eight single-function cases (four `record`-only and four
`dispatch`-only) to be satisfiable. Under this semantics exactly those eight are
satisfiable and all twelve mixed-policy cases are conflicting across all three
strategies.

## 4. Replay matrix and independent audit

For one canonical suite run (`finaleffects.suite.run_once`):

1. **Defaults:** replay all 28 fixtures (20 mixed + 8 controls) under V1 with
   `end_strategy` omitted (28 replays) and under V2 with `end_strategy` omitted
   (28 replays).
2. **V2 strategies:** replay all 20 mixed fixtures under explicit V2 `early`,
   `graceful` and `exhaustive` (60 replays).
3. **Witness search:** for every mixed fixture, run greedy single-part deletion
   using real V1-default and V2-default replays for each unique non-full
   candidate response not already replayed (112 replays for the checked-in
   fixtures: 56 unique candidates × 2 versions). Full-response results are
   reused from the default replays.
4. **Independent exhaustive audit:** a separate subprocess
   (`src/finaleffects/independent_audit_worker.py`, run with the project V2
   Python) implements its own Agent/FunctionModel replay loop, policy check and
   audit hook. It replays all 20 mixed fixtures × all 3 strategies = 60 real
   replays and returns its own effects, outputs and audit counts.

Total real `Agent.run()` calls per canonical run: 28 + 28 + 60 + 112 + 60 = **288**.
The suite repeats the whole canonical run 3 times, so total observed replays
are **864**. The report stores each fixture's replay results and witness
exploration candidates; `analysis.per_run_replay_count` derives 288 from that
evidence (not from the ledger alone), and `analysis.replay_counts` records the
phase ledger for transparency. `check_gate.py` multiplies by the repeatability
run count.

### Independent audit

The independent worker shares no replay or policy-evaluation code with the
suite. It receives the fixture responses and manifest over stdin, builds fresh
`Agent` instances with explicit `end_strategy` for each strategy, computes its
own requested/executed policy verdicts (`satisfaction` in its output), and
returns observed effects/outputs. The report stores those independent results
alongside suite results for every fixture/strategy. Gate computations use both
sets independently.

## 5. Policy classification (S2)

Two pure classifications are compared for each mixed fixture:

- **Reference oracle** (`analysis.expected_classification`), computed only from
  the fixture responses and manifest. Successful single-response outputs use
  reference effect semantics: V1 default (`early`) executes no function tools
  alongside a successful output (`[]`); V2 default (`graceful`) executes all
  policy tool calls in the response; explicit `early` executes `[]`, while
  `graceful` and `exhaustive` execute all requested policy effects. Policy is
  evaluated on those reference effect sets with the requested calls. This gives
  `policy_class` (`single-function` vs `mixed-policy`), V1/V2 default verdicts,
  per-strategy verdicts and satisfiability.
- **Observed classification** (`analysis.actual_classification`), computed only
  from real replay result effects: observed policy effect tools across all
  replay results determine the class; each result must have `success == true`,
  output equal to the fixture's final answer, and satisfy the policy with the
  declared requested calls.

`policy_classification_correct` counts fixtures where the full classification
dicts are equal. Observed: 20/20 correct, 8 single-function (4 record-only, 4
dispatch-only) and 12 mixed-policy.

## 6. Repairs and impossibility (S3)

For each mixed fixture, both suite and independent strategy results are tested
with `result_policy_satisfied` (successful run, expected answer, policy
satisfied with requested effects). The suite claims a repair strategy as the
first satisfying strategy in the fixed order `early`, `graceful`, `exhaustive`
(or `null` if none).

- **Verified repair:** the claimed strategy is satisfying in the suite's V2
  replay and in the independent exhaustive replay. Observed: 8 verified repairs
  (4 record-only via `graceful`; 4 dispatch-only via `early`). (`exhaustive`
  also satisfies record-only fixtures but `graceful` is selected first.)
- **False safe repair (kill K2):** any claimed repair that fails policy or
  answer checks in either replay source. Observed: 0.
- **Strategy unsatisfiable:** fixture claims no repair and all three supported
  strategies are present and unsatisfying in both suite and independent
  replays. Observed: 12 mixed-policy fixtures.
- **Unsat with valid strategy (kill K3):** any fixture claiming no repair for
  which the independent exhaustive replay finds a satisfying strategy.
  Observed: 0.
- **Strategies tested:** number of supported strategies replayed for every
  mixed fixture in both suite and independent replay. Observed: 3.

## 7. Deletion-minimal witnesses (S4)

A candidate response has the changed property when, replayed under both
defaults, both runs succeed with the fixture's expected answer, the two outputs
are identical, and the two effect sets differ. The full fixture response has
this property for all 20 mixed fixtures.

`witness.minimize_witness` greedily deletes one part at a time while the
property still holds, using cached real V1/V2 replays for each unique
candidate. It then replays every single-part deletion of the final witness and
records the results. A witness is counted as deletion-minimal only if:

- its parts are an order-preserving subsequence (deletion-only) of the original
  response parts;
- the witness itself has the changed property on real replays;
- there is one deletion record for every part index, its `remaining_parts`
  equals the witness with that index removed, and none of those deletions has
  the changed property.

The report stores `parts`, `v1`, `v2`, all `deletions`, and every unique
non-full explored candidate (`explored`) so replay counts are auditable. All 20
witnesses reduce to two parts (the `final_result` call plus one effect call).
For single-function fixtures the original two-part response is already
minimal. For mixed-policy three-part responses, deletion order determines
whether the remaining witness is `final_result`+`dispatch` or
`final_result`+`record`.

Controls are checked with the same answer/effect-set criteria: a control is a
false positive if either default fails, outputs differ from the expected answer
or from each other, or policy-effect sets differ. Observed: 0 false positives
across 8 controls.

## 8. External-request / external-effect audit (K4)

`finaleffects.audit` installs a process-local `sys.addaudithook` and counts
events only while an `AuditWindow` is active. In the V2 engine the window wraps
`await agent.run(...)`; the V1 worker and independent audit worker install their
own equivalent hooks around their real `Agent.run()` calls. Counted events:

- **network** (`network_events` → `external_model_requests`):
  `socket.connect`, `socket.connect_ex`, `socket.sendto`, `socket.sendmsg`,
  `socket.getaddrinfo`, `socket.gethostbyname`, `http.client.connect`,
  `urllib.Request`, `ftplib.connect`;
- **process** and **file write** (`process_events` + `write_events` →
  `external_effects`): subprocess/exec/`os.system` events, write-mode `open`,
  and filesystem mutation audit events. Python bytecode cache writes
  (`__pycache__`, `.pyc`) and `/dev/null` are ignored.

Tool implementations only append strings to an in-memory list. Harness
subprocess launches (V1 worker, independent audit worker) happen outside audit
windows. Audit counts are summed per canonical run in `report.json` and
multiplied by the repeatability run count in the gate. Observed all zeros. This
is process-level evidence, not a kernel sandbox or traffic capture.

## 9. Determinism and canonical report (S5)

The report body excludes timestamps, durations, absolute paths, random ids and
wall-clock data. Effect lists are sorted; fixture order is fixed; strategy order
is `("early", "graceful", "exhaustive")`. Canonical JSON is
`json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`
encoded as UTF-8, hashed with SHA-256.

`run_suite(root, runs=3)` executes `run_once` three times, hashes each body, and
stores the hashes and `distinct_report_hashes` under `repeatability`. The
checked-in report body is the first run; the canonical hash is recomputed by
the gate over the report body with `repeatability` removed. Observed: three
identical hashes `0b5c7d7cf87722540355accfbf1bc45dc27b5e19e56833d4b1e46d8ef6013392`.

## 10. Automated gate and checked-in evidence

`experiments/check_gate.py` loads `reports/report.json` and
`fixtures/policy.yaml`, calls `finaleffects.gate.evaluate_gate`, writes
`reports/gate.json`, prints it, and exits non-zero if `gate_passed` is false.
`evaluate_gate` recomputes all observations from the detailed fixture evidence
(raw replay results, witness deletions/explored candidates, independent replay
results, audit counters, repeatability hashes); it does not trust the
`summary` block. Its output contains:

- `criteria`: five `{id, description, threshold, observed, passed}` records;
- `kill_criteria`: four `{id, description, observed, triggered}` records;
- `all_success_passed`, `kill_triggered`, `gate_passed`.

`experiments/regenerate_reports.sh` runs `uv run finaleffects gate` (3 suite
runs) and `check_gate.py`. Regenerating twice produces byte-identical
`reports/report.json` and `reports/gate.json`; CI verifies this with
`git diff --exit-code`.

## 11. Reproducing and verifying

```bash
uv sync --frozen
./experiments/setup_envs.sh
./experiments/regenerate_reports.sh
git diff --exit-code -- reports/report.json reports/gate.json
uv run pytest -q
uv run pytest -m "not live" -q
uv run ruff check .
uv build
```

Local measured cost on the EliteDesk host: about 5–6 seconds wall time for the
3-run suite including one-time worker startup/imports, and about 56 MB maximum
resident set size for the `uv run finaleffects gate ...` command tree
(`/usr/bin/time -v`). Peak memory and runtime are not gate criteria.

## 12. What was and was not run

Run: 20 mixed responses + 8 controls through real Pydantic AI V1 1.100.0 and
V2 2.0.0 defaults; 3 explicit V2 strategies for all 20 mixed fixtures in both
the suite and an independent V2 implementation; deletion minimization with real
replays; 3 identical full suite runs; automatic gate evaluation from checked-in
evidence; offline and live tests.

Not run: real LLM providers or model weights; streaming; handoffs; deferred
tool approvals; output modes other than default tool-based structured output;
other Pydantic AI versions; production application traces; real notification,
ticket, database or network side effects. The recording functions are
deliberately in-memory stand-ins for application actions.
