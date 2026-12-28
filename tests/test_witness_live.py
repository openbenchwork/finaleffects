from __future__ import annotations

from pathlib import Path

import pytest

from finaleffects.analysis import changed_property
from finaleffects.fixtures import PartSpec
from finaleffects.replay import LegacyReplayClient, ReplayRequest, V2ReplayEngine, default_v1_python
from finaleffects.witness import minimize_witness

pytestmark = pytest.mark.live


def test_minimize_witness_with_real_replays_and_explored_evidence(project_root: Path) -> None:
    full_parts = (
        PartSpec("record", {"payload": "alpha"}),
        PartSpec("final_result", {"answer": "alpha-answer"}),
        PartSpec("dispatch", {"payload": "alpha"}),
    )
    responses = (full_parts,)
    engine = V2ReplayEngine()
    legacy = LegacyReplayClient(default_v1_python(project_root))
    calls = 0
    try:
        full_v1 = legacy.replay(ReplayRequest(responses=responses, end_strategy=None))
        full_v2 = engine.replay(ReplayRequest(responses=responses, end_strategy=None))

        def replay_pair(candidate: tuple[PartSpec, ...]) -> tuple:
            nonlocal calls
            calls += 2
            request = ReplayRequest(responses=(candidate,), end_strategy=None)
            return legacy.replay(request), engine.replay(request)

        witness = minimize_witness(
            full_parts=full_parts,
            full_v1=full_v1,
            full_v2=full_v2,
            expected_answer="alpha-answer",
            replay_pair=replay_pair,
        )
    finally:
        legacy.close()
        engine.close()
    assert witness is not None
    assert witness.parts == (
        PartSpec("final_result", {"answer": "alpha-answer"}),
        PartSpec("dispatch", {"payload": "alpha"}),
    )
    assert changed_property(witness.v1.to_dict(), witness.v2.to_dict(), "alpha-answer")
    assert len(witness.deletions) == 2
    for deletion in witness.deletions:
        assert not changed_property(deletion.v1.to_dict(), deletion.v2.to_dict(), "alpha-answer")
    assert all(candidate.parts != full_parts for candidate in witness.explored)
    assert calls == 2 * len(witness.explored)
