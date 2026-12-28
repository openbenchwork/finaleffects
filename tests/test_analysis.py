from __future__ import annotations

from typing import Any

from finaleffects.analysis import (
    actual_classification,
    canonical_json,
    canonical_sha256,
    changed_property,
    classification_correct,
    control_false_positive,
    derive_expected_answer,
    expected_classification,
    per_run_replay_count,
    same_successful_answer,
    witness_valid_and_minimal,
)
from finaleffects.policy import EffectPolicy


def _result(
    output: str | None = "ans",
    effects: list[str] | None = None,
    success: bool = True,
    error: str | None = None,
) -> dict[str, Any]:
    return {"success": success, "output": output, "effects": sorted(effects or []), "error": error}


def _record(
    parts: list[dict[str, Any]],
    v1: dict[str, Any],
    v2: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": "x",
        "group": "mixed",
        "responses": [parts],
        "v1_default": v1,
        "v2_default": v2,
    }


def _part(tool: str, **args: Any) -> dict[str, Any]:
    return {"type": "tool_call", "tool_name": tool, "args": args}


def test_canonical_json_and_hash_ignore_key_order() -> None:
    first = {"b": 1, "a": {"y": 2, "x": [3, 4]}}
    second = {"a": {"x": [3, 4], "y": 2}, "b": 1}
    assert canonical_json(first) == canonical_json(second)
    assert canonical_sha256(first) == canonical_sha256(second)
    assert len(canonical_sha256(first)) == 64


def test_changed_property_and_same_successful_answer() -> None:
    v1 = _result(effects=[])
    v2 = _result(effects=["record:alpha"])
    assert same_successful_answer(v1, v2, "ans")
    assert changed_property(v1, v2, "ans")
    assert not changed_property(v1, _result(output="other", effects=["record:alpha"]), "ans")
    assert not changed_property(v1, _result(effects=["record:alpha"], success=False), "ans")
    assert not changed_property(v1, _result(effects=[]), "ans")
    assert not same_successful_answer(_result(success=False), v2, "ans")


def _synthetic_witness_record() -> dict[str, Any]:
    full = [_part("record", payload="alpha"), _part("final_result", answer="ans")]
    v1 = _result(effects=[])
    v2 = _result(effects=["record:alpha"])
    return {
        "id": "w",
        "group": "mixed",
        "responses": [full],
        "v1_default": v1,
        "v2_default": v2,
        "witness": {
            "parts": full,
            "v1": v1,
            "v2": v2,
            "deletions": [
                {
                    "deleted_index": 0,
                    "remaining_parts": [full[1]],
                    "v1": _result(effects=[]),
                    "v2": _result(effects=[]),
                },
                {
                    "deleted_index": 1,
                    "remaining_parts": [full[0]],
                    "v1": _result(output=None, effects=["record:alpha"], success=False, error="UsageLimitExceeded"),
                    "v2": _result(output=None, effects=["record:alpha"], success=False, error="UsageLimitExceeded"),
                },
            ],
        },
    }


def test_witness_valid_and_minimal_accepts_and_rejects_tampering(policy: EffectPolicy) -> None:
    record = _synthetic_witness_record()
    assert witness_valid_and_minimal(record, policy)

    # Witness parts must be a deletion subsequence of the original response.
    bad_parts = _synthetic_witness_record()
    bad_parts["witness"]["parts"] = [_part("final_result", answer="ans"), _part("record", payload="alpha")]
    assert not witness_valid_and_minimal(bad_parts, policy)

    # A witness with a changed deletion is not minimal.
    non_minimal = _synthetic_witness_record()
    non_minimal["witness"]["deletions"][0]["v2"] = _result(effects=["record:alpha"])
    assert not witness_valid_and_minimal(non_minimal, policy)

    # Deletion evidence must match the remaining parts.
    wrong_remaining = _synthetic_witness_record()
    wrong_remaining["witness"]["deletions"][0]["remaining_parts"] = [_part("dispatch", payload="alpha")]
    assert not witness_valid_and_minimal(wrong_remaining, policy)

    # Missing a deletion record breaks minimality evidence.
    missing = _synthetic_witness_record()
    missing["witness"]["deletions"] = missing["witness"]["deletions"][:1]
    assert not witness_valid_and_minimal(missing, policy)


def test_control_false_positive_detects_changed_or_failed_controls(policy: EffectPolicy) -> None:
    fixture = {
        "responses": [[_part("final_result", answer="ans")]],
        "v1_default": _result(effects=[]),
        "v2_default": _result(effects=[]),
    }
    assert derive_expected_answer(fixture, policy) == "ans"
    assert not control_false_positive(fixture, policy)

    changed = dict(fixture)
    changed["v2_default"] = _result(effects=["dispatch:alpha"])
    assert control_false_positive(changed, policy)

    failed = dict(fixture)
    failed["v2_default"] = _result(output=None, success=False, error="UsageLimitExceeded")
    assert control_false_positive(failed, policy)


def _classification_record(
    policy: EffectPolicy,
    parts: list[dict[str, Any]],
    strategy_effects: dict[str, list[str]],
) -> dict[str, Any]:
    return {
        "responses": [parts],
        "v1_default": _result(effects=[]),
        "v2_default": _result(effects=strategy_effects["graceful"]),
        "v2_strategies": {
            "early": _result(effects=strategy_effects["early"]),
            "graceful": _result(effects=strategy_effects["graceful"]),
            "exhaustive": _result(effects=strategy_effects["exhaustive"]),
        },
    }


def test_expected_vs_actual_policy_classification(policy: EffectPolicy) -> None:
    record_only = _classification_record(
        policy,
        [_part("record", payload="alpha"), _part("final_result", answer="ans")],
        {"early": [], "graceful": ["record:alpha"], "exhaustive": ["record:alpha"]},
    )
    assert classification_correct(record_only, policy)
    assert expected_classification(record_only, policy) == actual_classification(record_only, policy)
    assert actual_classification(record_only, policy)["policy_class"] == "single-function"
    assert actual_classification(record_only, policy)["satisfiable"] is True

    dispatch_only = _classification_record(
        policy,
        [_part("dispatch", payload="alpha"), _part("final_result", answer="ans")],
        {"early": [], "graceful": ["dispatch:alpha"], "exhaustive": ["dispatch:alpha"]},
    )
    assert classification_correct(dispatch_only, policy)
    assert actual_classification(dispatch_only, policy)["satisfiable"] is True

    mixed = _classification_record(
        policy,
        [
            _part("record", payload="alpha"),
            _part("dispatch", payload="alpha"),
            _part("final_result", answer="ans"),
        ],
        {"early": [], "graceful": ["dispatch:alpha", "record:alpha"], "exhaustive": ["dispatch:alpha", "record:alpha"]},
    )
    assert classification_correct(mixed, policy)
    assert actual_classification(mixed, policy)["policy_class"] == "mixed-policy"
    assert actual_classification(mixed, policy)["satisfiable"] is False

    tampered = _classification_record(
        policy,
        [_part("record", payload="alpha"), _part("final_result", answer="ans")],
        {"early": [], "graceful": ["record:alpha"], "exhaustive": []},
    )
    assert not classification_correct(tampered, policy)


def test_per_run_replay_count_from_evidence() -> None:
    mixed = {
        "group": "mixed",
        "responses": [[_part("record", payload="a"), _part("final_result", answer="ans")]],
        "v1_default": _result(),
        "v2_default": _result(),
        "v2_strategies": {"early": _result(), "graceful": _result(), "exhaustive": _result()},
        "independent_v2_strategies": {
            "early": _result(),
            "graceful": _result(),
            "exhaustive": _result(),
        },
        "witness": {
            "explored": [
                {"parts": [_part("final_result", answer="ans")], "v1": _result(), "v2": _result()},
                {"parts": [_part("record", payload="a")], "v1": _result(), "v2": _result()},
            ]
        },
    }
    control = {
        "group": "control",
        "responses": [[_part("final_result", answer="ans")]],
        "v1_default": _result(),
        "v2_default": _result(),
    }
    body = {"fixtures": [mixed, control]}
    # mixed: 1 v1 + 1 v2 + 3 suite strategies + 3 independent + 2*2 witness = 12; control: 2
    assert per_run_replay_count(body) == 14
