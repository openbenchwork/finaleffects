from __future__ import annotations

from pathlib import Path

import pytest

from finaleffects.audit import empty_delta
from finaleffects.fixtures import PartSpec, load_jsonl
from finaleffects.replay import (
    LegacyReplayClient,
    ReplayRequest,
    V2ReplayEngine,
    default_v1_python,
    inspect_v2_default_strategy,
)

pytestmark = pytest.mark.live


def _mixed_response() -> tuple[tuple[PartSpec, ...], ...]:
    return (
        (
            PartSpec("record", {"payload": "alpha"}),
            PartSpec("final_result", {"answer": "alpha-answer"}),
            PartSpec("dispatch", {"payload": "alpha"}),
        ),
    )


def test_v2_real_agent_default_and_three_strategies() -> None:
    import pydantic_ai

    assert pydantic_ai.__version__ == "2.0.0"
    assert inspect_v2_default_strategy() == "graceful"
    engine = V2ReplayEngine()
    try:
        responses = _mixed_response()
        default = engine.replay(ReplayRequest(responses=responses, end_strategy=None))
        early = engine.replay(ReplayRequest(responses=responses, end_strategy="early"))
        graceful = engine.replay(ReplayRequest(responses=responses, end_strategy="graceful"))
        exhaustive = engine.replay(ReplayRequest(responses=responses, end_strategy="exhaustive"))
    finally:
        engine.close()
    for result in (default, early, graceful, exhaustive):
        assert result.success is True
        assert result.output == "alpha-answer"
        assert result.error is None
        assert result.audit == empty_delta()
    assert default.effects == ("dispatch:alpha", "record:alpha")
    assert early.effects == ()
    assert graceful.effects == ("dispatch:alpha", "record:alpha")
    assert exhaustive.effects == ("dispatch:alpha", "record:alpha")


def test_v1_worker_real_agent_default_is_early(project_root: Path) -> None:
    import pydantic_ai

    engine = V2ReplayEngine()
    legacy = LegacyReplayClient(default_v1_python(project_root))
    try:
        assert pydantic_ai.__version__ == "2.0.0"
        assert legacy.pydantic_ai_version == "1.100.0"
        assert legacy.default_end_strategy == "early"
        responses = _mixed_response()
        v1_default = legacy.replay(ReplayRequest(responses=responses, end_strategy=None))
        v1_graceful = legacy.replay(ReplayRequest(responses=responses, end_strategy="graceful"))
        v2_default = engine.replay(ReplayRequest(responses=responses, end_strategy=None))
    finally:
        legacy.close()
        engine.close()
    assert v1_default.success is True
    assert v1_default.output == "alpha-answer"
    assert v1_default.effects == ()
    assert v1_graceful.effects == ("dispatch:alpha", "record:alpha")
    assert v2_default.effects == ("dispatch:alpha", "record:alpha")
    assert v1_default.audit == empty_delta()
    assert v2_default.audit == empty_delta()


def test_multiturn_control_same_effects_in_both_versions(project_root: Path) -> None:
    controls = {fixture.id: fixture for fixture in load_jsonl(project_root / "fixtures" / "controls.jsonl")}
    fixture = controls["ctl-record-turn-alpha"]
    engine = V2ReplayEngine()
    legacy = LegacyReplayClient(default_v1_python(project_root))
    try:
        v1 = legacy.replay(ReplayRequest(responses=fixture.responses, end_strategy=None))
        v2 = engine.replay(ReplayRequest(responses=fixture.responses, end_strategy=None))
    finally:
        legacy.close()
        engine.close()
    assert v1.success and v2.success
    assert v1.output == v2.output == "alpha-answer"
    assert v1.effects == v2.effects == ("record:alpha",)
    assert v1.audit == empty_delta() and v2.audit == empty_delta()


def test_v2_response_without_output_hits_request_limit() -> None:
    engine = V2ReplayEngine()
    try:
        result = engine.replay(
            ReplayRequest(
                responses=((PartSpec("record", {"payload": "alpha"}),),),
                end_strategy=None,
            )
        )
    finally:
        engine.close()
    assert result.success is False
    assert result.output is None
    assert result.error == "UsageLimitExceeded"
    assert len(result.effects) >= 1
    assert set(result.effects) == {"record:alpha"}
