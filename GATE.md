# GATE.md — finaleffects (pre-registered)

Copied verbatim from `proposals/batch-20-selected.md` §1 (`finaleffects`) before
any implementation. Thresholds are frozen and must never be weakened.

## Problem

Pydantic AI V2 changed its default `end_strategy` from `early` to `graceful`. A
response containing both a successful structured-output call and ordinary
function calls can consequently execute functions that V1 skipped, while the
final answer stays identical.

## Success criteria

Proposed command: `finaleffects gate --fixtures fixtures/ --json report.json`
(implemented locally as `uv run finaleffects gate --fixtures fixtures/ --json reports/report.json`).

| # | Success criterion | Automated evidence | Threshold |
|---|---|---|---|
| S1 | Replay 20 mixed responses across both defaults with identical successful final answers and changed effect sets in all 20. | `mixed_cases`, `same_output`, `effect_deltas` | `mixed_cases == 20`, `same_output == 20`, `effect_deltas == 20` |
| S2 | Correctly classify eight single-function cases and twelve mixed-policy cases using mandatory `record` and forbidden `dispatch` effects. | `policy_classification_correct` | `policy_classification_correct == 20` |
| S3 | Find verified configuration repairs for all eight satisfiable cases and establish impossibility across all three supported strategies for the twelve conflicting cases. | `verified_repairs`, `strategy_unsat`, `strategies_tested` | `verified_repairs == 8`, `strategy_unsat == 12`, `strategies_tested == 3` |
| S4 | Produce deletion-minimal witnesses for all changed cases and zero false positives across eight ordinary control responses. | `minimal_witnesses`, `control_false_positives` | `minimal_witnesses == 20`, `control_false_positives == 0` |
| S5 | Repeat the suite three times with identical canonical reports. | `distinct_report_hashes` | `distinct_report_hashes == 1` |

The 20 mixed fixtures come from all permutations of a final-output call with
`record`, `dispatch`, or both, using two payload variants.

## Kill criteria

| # | Kill condition | Automated evidence |
|---|---|---|
| K1 | Fewer than 40 real SDK replays or fewer than 16 same-output effect deltas. | `real_sdk_replays < 40` or `same_output_effect_deltas < 16` |
| K2 | Any false safe repair claimed. | `false_safe_repairs > 0` |
| K3 | Any "unsatisfiable" verdict with a valid strategy found by independent exhaustive replay. | `unsat_with_valid_strategy > 0` |
| K4 | Any external model request or external real-world effect during runtime. | `external_model_requests > 0` or `external_effects > 0` |

## Automated gate command

```bash
uv run finaleffects gate --fixtures fixtures/ --json reports/report.json
uv run python experiments/check_gate.py   # writes reports/gate.json and exits non-zero if gate fails
```

`experiments/check_gate.py` reads checked-in reports (`reports/report.json`)
and recomputes every criterion from real execution evidence. It emits
`reports/gate.json` with `criteria` (`{id, description, threshold, observed,
passed}`), `kill_criteria` (`{id, description, observed, triggered}`),
`all_success_passed`, `kill_triggered`, and `gate_passed`.

## Distribution / adoption (post-release only, NOT a gate)

Creating the public repository, tag, and release is permitted only after
`gate_passed == true` and no kill criterion is triggered. Adoption, stars,
downloads and external maintainer acceptance are not gate criteria.
