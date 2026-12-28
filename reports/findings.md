# Findings — finaleffects v0.1.0

Date: 2026-12-28
Gate result: **PASSED** (`gate_passed = true`, `all_success_passed = true`,
`kill_triggered = false`). Evidence: `reports/report.json`,
`reports/gate.json`.

## Headline

Across pinned `pydantic-ai-slim==1.100.0` and `pydantic-ai-slim==2.0.0`
(Python 3.12, real `Agent.run()` + deterministic `FunctionModel` responses), all
20 mixed final-output/function-tool fixtures returned the **same successful
final answer** on both defaults while the **policy-effect set changed in all
20**. V1 default (`end_strategy='early'`) executed no function tools alongside
a successful output call; V2 default (`end_strategy='graceful'`) executed the
requested `record` and/or `dispatch` tools.

## Pre-registered gate

| Criterion | Threshold | Observed | Passed |
|---|---|---|---|
| S1 | `mixed_cases == 20`, `same_output == 20`, `effect_deltas == 20` | 20 / 20 / 20 | yes |
| S2 | `policy_classification_correct == 20` (8 single-function, 12 mixed-policy) | 20 correct; 8 single-function (4 `record`-only, 4 `dispatch`-only); 12 mixed-policy | yes |
| S3 | `verified_repairs == 8`, `strategy_unsat == 12`, `strategies_tested == 3` | 8 verified (4 `graceful`, 4 `early`), 12 impossible across all three, 3 strategies | yes |
| S4 | `minimal_witnesses == 20`, `control_false_positives == 0` | 20 minimal witnesses (all 2 parts); 0 false positives on 8 controls | yes |
| S5 | `distinct_report_hashes == 1` | 1 distinct hash from 3 full runs (`0b5c7d7c…6013392`) | yes |

Kill criteria: K1 not triggered (`real_sdk_replays = 864`,
`same_output_effect_deltas = 20`); K2 not triggered (`false_safe_repairs = 0`);
K3 not triggered (`unsat_with_valid_strategy = 0`, independent exhaustive replay
agreed on all 20 fixtures × 3 strategies); K4 not triggered
(`external_model_requests = 0`, `external_effects = 0`).

## Key observations

1. **Defaults really drifted on identical responses.** V1 `1.100.0` defaults to
   `early` and V2 `2.0.0` defaults to `graceful` (measured from the installed
   `Agent` signature and confirmed by replay). For every fixture, V1 default
   produced effects `[]`; V2 default produced the requested policy effects
   (e.g. `record:alpha` + `dispatch:alpha` for the mixed responses), with equal
   output strings `alpha-answer` / `beta-answer`. That is 20/20 same-output
   effect deltas.
2. **Policy outcomes separate cleanly into 8 repairable and 12 conflicting
   cases.** Under the manifest (`record` mandatory when requested, `dispatch`
   forbidden):
   - 4 `record`-only fixtures violate V1 default (mandatory `record` skipped)
     and are repaired by `graceful` (also satisfied by `exhaustive`);
   - 4 `dispatch`-only fixtures satisfy V1 default and violate V2 default
     (forbidden `dispatch` ran); `early` is a verified repair;
   - 12 `record`+`dispatch` mixed-policy fixtures cannot satisfy the policy
     under any of `early` (misses mandatory `record`), `graceful` or
     `exhaustive` (executes forbidden `dispatch`). The separate independent
     audit worker reproduced the same effects and policy verdicts for all 60
     fixture/strategy combinations.
3. **Witnesses shrink to two tool calls and are strictly deletion-minimal.**
   All 20 changed fixtures reduced to a `final_result` call plus one effect
   call. Removing the effect call removes the effect delta; removing
   `final_result` removes the successful structured answer (the run hits the
   request limit). Mixed-policy three-call responses minimize to either
   `final_result`+`dispatch` or `final_result`+`record` depending on deletion
   order; 56 unique non-full exploration candidates were replayed with both
   versions per suite run (112 witness replays).
4. **Controls stayed quiet.** The 8 ordinary controls (2 output-only, 6
   multi-turn `record`/`dispatch`/`lookup` then output) all produced identical
   answers and identical policy-effect sets across both defaults, giving zero
   false positives. The `lookup` tool is read-only and contributes no policy
   effects.
5. **Replay and audit budget.** One canonical run performed 288 real
   `Agent.run()` calls (28 V1 default + 28 V2 default + 60 V2 strategies + 112
   witness explorations + 60 independent V2 strategy replays); three runs
   performed 864. All three canonical run hashes were identical. Process audit
   hooks around every replay window counted zero network events, zero process
   spawns and zero application file writes.
6. **Cost and repeatability.** Local full regeneration took about 5–6 seconds
   wall time and about 56 MB maximum RSS for the CLI command tree; regenerating
   reports twice produced byte-identical `report.json` and `gate.json`.

## Interpretation and prior art

The framework-level change is upstream-documented, not a new discovery:
[Pydantic AI PR #5339](https://github.com/pydantic/pydantic-ai/pull/5339)
(merged 2026-05-21 into `v2-main`) changes the default from `early` to
`graceful`; [issue #3791](https://github.com/pydantic/pydantic-ai/issues/3791)
covers tool/output ordering; the Pydantic AI testing guide documents
deterministic `FunctionModel` substitution and Pydantic Evals supports agent
trajectory evaluation. `finaleffects` adds the application-side audit: declared
effect policy, cross-version mixed-response replay, verified configuration
repairs, independent exhaustive strategy impossibility, and deletion-minimal
migration witnesses. A bounded search on 2026-12-28 did not find an existing
specialized checker with this combined behavior; that is a candidate gap
observation, not a maintainer-confirmed novelty claim.

## Bounded scope and limitations

- Synthetic fixtures only (20 mixed + 8 controls, two payload variants, tools
  `record`/`dispatch`/`lookup`); no production traces.
- Only `pydantic-ai-slim` 1.100.0 vs 2.0.0 on Python 3.12; streaming, handoffs,
  deferred approvals, non-tool output modes and other versions were not run.
- The mandatory policy rule is conditional on the response requesting the
  effect; this is what makes the 8 single-function fixtures satisfiable and is
  documented in `docs/methodology.md`.
- Recording functions are in-memory recorders, not real external actions; the
  audit hook is process-local instrumentation rather than a kernel sandbox.
- Witness minimization deletes tool-call parts from single responses only; it
  does not minimize prompts, history or multi-turn conversations.
- Independent exhaustive replay re-implements the replay/policy audit path on
  the same pinned V2 SDK; it is not a second SDK implementation.
