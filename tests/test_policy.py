from __future__ import annotations

from pathlib import Path

import pytest

from finaleffects.policy import EffectPolicy, effect_identifier, load_policy, parse_policy


def test_manifest_defines_mandatory_record_and_forbidden_dispatch(policy: EffectPolicy) -> None:
    assert policy.policy_id == "final-answer-effect-safety"
    assert policy.version == 1
    assert policy.output_tool == "final_result"
    assert policy.requirements == {"record": "mandatory", "dispatch": "forbidden"}
    assert policy.mandatory_effects == ("record",)
    assert policy.forbidden_effects == ("dispatch",)
    assert policy.read_only_tools == ("lookup",)
    assert policy.to_dict()["effects"] == {"record": "mandatory", "dispatch": "forbidden"}


def test_conflicting_mixed_request_fails_under_every_strategy_effect_set(policy: EffectPolicy) -> None:
    requested = ["record:alpha", "dispatch:alpha"]
    early = policy.evaluate([], requested)
    graceful = policy.evaluate(["record:alpha", "dispatch:alpha"], requested)
    assert not early.satisfied
    assert early.missing == ("record:alpha",)
    assert not graceful.satisfied
    assert graceful.forbidden_executed == ("dispatch:alpha",)
    assert "missing_mandatory:record:alpha" in early.failures
    assert "forbidden_executed:dispatch:alpha" in graceful.failures


def test_single_function_policy_verdicts(policy: EffectPolicy) -> None:
    record_request = ["record:alpha"]
    assert policy.evaluate([], record_request).satisfied is False
    assert policy.evaluate(["record:alpha"], record_request).satisfied is True

    dispatch_request = ["dispatch:alpha"]
    assert policy.evaluate([], dispatch_request).satisfied is True
    result = policy.evaluate(["dispatch:alpha"], dispatch_request)
    assert result.satisfied is False
    assert result.forbidden_executed == ("dispatch:alpha",)


def test_mandatory_requirement_is_conditional_on_requested_effects(policy: EffectPolicy) -> None:
    # A response that never requests record has no mandatory record obligation.
    assert policy.evaluate([], []).satisfied is True
    assert policy.evaluate(["record:alpha"], []).satisfied is True
    # Exact requested call identity matters.
    missing = policy.evaluate(["record:alpha"], ["record:beta"])
    assert not missing.satisfied
    assert missing.missing == ("record:beta",)
    # Unexpected forbidden effects still fail even if not requested.
    assert not policy.evaluate(["dispatch:extra"], []).satisfied


def test_effect_identifier_format_and_invalid_manifests(tmp_path: Path) -> None:
    assert effect_identifier("record", {"payload": "alpha"}) == "record:alpha"
    assert effect_identifier("lookup", {}) == "lookup"
    with pytest.raises(ValueError):
        parse_policy(
            {
                "policy_id": "x",
                "version": 1,
                "output_tool": "final_result",
                "effects": {"record": {"requirement": "optional"}},
            }
        )
    with pytest.raises(ValueError):
        parse_policy(
            {
                "policy_id": "x",
                "version": 1,
                "output_tool": "final_result",
                "effects": {"record": {"requirement": "mandatory"}},
                "read_only_tools": ["record"],
            }
        )
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("- not-a-mapping\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_policy(bad_yaml)
