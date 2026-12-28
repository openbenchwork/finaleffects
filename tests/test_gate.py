from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

from finaleffects.analysis import canonical_sha256
from finaleffects.gate import evaluate_gate
from finaleffects.policy import EffectPolicy


def _checked_in_report(project_root: Path) -> dict:
    return json.loads((project_root / "reports" / "report.json").read_text(encoding="utf-8"))


def _cross_check(project_root: Path, report: dict, policy: EffectPolicy) -> dict:
    gate = evaluate_gate(report, policy)
    for criterion in gate["criteria"]:
        assert {"id", "description", "threshold", "observed", "passed"} <= set(criterion)
    for killer in gate["kill_criteria"]:
        assert {"id", "description", "observed", "triggered"} <= set(killer)
    return gate


def test_checked_in_gate_passes_and_gate_script_is_fresh(
    project_root: Path,
    policy: EffectPolicy,
    tmp_path: Path,
) -> None:
    report = _checked_in_report(project_root)
    gate = _cross_check(project_root, report, policy)
    assert gate["all_success_passed"] is True
    assert gate["kill_triggered"] is False
    assert gate["gate_passed"] is True
    checked_in = json.loads((project_root / "reports" / "gate.json").read_text(encoding="utf-8"))
    assert checked_in == gate

    out = tmp_path / "gate.json"
    proc = subprocess.run(
        [sys.executable, str(project_root / "experiments" / "check_gate.py"), "--out", str(out)],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == checked_in


def test_gate_detects_missing_mixed_fixture(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    report["fixtures"] = [f for f in report["fixtures"] if f["id"] != "fx-both-p1-alpha"]
    gate = _cross_check(project_root, report, policy)
    s1 = next(c for c in gate["criteria"] if c["id"] == "S1")
    assert s1["passed"] is False
    assert s1["observed"]["mixed_cases"] == 19
    assert gate["gate_passed"] is False


def test_gate_detects_false_safe_repair_and_kills_k2(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    for fixture in report["fixtures"]:
        if fixture["id"] == "fx-record-p1-alpha":
            assert fixture["claimed_repair_strategy"] == "graceful"
            fixture["claimed_repair_strategy"] = "early"
            break
    gate = _cross_check(project_root, report, policy)
    s3 = next(c for c in gate["criteria"] if c["id"] == "S3")
    k2 = next(k for k in gate["kill_criteria"] if k["id"] == "K2")
    assert s3["passed"] is False
    assert s3["observed"]["verified_repairs"] == 7
    assert k2["triggered"] is True
    assert k2["observed"]["false_safe_repairs"] == 1
    assert gate["gate_passed"] is False


def test_gate_detects_unsat_with_valid_strategy_and_kills_k3(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    for fixture in report["fixtures"]:
        if fixture["id"] == "fx-record-p1-alpha":
            fixture["claimed_repair_strategy"] = None
            break
    gate = _cross_check(project_root, report, policy)
    k3 = next(k for k in gate["kill_criteria"] if k["id"] == "K3")
    assert k3["triggered"] is True
    assert k3["observed"]["unsat_with_valid_strategy"] == 1
    assert gate["gate_passed"] is False


def test_gate_detects_external_events_and_kills_k4(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    report["audit"]["network_events"] = 1
    gate = _cross_check(project_root, report, policy)
    k4 = next(k for k in gate["kill_criteria"] if k["id"] == "K4")
    assert k4["triggered"] is True
    assert k4["observed"]["external_model_requests"] == 3
    assert gate["gate_passed"] is False

    report = _checked_in_report(project_root)
    report["audit"]["process_events"] = 1
    gate = _cross_check(project_root, report, policy)
    k4 = next(k for k in gate["kill_criteria"] if k["id"] == "K4")
    assert k4["triggered"] is True
    assert k4["observed"]["external_effects"] == 3
    assert gate["kill_triggered"] is True


def test_gate_detects_nonminimal_witness_and_control_false_positive(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    for fixture in report["fixtures"]:
        if fixture["id"] == "fx-both-p1-alpha":
            fixture["witness"] = None
            break
    gate = _cross_check(project_root, report, policy)
    s4 = next(c for c in gate["criteria"] if c["id"] == "S4")
    assert s4["passed"] is False
    assert s4["observed"]["minimal_witnesses"] == 19

    report = _checked_in_report(project_root)
    for fixture in report["fixtures"]:
        if fixture["group"] == "control":
            fixture["v2_default"]["effects"] = ["dispatch:alpha"]
            break
    gate = _cross_check(project_root, report, policy)
    s4 = next(c for c in gate["criteria"] if c["id"] == "S4")
    assert s4["passed"] is False
    assert s4["observed"]["control_false_positives"] == 1


def test_gate_detects_repeatability_tampering(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    report["summary"]["mixed_cases"] = 999
    gate = _cross_check(project_root, report, policy)
    s5 = next(c for c in gate["criteria"] if c["id"] == "S5")
    assert s5["passed"] is False
    assert s5["observed"]["distinct_report_hashes"] == 2
    assert gate["gate_passed"] is False


def test_gate_uses_evidence_not_trusted_summary(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    report["summary"]["mixed_cases"] = 0
    report["summary"]["same_output"] = 0
    report["summary"]["verified_repairs"] = 0
    hashes = [canonical_sha256({k: v for k, v in report.items() if k != "repeatability"})] * 3
    report["repeatability"]["canonical_hashes"] = hashes
    report["repeatability"]["distinct_report_hashes"] = 1
    gate = _cross_check(project_root, report, policy)
    assert gate["gate_passed"] is True


def test_gate_detects_wrong_policy_classification(project_root: Path, policy: EffectPolicy) -> None:
    report = _checked_in_report(project_root)
    for fixture in report["fixtures"]:
        if fixture["id"] == "fx-both-p1-alpha":
            fixture["v1_default"] = copy.deepcopy(fixture["v2_default"])
            break
    gate = _cross_check(project_root, report, policy)
    s1 = next(c for c in gate["criteria"] if c["id"] == "S1")
    assert s1["passed"] is False
    assert s1["observed"]["effect_deltas"] == 19
    assert gate["gate_passed"] is False
