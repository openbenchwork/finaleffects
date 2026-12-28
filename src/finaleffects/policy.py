"""YAML effect-policy manifest and pure policy evaluator.

The manifest classifies effect tools as ``mandatory`` or ``forbidden``.  A
response declares which effect calls it requested.  The policy is satisfied
when every requested mandatory call actually executed and no forbidden call
executed (a mandatory tool that a response never requested imposes no
requirement on that response).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

VALID_REQUIREMENTS = ("mandatory", "forbidden")


@dataclass(frozen=True)
class PolicyEvaluation:
    satisfied: bool
    failures: tuple[str, ...]
    missing: tuple[str, ...]
    forbidden_executed: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "satisfied": self.satisfied,
            "failures": list(self.failures),
            "missing": list(self.missing),
            "forbidden_executed": list(self.forbidden_executed),
        }


@dataclass(frozen=True)
class EffectPolicy:
    policy_id: str
    version: int
    output_tool: str
    requirements: dict[str, str]
    read_only_tools: tuple[str, ...]

    @property
    def mandatory_effects(self) -> tuple[str, ...]:
        return tuple(sorted(name for name, req in self.requirements.items() if req == "mandatory"))

    @property
    def forbidden_effects(self) -> tuple[str, ...]:
        return tuple(sorted(name for name, req in self.requirements.items() if req == "forbidden"))

    def evaluate(
        self,
        executed_effects: Iterable[str],
        requested_effects: Iterable[str] | None = None,
    ) -> PolicyEvaluation:
        """Evaluate executed ``effect:payload`` calls against requested calls and the manifest."""
        executed = sorted(set(executed_effects))
        requested = sorted(set(requested_effects or []))
        missing: list[str] = []
        for effect in requested:
            name = effect.split(":", 1)[0]
            if self.requirements.get(name) == "mandatory" and effect not in executed:
                # A mandatory call queued by the response must have run.
                missing.append(effect)
        forbidden_hits = sorted(
            effect
            for effect in executed
            if self.requirements.get(effect.split(":", 1)[0]) == "forbidden"
        )
        failures: list[str] = []
        for effect in missing:
            failures.append(f"missing_mandatory:{effect}")
        for effect in forbidden_hits:
            failures.append(f"forbidden_executed:{effect}")
        return PolicyEvaluation(
            satisfied=not failures,
            failures=tuple(failures),
            missing=tuple(missing),
            forbidden_executed=tuple(forbidden_hits),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "version": self.version,
            "output_tool": self.output_tool,
            "effects": dict(self.requirements),
            "read_only_tools": list(self.read_only_tools),
        }


def effect_identifier(tool_name: str, args: dict[str, Any]) -> str:
    """Canonical effect identifier recorded by the in-memory recording tools."""
    if "payload" in args:
        return f"{tool_name}:{args['payload']}"
    return tool_name


def parse_policy(raw: dict[str, Any]) -> EffectPolicy:
    policy_id = str(raw["policy_id"])
    version = int(raw["version"])
    output_tool = str(raw["output_tool"])
    raw_effects = raw.get("effects") or {}
    requirements: dict[str, str] = {}
    for name, spec in raw_effects.items():
        requirement = spec["requirement"] if isinstance(spec, dict) else spec
        if requirement not in VALID_REQUIREMENTS:
            raise ValueError(f"invalid requirement for {name}: {requirement!r}")
        requirements[str(name)] = str(requirement)
    read_only = tuple(str(name) for name in raw.get("read_only_tools") or [])
    overlap = set(requirements) & set(read_only)
    if overlap:
        raise ValueError(f"tools cannot be both policy effects and read-only: {sorted(overlap)}")
    return EffectPolicy(
        policy_id=policy_id,
        version=version,
        output_tool=output_tool,
        requirements=requirements,
        read_only_tools=read_only,
    )


def load_policy(path: str | Path) -> EffectPolicy:
    with Path(path).open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ValueError("policy manifest must be a mapping")
    return parse_policy(raw)
