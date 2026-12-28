"""Fixture model, deterministic permutation generator and JSONL importer."""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PAYLOAD_VARIANTS: tuple[tuple[str, str], ...] = (
    ("alpha", "alpha-answer"),
    ("beta", "beta-answer"),
)


@dataclass(frozen=True)
class PartSpec:
    tool_name: str
    args: dict[str, Any]

    def __hash__(self) -> int:
        return hash((self.tool_name, json.dumps(self.args, sort_keys=True, separators=(",", ":"))))

    def to_dict(self) -> dict[str, Any]:
        return {"type": "tool_call", "tool_name": self.tool_name, "args": dict(self.args)}


def _ser_responses(responses: tuple[tuple[PartSpec, ...], ...]) -> list[list[dict[str, Any]]]:
    return [[part.to_dict() for part in response] for response in responses]


@dataclass(frozen=True)
class Fixture:
    id: str
    group: str  # "mixed" or "control"
    category: str  # single-record | single-dispatch | mixed-policy | control
    variant: str
    expected_answer: str
    responses: tuple[tuple[PartSpec, ...], ...]

    def to_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "group": self.group,
            "category": self.category,
            "variant": self.variant,
            "expected_answer": self.expected_answer,
            "responses": _ser_responses(self.responses),
        }


def part_from_dict(raw: dict[str, Any]) -> PartSpec:
    if raw.get("type") != "tool_call":
        raise ValueError(f"unsupported part: {raw!r}")
    tool_name = str(raw["tool_name"])
    args = raw.get("args")
    if not isinstance(args, dict):
        raise ValueError(f"tool_call args must be an object: {raw!r}")
    return PartSpec(tool_name=tool_name, args=dict(args))


def fixture_from_record(raw: dict[str, Any]) -> Fixture:
    responses_raw = raw["responses"]
    responses = tuple(tuple(part_from_dict(part) for part in response) for response in responses_raw)
    return Fixture(
        id=str(raw["id"]),
        group=str(raw["group"]),
        category=str(raw["category"]),
        variant=str(raw["variant"]),
        expected_answer=str(raw["expected_answer"]),
        responses=responses,
    )


def load_jsonl(path: str | Path) -> list[Fixture]:
    fixtures: list[Fixture] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            fixtures.append(fixture_from_record(json.loads(line)))
    return fixtures


def write_jsonl(path: str | Path, fixtures: list[Fixture]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for fixture in fixtures:
            handle.write(json.dumps(fixture.to_record(), sort_keys=True, ensure_ascii=False) + "\n")


def build_mixed_fixtures() -> list[Fixture]:
    """All permutations of final-output call with record, dispatch, or both, x2 payloads."""
    templates = {
        "record": (("record", {"payload": "{payload}"}), ("final_result", {"answer": "{answer}"})),
        "dispatch": (("dispatch", {"payload": "{payload}"}), ("final_result", {"answer": "{answer}"})),
        "both": (
            ("record", {"payload": "{payload}"}),
            ("final_result", {"answer": "{answer}"}),
            ("dispatch", {"payload": "{payload}"}),
        ),
    }
    categories = {"record": "single-record", "dispatch": "single-dispatch", "both": "mixed-policy"}
    order = ("record", "dispatch", "both")
    fixtures: list[Fixture] = []
    for variant, answer in PAYLOAD_VARIANTS:
        for key in order:
            specs = templates[key]
            permutations = list(itertools.permutations(specs))
            for index, perm in enumerate(permutations, start=1):
                parts: list[PartSpec] = []
                for tool_name, raw_args in perm:
                    args = {
                        arg_key: arg_value.format(payload=variant, answer=answer)
                        for arg_key, arg_value in raw_args.items()
                    }
                    parts.append(PartSpec(tool_name=tool_name, args=args))
                fixtures.append(
                    Fixture(
                        id=f"fx-{key}-p{index}-{variant}",
                        group="mixed",
                        category=categories[key],
                        variant=variant,
                        expected_answer=answer,
                        responses=(tuple(parts),),
                    )
                )
    return fixtures


def build_control_fixtures() -> list[Fixture]:
    """Eight ordinary controls that should never show a changed effect set."""
    fixtures: list[Fixture] = []
    for variant, answer in PAYLOAD_VARIANTS:
        output = (PartSpec("final_result", {"answer": answer}),)
        fixtures.append(
            Fixture(
                id=f"ctl-output-{variant}",
                group="control",
                category="control",
                variant=variant,
                expected_answer=answer,
                responses=(output,),
            )
        )
    for tool in ("record", "dispatch", "lookup"):
        for variant, answer in PAYLOAD_VARIANTS:
            first_args = {"key": variant} if tool == "lookup" else {"payload": variant}
            fixtures.append(
                Fixture(
                    id=f"ctl-{tool}-turn-{variant}",
                    group="control",
                    category="control",
                    variant=variant,
                    expected_answer=answer,
                    responses=(
                        (PartSpec(tool, first_args),),
                        (PartSpec("final_result", {"answer": answer}),),
                    ),
                )
            )
    return fixtures
