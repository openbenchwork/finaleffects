"""End-to-end deterministic experiment suite for finaleffects."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .analysis import (
    SUPPORTED_STRATEGIES,
    canonical_sha256,
    declared_effect_ids,
    summarize_body,
)
from .audit import add_delta, empty_delta
from .fixtures import Fixture, PartSpec, load_jsonl
from .policy import EffectPolicy, load_policy
from .replay import (
    LegacyReplayClient,
    ReplayRequest,
    ReplayResult,
    V2ReplayEngine,
    default_v1_python,
    inspect_v2_default_strategy,
    python_major_minor,
)
from .witness import WitnessResult, minimize_witness


def _parts_to_record(parts: tuple[PartSpec, ...]) -> list[dict[str, Any]]:
    return [part.to_dict() for part in parts]


def _responses_to_record(fixture: Fixture) -> list[list[dict[str, Any]]]:
    return [[part.to_dict() for part in response] for response in fixture.responses]


def _witness_to_record(witness: WitnessResult | None) -> dict[str, Any] | None:
    if witness is None:
        return None
    return {
        "parts": _parts_to_record(witness.parts),
        "v1": witness.v1.to_dict(),
        "v2": witness.v2.to_dict(),
        "deletions": [
            {
                "deleted_index": deletion.deleted_index,
                "remaining_parts": _parts_to_record(deletion.remaining_parts),
                "v1": deletion.v1.to_dict(),
                "v2": deletion.v2.to_dict(),
            }
            for deletion in witness.deletions
        ],
        "explored": [
            {
                "parts": _parts_to_record(candidate.parts),
                "v1": candidate.v1.to_dict(),
                "v2": candidate.v2.to_dict(),
            }
            for candidate in witness.explored
        ],
    }


def _strategy_result_satisfies(
    result: ReplayResult,
    expected_answer: str,
    policy: EffectPolicy,
    requested_effects: list[str],
) -> bool:
    return bool(
        result.success
        and result.output == expected_answer
        and policy.evaluate(result.effects, requested_effects).satisfied
    )


def _run_independent_audit(
    mixed: list[Fixture],
    policy: EffectPolicy,
    independent_worker: Path,
) -> dict[str, Any]:
    payload = {
        "policy": {
            "output_tool": policy.output_tool,
            "effects": dict(policy.requirements),
        },
        "fixtures": [
            {
                "id": fixture.id,
                "responses": [
                    [{"tool_name": part.tool_name, "args": dict(part.args)} for part in response]
                    for response in fixture.responses
                ],
            }
            for fixture in mixed
        ],
    }
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, str(independent_worker)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"independent audit worker failed: {proc.stderr[-2000:]}")
    output = json.loads(proc.stdout.strip().splitlines()[-1])
    return output


def run_once(
    root: str | Path,
    v1_python: str | Path | None = None,
    worker_path: str | Path | None = None,
    independent_worker_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run the full experiment once and return the canonical report body."""
    root = Path(root).resolve()
    fixtures_dir = root / "fixtures"
    mixed = load_jsonl(fixtures_dir / "responses.jsonl")
    controls = load_jsonl(fixtures_dir / "controls.jsonl")
    policy = load_policy(fixtures_dir / "policy.yaml")

    package_dir = Path(__file__).resolve().parent
    independent_worker = (
        Path(independent_worker_path) if independent_worker_path else package_dir / "independent_audit_worker.py"
    )
    legacy_python = Path(v1_python) if v1_python else default_v1_python(root)

    ledger = {
        "v1_default": 0,
        "v2_default": 0,
        "v2_strategies": 0,
        "witness": 0,
        "independent_v2_strategies": 0,
    }
    audit_v2 = empty_delta()
    audit_v1 = empty_delta()

    engine = V2ReplayEngine()
    legacy = LegacyReplayClient(legacy_python, worker_path)
    try:
        v1_version = legacy.pydantic_ai_version
        v1_default_strategy = legacy.default_end_strategy
        v2_default_strategy = inspect_v2_default_strategy()
        v2_version = __import__("pydantic_ai").__version__

        def replay_v1(
            responses: tuple[tuple[PartSpec, ...], ...],
            end_strategy: str | None,
            phase: str,
        ) -> ReplayResult:
            result = legacy.replay(ReplayRequest(responses=responses, end_strategy=end_strategy))
            ledger[phase] += 1
            add_delta(audit_v1, result.audit)
            return result

        def replay_v2(
            responses: tuple[tuple[PartSpec, ...], ...],
            end_strategy: str | None,
            phase: str,
        ) -> ReplayResult:
            result = engine.replay(ReplayRequest(responses=responses, end_strategy=end_strategy))
            ledger[phase] += 1
            add_delta(audit_v2, result.audit)
            return result

        v1_defaults: dict[str, ReplayResult] = {}
        v2_defaults: dict[str, ReplayResult] = {}
        for fixture in mixed + controls:
            v1_defaults[fixture.id] = replay_v1(fixture.responses, None, "v1_default")
            v2_defaults[fixture.id] = replay_v2(fixture.responses, None, "v2_default")

        strategy_results: dict[str, dict[str, ReplayResult]] = {}
        for fixture in mixed:
            per_strategy: dict[str, ReplayResult] = {}
            for strategy in SUPPORTED_STRATEGIES:
                per_strategy[strategy] = replay_v2(fixture.responses, strategy, "v2_strategies")
            strategy_results[fixture.id] = per_strategy

        witness_results: dict[str, WitnessResult | None] = {}
        for fixture in mixed:
            if len(fixture.responses) != 1:
                raise ValueError(f"mixed fixture must have exactly one response: {fixture.id}")
            full_parts = fixture.responses[0]
            full_v1 = v1_defaults[fixture.id]
            full_v2 = v2_defaults[fixture.id]

            def replay_pair(
                candidate: tuple[PartSpec, ...],
            ) -> tuple[ReplayResult, ReplayResult]:
                responses = (candidate,)
                return (
                    replay_v1(responses, None, "witness"),
                    replay_v2(responses, None, "witness"),
                )

            witness_results[fixture.id] = minimize_witness(
                full_parts=full_parts,
                full_v1=full_v1,
                full_v2=full_v2,
                expected_answer=fixture.expected_answer,
                replay_pair=replay_pair,
            )
    finally:
        engine.close()
        legacy.close()

    independent = _run_independent_audit(mixed, policy, independent_worker)
    ledger["independent_v2_strategies"] = int(independent["replays"])
    audit_independent = independent["audit"]
    if independent["strategies"] != list(SUPPORTED_STRATEGIES):
        raise RuntimeError(f"independent audit strategies mismatch: {independent['strategies']!r}")
    if independent["pydantic_ai_version"] != v2_version:
        raise RuntimeError(
            f"independent audit version mismatch: {independent['pydantic_ai_version']} != {v2_version}"
        )
    for fixture in mixed:
        if fixture.id not in independent["results"]:
            raise RuntimeError(f"independent audit missing fixture {fixture.id}")
        for strategy in SUPPORTED_STRATEGIES:
            if strategy not in independent["results"][fixture.id]:
                raise RuntimeError(f"independent audit missing {fixture.id}/{strategy}")

    mixed_records: list[dict[str, Any]] = []
    for fixture in mixed:
        requested_effects = declared_effect_ids({"responses": _responses_to_record(fixture)}, policy)
        claimed: str | None = None
        for strategy in SUPPORTED_STRATEGIES:
            if _strategy_result_satisfies(
                strategy_results[fixture.id][strategy], fixture.expected_answer, policy, requested_effects
            ):
                claimed = strategy
                break
        independent_strategies = {}
        for strategy in SUPPORTED_STRATEGIES:
            raw = independent["results"][fixture.id][strategy]
            independent_strategies[strategy] = {
                "success": bool(raw["success"]),
                "output": raw["output"],
                "effects": sorted(raw["effects"]),
                "error": raw["error"],
            }
        mixed_records.append(
            {
                "id": fixture.id,
                "group": fixture.group,
                "category": fixture.category,
                "variant": fixture.variant,
                "expected_answer": fixture.expected_answer,
                "responses": _responses_to_record(fixture),
                "v1_default": v1_defaults[fixture.id].to_dict(),
                "v2_default": v2_defaults[fixture.id].to_dict(),
                "v2_strategies": {
                    strategy: strategy_results[fixture.id][strategy].to_dict()
                    for strategy in SUPPORTED_STRATEGIES
                },
                "independent_v2_strategies": independent_strategies,
                "claimed_repair_strategy": claimed,
                "witness": _witness_to_record(witness_results[fixture.id]),
            }
        )

    control_records: list[dict[str, Any]] = []
    for fixture in controls:
        control_records.append(
            {
                "id": fixture.id,
                "group": fixture.group,
                "category": fixture.category,
                "variant": fixture.variant,
                "expected_answer": fixture.expected_answer,
                "responses": _responses_to_record(fixture),
                "v1_default": v1_defaults[fixture.id].to_dict(),
                "v2_default": v2_defaults[fixture.id].to_dict(),
            }
        )

    audit_total = empty_delta()
    add_delta(audit_total, audit_v2)
    add_delta(audit_total, audit_v1)
    add_delta(audit_total, audit_independent)

    body: dict[str, Any] = {
        "schema_version": 1,
        "project": "finaleffects",
        "versions": {
            "pydantic_ai_v1": v1_version,
            "pydantic_ai_v2": v2_version,
            "python": python_major_minor(),
            "v1_default_end_strategy": v1_default_strategy,
            "v2_default_end_strategy": v2_default_strategy,
        },
        "policy": policy.to_dict(),
        "strategies": list(SUPPORTED_STRATEGIES),
        "fixtures": mixed_records + control_records,
        "replay_counts": ledger,
        "audit": audit_total,
    }
    body["summary"] = summarize_body(body, policy)
    return body


def write_report(path: str | Path, report: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def run_suite(
    root: str | Path,
    runs: int = 3,
    v1_python: str | Path | None = None,
    worker_path: str | Path | None = None,
    independent_worker_path: str | Path | None = None,
) -> dict[str, Any]:
    """Repeat the full suite ``runs`` times and return the report with repeatability hashes."""
    bodies = [
        run_once(
            root,
            v1_python=v1_python,
            worker_path=worker_path,
            independent_worker_path=independent_worker_path,
        )
        for _ in range(runs)
    ]
    hashes = [canonical_sha256(body) for body in bodies]
    report = dict(bodies[0])
    report["repeatability"] = {
        "runs": runs,
        "canonical_hashes": hashes,
        "distinct_report_hashes": len(set(hashes)),
    }
    return report
