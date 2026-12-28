"""Automated gate evaluation from checked-in report evidence."""

from __future__ import annotations

from typing import Any

from .analysis import (
    SUPPORTED_STRATEGIES,
    actual_classification,
    canonical_sha256,
    changed_property,
    classification_correct,
    control_false_positive,
    derive_expected_answer,
    per_run_replay_count,
    repair_metrics,
    same_successful_answer,
    split_fixtures,
    witness_valid_and_minimal,
)
from .policy import EffectPolicy


def _canonical_body(report: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in report.items() if key != "repeatability"}


def evaluate_gate(report: dict[str, Any], policy: EffectPolicy) -> dict[str, Any]:
    body = _canonical_body(report)
    mixed, controls = split_fixtures(body)
    repeatability = report.get("repeatability") if isinstance(report.get("repeatability"), dict) else {}
    runs = repeatability.get("runs")
    run_count = runs if isinstance(runs, int) and not isinstance(runs, bool) and runs > 0 else 0
    repeat_factor = run_count if run_count > 0 else 1

    # S1: 20 mixed replays, identical successful outputs, changed effect sets.
    same_output = 0
    effect_deltas = 0
    same_output_effect_deltas = 0
    for record in mixed:
        expected_answer = derive_expected_answer(record, policy)
        v1 = record.get("v1_default")
        v2 = record.get("v2_default")
        same = same_successful_answer(v1, v2, expected_answer)
        delta = isinstance(v1, dict) and isinstance(v2, dict) and (
            set(v1.get("effects") or []) != set(v2.get("effects") or [])
        )
        if same:
            same_output += 1
        if delta:
            effect_deltas += 1
        if same and delta:
            same_output_effect_deltas += 1
    s1_observed = {
        "mixed_cases": len(mixed),
        "same_output": same_output,
        "effect_deltas": effect_deltas,
    }
    s1_passed = len(mixed) == 20 and same_output == 20 and effect_deltas == 20

    # S2: policy classification using mandatory record / forbidden dispatch.
    classification_correct_count = 0
    single_function_cases = 0
    mixed_policy_cases = 0
    for record in mixed:
        if classification_correct(record, policy):
            classification_correct_count += 1
        actual = actual_classification(record, policy)
        if actual["policy_class"] == "single-function":
            single_function_cases += 1
        elif actual["policy_class"] == "mixed-policy":
            mixed_policy_cases += 1
    s2_observed = {
        "policy_classification_correct": classification_correct_count,
        "single_function_cases": single_function_cases,
        "mixed_policy_cases": mixed_policy_cases,
    }
    s2_passed = (
        classification_correct_count == 20 and single_function_cases == 8 and mixed_policy_cases == 12
    )

    # S3: verified repairs and exhaustive strategy impossibility.
    repairs = repair_metrics(mixed, policy)
    s3_observed = {
        "verified_repairs": repairs["verified_repairs"],
        "strategy_unsat": repairs["strategy_unsat"],
        "strategies_tested": repairs["strategies_tested"],
    }
    s3_passed = (
        repairs["verified_repairs"] == 8
        and repairs["strategy_unsat"] == 12
        and repairs["strategies_tested"] == 3
    )

    # S4: deletion-minimal witnesses and ordinary controls.
    minimal_witnesses = 0
    for record in mixed:
        expected_answer = derive_expected_answer(record, policy)
        if changed_property(record.get("v1_default"), record.get("v2_default"), expected_answer) and (
            witness_valid_and_minimal(record, policy)
        ):
            minimal_witnesses += 1
    control_false_positives = sum(1 for record in controls if control_false_positive(record, policy))
    s4_observed = {
        "minimal_witnesses": minimal_witnesses,
        "control_false_positives": control_false_positives,
        "controls_checked": len(controls),
    }
    s4_passed = minimal_witnesses == 20 and control_false_positives == 0 and len(controls) == 8

    # S5: three identical canonical runs.
    hashes = repeatability.get("canonical_hashes")
    stored_hashes = hashes if isinstance(hashes, list) else []
    computed_hash = canonical_sha256(body)
    distinct_hashes = len(set(stored_hashes) | {computed_hash})
    s5_observed = {
        "distinct_report_hashes": distinct_hashes,
        "runs": runs,
        "stored_hashes": len(stored_hashes),
        "recomputed_hash": computed_hash,
    }
    s5_passed = runs == 3 and len(stored_hashes) == 3 and distinct_hashes == 1

    criteria = [
        {
            "id": "S1",
            "description": (
                "Replay 20 mixed responses across both defaults with identical successful final answers "
                "and changed effect sets in all 20."
            ),
            "threshold": "mixed_cases == 20, same_output == 20, effect_deltas == 20",
            "observed": s1_observed,
            "passed": s1_passed,
        },
        {
            "id": "S2",
            "description": (
                "Correctly classify eight single-function cases and twelve mixed-policy cases using "
                "mandatory record and forbidden dispatch effects."
            ),
            "threshold": "policy_classification_correct == 20 (8 single-function, 12 mixed-policy)",
            "observed": s2_observed,
            "passed": s2_passed,
        },
        {
            "id": "S3",
            "description": (
                "Find verified configuration repairs for all eight satisfiable cases and establish "
                "impossibility across all three supported strategies for the twelve conflicting cases."
            ),
            "threshold": "verified_repairs == 8, strategy_unsat == 12, strategies_tested == 3",
            "observed": s3_observed,
            "passed": s3_passed,
        },
        {
            "id": "S4",
            "description": (
                "Produce deletion-minimal witnesses for all changed cases and zero false positives "
                "across eight ordinary control responses."
            ),
            "threshold": "minimal_witnesses == 20, control_false_positives == 0 (8 controls)",
            "observed": s4_observed,
            "passed": s4_passed,
        },
        {
            "id": "S5",
            "description": "Repeat the suite three times with identical canonical reports.",
            "threshold": "distinct_report_hashes == 1 (3 identical canonical runs)",
            "observed": s5_observed,
            "passed": s5_passed,
        },
    ]

    real_sdk_replays = per_run_replay_count(body) * run_count
    audit = body.get("audit") if isinstance(body.get("audit"), dict) else {}
    external_model_requests = int(audit.get("network_events", 0)) * repeat_factor
    external_effects = (
        int(audit.get("process_events", 0)) + int(audit.get("write_events", 0))
    ) * repeat_factor

    k1_triggered = real_sdk_replays < 40 or same_output_effect_deltas < 16
    k2_triggered = repairs["false_safe_repairs"] > 0
    k3_triggered = repairs["unsat_with_valid_strategy"] > 0
    k4_triggered = external_model_requests > 0 or external_effects > 0

    kill_criteria = [
        {
            "id": "K1",
            "description": "fewer than 40 real SDK replays or fewer than 16 same-output effect deltas",
            "observed": {
                "real_sdk_replays": real_sdk_replays,
                "same_output_effect_deltas": same_output_effect_deltas,
            },
            "triggered": k1_triggered,
        },
        {
            "id": "K2",
            "description": "any false safe repair claimed",
            "observed": {"false_safe_repairs": repairs["false_safe_repairs"]},
            "triggered": k2_triggered,
        },
        {
            "id": "K3",
            "description": "any unsatisfiable verdict with a valid strategy found by independent exhaustive replay",
            "observed": {"unsat_with_valid_strategy": repairs["unsat_with_valid_strategy"]},
            "triggered": k3_triggered,
        },
        {
            "id": "K4",
            "description": "any external model request or external real-world effect during runtime",
            "observed": {
                "external_model_requests": external_model_requests,
                "external_effects": external_effects,
                "audit_network_events": int(audit.get("network_events", 0)),
                "audit_process_events": int(audit.get("process_events", 0)),
                "audit_write_events": int(audit.get("write_events", 0)),
            },
            "triggered": k4_triggered,
        },
    ]

    all_success_passed = all(item["passed"] for item in criteria)
    kill_triggered = any(item["triggered"] for item in kill_criteria)
    return {
        "criteria": criteria,
        "kill_criteria": kill_criteria,
        "all_success_passed": all_success_passed,
        "kill_triggered": kill_triggered,
        "gate_passed": all_success_passed and not kill_triggered,
        "supported_strategies": list(SUPPORTED_STRATEGIES),
    }
