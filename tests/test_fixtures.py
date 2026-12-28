from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from finaleffects.fixtures import (
    Fixture,
    PartSpec,
    build_control_fixtures,
    build_mixed_fixtures,
    load_jsonl,
    write_jsonl,
)


def test_checked_in_jsonl_matches_deterministic_generator(project_root: Path) -> None:
    mixed = load_jsonl(project_root / "fixtures" / "responses.jsonl")
    controls = load_jsonl(project_root / "fixtures" / "controls.jsonl")
    assert mixed == build_mixed_fixtures()
    assert controls == build_control_fixtures()
    assert len(mixed) == 20
    assert len(controls) == 8


def test_mixed_fixtures_cover_all_permutations_and_two_payloads(project_root: Path) -> None:
    mixed = load_jsonl(project_root / "fixtures" / "responses.jsonl")
    expected_sequences: set[tuple[tuple[str, str], ...]] = set()
    for subset in (("record",), ("dispatch",), ("record", "dispatch")):
        for payload_variant in ("alpha", "beta"):
            tools = ["final_result", *subset]
            for perm in itertools.permutations(tools):
                expected_sequences.add(tuple((tool, payload_variant) for tool in perm))
    observed: set[tuple[tuple[str, str], ...]] = set()
    for fixture in mixed:
        assert fixture.group == "mixed"
        assert len(fixture.responses) == 1
        sequence = tuple((part.tool_name, fixture.variant) for part in fixture.responses[0])
        observed.add(sequence)
        answers = [part.args["answer"] for part in fixture.responses[0] if part.tool_name == "final_result"]
        assert answers == [fixture.expected_answer]
    assert observed == expected_sequences
    assert len({fixture.id for fixture in mixed}) == 20
    categories = [fixture.category for fixture in mixed]
    assert categories.count("single-record") == 4
    assert categories.count("single-dispatch") == 4
    assert categories.count("mixed-policy") == 12


def test_controls_are_eight_ordinary_multi_turn_or_output_only_cases(project_root: Path) -> None:
    controls = load_jsonl(project_root / "fixtures" / "controls.jsonl")
    assert len(controls) == 8
    assert all(fixture.group == "control" and fixture.category == "control" for fixture in controls)
    assert sum(1 for fixture in controls if len(fixture.responses) == 1) == 2
    assert sum(1 for fixture in controls if len(fixture.responses) == 2) == 6
    for fixture in controls:
        final_parts = [
            part for response in fixture.responses for part in response if part.tool_name == "final_result"
        ]
        assert len(final_parts) == 1
        assert final_parts[0].args["answer"] == fixture.expected_answer


def test_jsonl_roundtrip_and_validation(tmp_path: Path) -> None:
    fixtures = [
        Fixture(
            id="sample",
            group="mixed",
            category="single-record",
            variant="alpha",
            expected_answer="alpha-answer",
            responses=((PartSpec("final_result", {"answer": "alpha-answer"}),),),
        )
    ]
    target = tmp_path / "fixtures.jsonl"
    write_jsonl(target, fixtures)
    assert load_jsonl(target) == fixtures
    assert len(target.read_text(encoding="utf-8").splitlines()) == 1

    bad_part = tmp_path / "bad.jsonl"
    bad_part.write_text(
        json.dumps({"responses": [[{"type": "text", "tool_name": "x", "args": {}}]]}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_jsonl(bad_part)

    bad_args = tmp_path / "bad_args.jsonl"
    bad_args.write_text(
        json.dumps({"responses": [[{"type": "tool_call", "tool_name": "x", "args": []}]]}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_jsonl(bad_args)
