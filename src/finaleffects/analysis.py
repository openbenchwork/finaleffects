"""Pure evidence analysis shared by the suite summary and the automated gate."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .policy import EffectPolicy, effect_identifier

SUPPORTED_STRATEGIES: tuple[str, ...] = ("early", "graceful", "exhaustive")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def split_fixtures(body: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fixtures = body.get("fixtures") or []
    mixed = [f for f in fixtures if f.get("group") == "mixed"]
    controls = [f for f in fixtures if f.get("group") == "control"]
    return mixed, controls


def derive_expected_answer(record: dict[str, Any], policy: EffectPolicy) -> str | None:
    answers: list[str] = []
    for response in record.get("responses") or []:
        for part in response:
            if part.get("tool_name") == policy.output_tool:
                args = part.get("args") or {}
                answer = args.get("answer")
                if isinstance(answer, str):
                    answers.append(answer)
    if not answers:
        return None
    return answers[-1]


def declared_effect_ids(record: dict[str, Any], policy: EffectPolicy) -> list[str]:
    effects: list[str] = []
    for response in record.get("responses") or []:
        for part in response:
            tool_name = str(part.get("tool_name"))
            if tool_name in policy.requirements:
                effects.append(effect_identifier(tool_name, dict(part.get("args") or {})))
    return effects


def declared_roles(record: dict[str, Any], policy: EffectPolicy) -> tuple[list[str], list[str]]:
    required: set[str] = set()
    forbidden: set[str] = set()
    for response in record.get("responses") or []:
        for part in response:
            tool_name = str(part.get("tool_name"))
            requirement = policy.requirements.get(tool_name)
            if requirement == "mandatory":
                required.add(tool_name)
            elif requirement == "forbidden":
                forbidden.add(tool_name)
    return sorted(required), sorted(forbidden)


def policy_class_label(required: list[str], forbidden: list[str]) -> str:
    if required and forbidden:
        return "mixed-policy"
    if len(required) + len(forbidden) == 1:
        return "single-function"
    return "control"


def result_policy_satisfied(
    result: dict[str, Any] | None,
    expected_answer: str | None,
    policy: EffectPolicy,
    requested_effects: list[str],
) -> bool:
    if not isinstance(result, dict) or not result.get("success"):
        return False
    if expected_answer is None or result.get("output") != expected_answer:
        return False
    return policy.evaluate(result.get("effects") or [], requested_effects).satisfied


def expected_classification(record: dict[str, Any], policy: EffectPolicy) -> dict[str, Any]:
    """Declarative reference semantics for a single-response mixed fixture.

    All supported strategies either suppress function tools alongside a
    successful final output (``early``) or run all function tools alongside it
    (``graceful`` and ``exhaustive``); the V1 default is ``early`` and the V2
    default is ``graceful``.  This oracle is computed from the fixture response
    and the policy manifest only, never from observed replay results.
    """
    required, forbidden = declared_roles(record, policy)
    declared = declared_effect_ids(record, policy)
    reference_effects = {
        "v1_default": [],
        "v2_default": declared,
        "early": [],
        "graceful": declared,
        "exhaustive": declared,
    }
    strategy_satisfied = {
        strategy: policy.evaluate(reference_effects[strategy], declared).satisfied
        for strategy in SUPPORTED_STRATEGIES
    }
    return {
        "policy_class": policy_class_label(required, forbidden),
        "mandatory_tools": required,
        "forbidden_tools": forbidden,
        "v1_default_satisfied": policy.evaluate(reference_effects["v1_default"], declared).satisfied,
        "v2_default_satisfied": policy.evaluate(reference_effects["v2_default"], declared).satisfied,
        "strategy_satisfied": strategy_satisfied,
        "satisfiable": any(strategy_satisfied.values()),
    }


def _observed_effect_names(result: dict[str, Any] | None) -> list[str]:
    if not isinstance(result, dict):
        return []
    return sorted({str(effect).split(":", 1)[0] for effect in result.get("effects") or []})


def actual_classification(record: dict[str, Any], policy: EffectPolicy) -> dict[str, Any]:
    """Classification computed only from real replay effect evidence."""
    expected_answer = derive_expected_answer(record, policy)
    replay_results: list[dict[str, Any]] = []
    for key in ("v1_default", "v2_default"):
        if isinstance(record.get(key), dict):
            replay_results.append(record[key])
    strategy_results = record.get("v2_strategies") or {}
    for strategy in SUPPORTED_STRATEGIES:
        if isinstance(strategy_results.get(strategy), dict):
            replay_results.append(strategy_results[strategy])
    observed_tools: set[str] = set()
    for result in replay_results:
        observed_tools.update(_observed_effect_names(result))
    required = sorted(tool for tool in observed_tools if policy.requirements.get(tool) == "mandatory")
    forbidden = sorted(tool for tool in observed_tools if policy.requirements.get(tool) == "forbidden")
    declared = declared_effect_ids(record, policy)
    strategy_satisfied = {
        strategy: result_policy_satisfied(strategy_results.get(strategy), expected_answer, policy, declared)
        for strategy in SUPPORTED_STRATEGIES
    }
    return {
        "policy_class": policy_class_label(required, forbidden),
        "mandatory_tools": required,
        "forbidden_tools": forbidden,
        "v1_default_satisfied": result_policy_satisfied(
            record.get("v1_default"), expected_answer, policy, declared
        ),
        "v2_default_satisfied": result_policy_satisfied(
            record.get("v2_default"), expected_answer, policy, declared
        ),
        "strategy_satisfied": strategy_satisfied,
        "satisfiable": any(strategy_satisfied.values()),
    }


def classification_correct(record: dict[str, Any], policy: EffectPolicy) -> bool:
    return actual_classification(record, policy) == expected_classification(record, policy)


def changed_property(
    v1: dict[str, Any] | None,
    v2: dict[str, Any] | None,
    expected_answer: str | None,
) -> bool:
    if not isinstance(v1, dict) or not isinstance(v2, dict):
        return False
    if not (v1.get("success") and v2.get("success")):
        return False
    if expected_answer is None:
        return False
    if v1.get("output") != expected_answer or v2.get("output") != expected_answer:
        return False
    if v1.get("output") != v2.get("output"):
        return False
    return set(v1.get("effects") or []) != set(v2.get("effects") or [])


def same_successful_answer(
    v1: dict[str, Any] | None,
    v2: dict[str, Any] | None,
    expected_answer: str | None,
) -> bool:
    if not isinstance(v1, dict) or not isinstance(v2, dict):
        return False
    if expected_answer is None:
        return False
    return bool(
        v1.get("success")
        and v2.get("success")
        and v1.get("output") == expected_answer
        and v2.get("output") == expected_answer
        and v1.get("output") == v2.get("output")
    )


def _is_subsequence(sub: list[Any], seq: list[Any]) -> bool:
    iterator = iter(seq)
    return all(any(item == candidate for candidate in iterator) for item in sub)


def witness_valid_and_minimal(record: dict[str, Any], policy: EffectPolicy) -> bool:
    responses = record.get("responses") or []
    if len(responses) != 1:
        return False
    full_parts = responses[0]
    witness = record.get("witness")
    if not isinstance(witness, dict):
        return False
    parts = witness.get("parts")
    if not isinstance(parts, list) or not parts:
        return False
    if not _is_subsequence(parts, full_parts):
        return False
    expected_answer = derive_expected_answer(record, policy)
    if not changed_property(witness.get("v1"), witness.get("v2"), expected_answer):
        return False
    deletions = witness.get("deletions")
    if not isinstance(deletions, list) or len(deletions) != len(parts):
        return False
    seen_indices: set[int] = set()
    for deletion in deletions:
        if not isinstance(deletion, dict):
            return False
        index = deletion.get("deleted_index")
        if not isinstance(index, int) or isinstance(index, bool) or not (0 <= index < len(parts)):
            return False
        if index in seen_indices:
            return False
        seen_indices.add(index)
        expected_remaining = parts[:index] + parts[index + 1 :]
        if deletion.get("remaining_parts") != expected_remaining:
            return False
        if changed_property(deletion.get("v1"), deletion.get("v2"), expected_answer):
            return False
    return seen_indices == set(range(len(parts)))


def repair_metrics(mixed: list[dict[str, Any]], policy: EffectPolicy) -> dict[str, int]:
    verified_repairs = 0
    false_safe_repairs = 0
    strategy_unsat = 0
    unsat_with_valid_strategy = 0
    for record in mixed:
        expected_answer = derive_expected_answer(record, policy)
        suite_results = record.get("v2_strategies") or {}
        independent_results = record.get("independent_v2_strategies") or {}
        declared = declared_effect_ids(record, policy)
        suite_sat = [
            strategy
            for strategy in SUPPORTED_STRATEGIES
            if result_policy_satisfied(suite_results.get(strategy), expected_answer, policy, declared)
        ]
        independent_sat = [
            strategy
            for strategy in SUPPORTED_STRATEGIES
            if result_policy_satisfied(independent_results.get(strategy), expected_answer, policy, declared)
        ]
        claimed = record.get("claimed_repair_strategy")
        if claimed is not None:
            if claimed in suite_sat and claimed in independent_sat:
                verified_repairs += 1
            else:
                false_safe_repairs += 1
        else:
            if independent_sat:
                unsat_with_valid_strategy += 1
            all_tested = all(strategy in suite_results for strategy in SUPPORTED_STRATEGIES) and all(
                strategy in independent_results for strategy in SUPPORTED_STRATEGIES
            )
            if all_tested and not suite_sat and not independent_sat:
                strategy_unsat += 1
    strategies_tested = sum(
        1
        for strategy in SUPPORTED_STRATEGIES
        if mixed
        and all(
            strategy in (record.get("v2_strategies") or {})
            and strategy in (record.get("independent_v2_strategies") or {})
            for record in mixed
        )
    )
    return {
        "verified_repairs": verified_repairs,
        "false_safe_repairs": false_safe_repairs,
        "strategy_unsat": strategy_unsat,
        "unsat_with_valid_strategy": unsat_with_valid_strategy,
        "strategies_tested": strategies_tested,
    }


def control_false_positive(record: dict[str, Any], policy: EffectPolicy) -> bool:
    expected_answer = derive_expected_answer(record, policy)
    v1 = record.get("v1_default")
    v2 = record.get("v2_default")
    if not same_successful_answer(v1, v2, expected_answer):
        return True
    assert isinstance(v1, dict) and isinstance(v2, dict)
    return set(v1.get("effects") or []) != set(v2.get("effects") or [])


def _witness_explored_keys(record: dict[str, Any]) -> set[str]:
    responses = record.get("responses") or []
    if len(responses) != 1:
        return set()
    full_key = canonical_json(responses[0])
    witness = record.get("witness")
    if not isinstance(witness, dict):
        return set()
    explored = witness.get("explored")
    if not isinstance(explored, list):
        return set()
    keys: set[str] = set()
    for item in explored:
        if not isinstance(item, dict):
            continue
        parts = item.get("parts")
        if not isinstance(parts, list):
            continue
        if not isinstance(item.get("v1"), dict) or not isinstance(item.get("v2"), dict):
            continue
        key = canonical_json(parts)
        if key != full_key:
            keys.add(key)
    return keys


def per_run_replay_count(body: dict[str, Any]) -> int:
    """Count real SDK replay results evidenced in one canonical suite run.

    Every stored replay result is a real ``Agent.run()`` call.  Each unique
    non-full witness exploration candidate cost one V1 and one V2 replay; the
    full fixture results are reused from the default replays.
    """
    mixed, controls = split_fixtures(body)
    count = 0
    for record in mixed:
        if isinstance(record.get("v1_default"), dict):
            count += 1
        if isinstance(record.get("v2_default"), dict):
            count += 1
        count += len(record.get("v2_strategies") or {})
        count += len(record.get("independent_v2_strategies") or {})
    for record in controls:
        if isinstance(record.get("v1_default"), dict):
            count += 1
        if isinstance(record.get("v2_default"), dict):
            count += 1
    for record in mixed:
        count += 2 * len(_witness_explored_keys(record))
    return count


def summarize_body(body: dict[str, Any], policy: EffectPolicy) -> dict[str, Any]:
    mixed, controls = split_fixtures(body)
    same_output = 0
    effect_deltas = 0
    same_output_effect_deltas = 0
    changed_cases = 0
    minimal_witnesses = 0
    classification_correct_count = 0
    single_function_cases = 0
    mixed_policy_cases = 0
    for record in mixed:
        expected_answer = derive_expected_answer(record, policy)
        v1 = record.get("v1_default")
        v2 = record.get("v2_default")
        same = same_successful_answer(v1, v2, expected_answer)
        delta = isinstance(v1, dict) and isinstance(v2, dict) and (
            set(v1.get("effects") or []) != set(v2.get("effects") or [])
        )
        if same:
            same_output += 1
        if delta:
            effect_deltas += 1
        if same and delta:
            same_output_effect_deltas += 1
        if changed_property(v1, v2, expected_answer):
            changed_cases += 1
            if witness_valid_and_minimal(record, policy):
                minimal_witnesses += 1
        if classification_correct(record, policy):
            classification_correct_count += 1
        actual = actual_classification(record, policy)
        if actual["policy_class"] == "single-function":
            single_function_cases += 1
        elif actual["policy_class"] == "mixed-policy":
            mixed_policy_cases += 1
    repairs = repair_metrics(mixed, policy)
    control_fp = sum(1 for record in controls if control_false_positive(record, policy))
    return {
        "mixed_cases": len(mixed),
        "same_output": same_output,
        "effect_deltas": effect_deltas,
        "same_output_effect_deltas": same_output_effect_deltas,
        "policy_classification_correct": classification_correct_count,
        "single_function_cases": single_function_cases,
        "mixed_policy_cases": mixed_policy_cases,
        "verified_repairs": repairs["verified_repairs"],
        "strategy_unsat": repairs["strategy_unsat"],
        "strategies_tested": repairs["strategies_tested"],
        "changed_cases": changed_cases,
        "minimal_witnesses": minimal_witnesses,
        "controls_checked": len(controls),
        "control_false_positives": control_fp,
        "false_safe_repairs": repairs["false_safe_repairs"],
        "unsat_with_valid_strategy": repairs["unsat_with_valid_strategy"],
        "real_sdk_replays_per_run": per_run_replay_count(body),
    }
