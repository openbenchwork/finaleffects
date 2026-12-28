from __future__ import annotations

import json
import re
from pathlib import Path

from finaleffects.analysis import (
    canonical_sha256,
    declared_effect_ids,
    derive_expected_answer,
    per_run_replay_count,
    result_policy_satisfied,
    witness_valid_and_minimal,
)
from finaleffects.policy import EffectPolicy


def _report(project_root: Path) -> dict:
    return json.loads((project_root / "reports" / "report.json").read_text(encoding="utf-8"))


def test_report_versions_scope_and_counts(project_root: Path, policy: EffectPolicy) -> None:
    report = _report(project_root)
    assert report["schema_version"] == 1
    assert report["project"] == "finaleffects"
    assert report["versions"] == {
        "pydantic_ai_v1": "1.100.0",
        "pydantic_ai_v2": "2.0.0",
        "python": "3.12",
        "v1_default_end_strategy": "early",
        "v2_default_end_strategy": "graceful",
    }
    assert report["policy"] == policy.to_dict()
    assert report["strategies"] == ["early", "graceful", "exhaustive"]
    mixed = [f for f in report["fixtures"] if f["group"] == "mixed"]
    controls = [f for f in report["fixtures"] if f["group"] == "control"]
    assert len(mixed) == 20 and len(controls) == 8
    summary = report["summary"]
    assert summary["mixed_cases"] == 20
    assert summary["same_output"] == 20
    assert summary["effect_deltas"] == 20
    assert summary["same_output_effect_deltas"] == 20
    assert summary["policy_classification_correct"] == 20
    assert summary["single_function_cases"] == 8
    assert summary["mixed_policy_cases"] == 12
    assert summary["verified_repairs"] == 8
    assert summary["strategy_unsat"] == 12
    assert summary["strategies_tested"] == 3
    assert summary["changed_cases"] == 20
    assert summary["minimal_witnesses"] == 20
    assert summary["controls_checked"] == 8
    assert summary["control_false_positives"] == 0
    assert summary["false_safe_repairs"] == 0
    assert summary["unsat_with_valid_strategy"] == 0
    assert report["audit"] == {"network_events": 0, "process_events": 0, "write_events": 0}
    assert report["replay_counts"] == {
        "v1_default": 28,
        "v2_default": 28,
        "v2_strategies": 60,
        "witness": 112,
        "independent_v2_strategies": 60,
    }
    assert summary["real_sdk_replays_per_run"] == per_run_replay_count(report) == 288


def test_report_repeatability_hashes_match_body(project_root: Path) -> None:
    report = _report(project_root)
    repeatability = report["repeatability"]
    assert repeatability["runs"] == 3
    assert len(repeatability["canonical_hashes"]) == 3
    assert repeatability["distinct_report_hashes"] == 1
    body = {key: value for key, value in report.items() if key != "repeatability"}
    expected = canonical_sha256(body)
    assert repeatability["canonical_hashes"] == [expected, expected, expected]


def test_report_has_no_machine_paths_timestamps_or_secrets(project_root: Path) -> None:
    text = (project_root / "reports" / "report.json").read_text(encoding="utf-8")
    assert "/home/" not in text
    assert "/tmp/" not in text
    assert "timestamp" not in text.lower()
    assert "duration" not in text.lower()
    assert not re.search(r"\b20\d{2}-\d{2}-\d{2}T\d{2}:", text)
    assert not re.search(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]", text)


def test_report_has_independent_audit_agreement(project_root: Path, policy: EffectPolicy) -> None:
    report = _report(project_root)
    mixed = [f for f in report["fixtures"] if f["group"] == "mixed"]
    for fixture in mixed:
        expected = derive_expected_answer(fixture, policy)
        requested = declared_effect_ids(fixture, policy)
        assert set(fixture["v2_strategies"]) == {"early", "graceful", "exhaustive"}
        assert set(fixture["independent_v2_strategies"]) == {"early", "graceful", "exhaustive"}
        for strategy in ("early", "graceful", "exhaustive"):
            suite_result = fixture["v2_strategies"][strategy]
            independent_result = fixture["independent_v2_strategies"][strategy]
            assert suite_result["success"] is True
            assert independent_result["success"] is True
            assert suite_result["output"] == expected
            assert independent_result["output"] == expected
            assert set(suite_result["effects"]) == set(independent_result["effects"])
            assert result_policy_satisfied(suite_result, expected, policy, requested) == (
                result_policy_satisfied(independent_result, expected, policy, requested)
            )
        assert witness_valid_and_minimal(fixture, policy)


def test_report_fixture_evidence_matches_checked_in_jsonl(project_root: Path) -> None:
    from finaleffects.fixtures import load_jsonl

    report = _report(project_root)
    expected = load_jsonl(project_root / "fixtures" / "responses.jsonl") + load_jsonl(
        project_root / "fixtures" / "controls.jsonl"
    )
    reported = {fixture["id"]: fixture for fixture in report["fixtures"]}
    assert len(reported) == len(expected) == 28
    for fixture in expected:
        record = reported[fixture.id]
        assert record["group"] == fixture.group
        assert record["category"] == fixture.category
        assert record["variant"] == fixture.variant
        assert record["expected_answer"] == fixture.expected_answer
        assert record["responses"] == [[part.to_dict() for part in response] for response in fixture.responses]
