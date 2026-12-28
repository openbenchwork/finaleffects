"""Deletion-minimal witness search over response tool-call parts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .analysis import canonical_json, changed_property
from .fixtures import PartSpec
from .replay import ReplayResult

ReplayPair = Callable[[tuple[PartSpec, ...]], tuple[ReplayResult, ReplayResult]]


@dataclass(frozen=True)
class WitnessCandidate:
    parts: tuple[PartSpec, ...]
    v1: ReplayResult
    v2: ReplayResult


@dataclass(frozen=True)
class WitnessDeletion:
    deleted_index: int
    remaining_parts: tuple[PartSpec, ...]
    v1: ReplayResult
    v2: ReplayResult


@dataclass(frozen=True)
class WitnessResult:
    parts: tuple[PartSpec, ...]
    v1: ReplayResult
    v2: ReplayResult
    deletions: tuple[WitnessDeletion, ...]
    explored: tuple[WitnessCandidate, ...]


def minimize_witness(
    full_parts: tuple[PartSpec, ...],
    full_v1: ReplayResult,
    full_v2: ReplayResult,
    expected_answer: str,
    replay_pair: ReplayPair,
) -> WitnessResult | None:
    """Greedy single-part deletion until no further deletion keeps the property.

    The returned witness is deletion-minimal: removing any single remaining
    part destroys the changed-effect-with-identical-successful-answer property,
    verified by real replays stored in ``deletions``.  ``explored`` lists every
    non-full candidate response replayed during the search so total replay
    counts are auditable from the report.
    """
    cache: dict[tuple[PartSpec, ...], tuple[ReplayResult, ReplayResult]] = {
        full_parts: (full_v1, full_v2),
    }

    def pair_for(candidate: tuple[PartSpec, ...]) -> tuple[ReplayResult, ReplayResult]:
        if candidate not in cache:
            cache[candidate] = replay_pair(candidate)
        return cache[candidate]

    if not changed_property(full_v1.to_dict(), full_v2.to_dict(), expected_answer):
        return None

    current = full_parts
    while True:
        shrunk = False
        for index in range(len(current)):
            candidate = current[:index] + current[index + 1 :]
            if not candidate:
                continue
            candidate_v1, candidate_v2 = pair_for(candidate)
            if changed_property(candidate_v1.to_dict(), candidate_v2.to_dict(), expected_answer):
                current = candidate
                shrunk = True
                break
        if not shrunk:
            break

    current_v1, current_v2 = pair_for(current)
    deletions: list[WitnessDeletion] = []
    for index in range(len(current)):
        candidate = current[:index] + current[index + 1 :]
        candidate_v1, candidate_v2 = pair_for(candidate)
        deletions.append(
            WitnessDeletion(
                deleted_index=index,
                remaining_parts=candidate,
                v1=candidate_v1,
                v2=candidate_v2,
            )
        )
    explored = [
        WitnessCandidate(parts=parts, v1=pair[0], v2=pair[1])
        for parts, pair in sorted(
            ((parts, pair) for parts, pair in cache.items() if parts != full_parts),
            key=lambda item: canonical_json([part.to_dict() for part in item[0]]),
        )
    ]
    return WitnessResult(
        parts=current,
        v1=current_v1,
        v2=current_v2,
        deletions=tuple(deletions),
        explored=tuple(explored),
    )
