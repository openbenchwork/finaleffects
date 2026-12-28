from __future__ import annotations

from pathlib import Path

import pytest

from finaleffects.analysis import canonical_sha256
from finaleffects.gate import evaluate_gate
from finaleffects.policy import load_policy
from finaleffects.suite import run_once, run_suite

pytestmark = pytest.mark.live


def test_run_once_real_replays_metrics_and_determinism(project_root: Path) -> None:
    first = run_once(project_root)
    second = run_once(project_root)
    assert canonical_sha256(first) == canonical_sha256(second)
    summary = first["summary"]
    assert summary["mixed_cases"] == 20
    assert summary["same_output"] == 20
    assert summary["effect_deltas"] == 20
    assert summary["policy_classification_correct"] == 20
    assert summary["verified_repairs"] == 8
    assert summary["strategy_unsat"] == 12
    assert summary["strategies_tested"] == 3
    assert summary["minimal_witnesses"] == 20
    assert summary["control_false_positives"] == 0
    assert summary["false_safe_repairs"] == 0
    assert summary["unsat_with_valid_strategy"] == 0
    assert summary["real_sdk_replays_per_run"] == 288
    assert sum(first["replay_counts"].values()) == 288
    assert first["audit"] == {"network_events": 0, "process_events": 0, "write_events": 0}


def test_full_three_run_suite_passes_gate(project_root: Path) -> None:
    report = run_suite(project_root, runs=3)
    policy = load_policy(project_root / "fixtures" / "policy.yaml")
    gate = evaluate_gate(report, policy)
    assert gate["all_success_passed"] is True
    assert gate["kill_triggered"] is False
    assert gate["gate_passed"] is True
    assert report["repeatability"]["runs"] == 3
    assert report["repeatability"]["distinct_report_hashes"] == 1
    assert len(set(report["repeatability"]["canonical_hashes"])) == 1
    k1 = next(item for item in gate["kill_criteria"] if item["id"] == "K1")
    assert k1["observed"]["real_sdk_replays"] == 864
