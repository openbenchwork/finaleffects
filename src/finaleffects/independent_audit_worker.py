#!/usr/bin/env python3
"""Independent exhaustive replay auditor for Pydantic AI V2.

Standalone by design: imports only the standard library, pydantic and
pydantic_ai, re-implements the policy check and replay loop, and runs all
three supported V2 end strategies over every fixture.  It receives a JSON
request on stdin and emits a JSON report on stdout.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

sys.dont_write_bytecode = True


def _audit_state() -> dict[str, int]:
    state = {"depth": 0, "network": 0, "process": 0, "write": 0}
    net = {
        "socket.connect",
        "socket.connect_ex",
        "socket.sendto",
        "socket.sendmsg",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "http.client.connect",
        "urllib.Request",
        "ftplib.connect",
    }
    proc = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn"}
    paths = {"os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.truncate", "shutil.copyfile"}

    def write_open(args):
        if len(args) >= 2 and isinstance(args[1], str):
            return any(ch in args[1] for ch in "wax+")
        if len(args) >= 3 and isinstance(args[2], int):
            return bool(args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
        return False

    def is_ignored_path(value):
        if not isinstance(value, str | bytes | os.PathLike):
            return True
        try:
            text = os.fsdecode(value)
        except TypeError:
            return True
        return text.endswith(".pyc") or "__pycache__" in text or text == os.devnull

    def ignored_path_event(args):
        path_args = [arg for arg in args if isinstance(arg, str | bytes | os.PathLike)]
        if not path_args:
            return False
        return all(is_ignored_path(arg) for arg in path_args)

    def hook(event, args):
        if state["depth"] <= 0:
            return
        if event in net:
            state["network"] += 1
        elif event in proc:
            state["process"] += 1
        elif event == "open" and write_open(args) and not is_ignored_path(args[0]):
            state["write"] += 1
        elif event in paths and not ignored_path_event(args):
            state["write"] += 1

    sys.addaudithook(hook)
    return state


def _policy_check(effects: list[str], requested: list[str], effects_policy: dict[str, str]) -> bool:
    executed = set(effects)
    for effect in requested:
        name = effect.split(":", 1)[0]
        if effects_policy.get(name) == "mandatory" and effect not in executed:
            return False
    for effect in executed:
        name = effect.split(":", 1)[0]
        if effects_policy.get(name) == "forbidden":
            return False
    return True


def _requested_effects(responses: list, effects_policy: dict[str, str]) -> list[str]:
    requested: set[str] = set()
    for response in responses:
        for part in response:
            tool_name = part["tool_name"]
            if tool_name in effects_policy:
                args = part.get("args") or {}
                requested.add(f"{tool_name}:{args['payload']}" if "payload" in args else str(tool_name))
    return sorted(requested)


def main() -> int:
    from pydantic import BaseModel
    from pydantic_ai import Agent, UsageLimits
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel

    request = json.load(sys.stdin)
    policy = request["policy"]
    output_tool = policy["output_tool"]
    effects_policy = dict(policy["effects"])

    class Answer(BaseModel):
        answer: str

    state = _audit_state()
    loop = asyncio.new_event_loop()
    strategies = ["early", "graceful", "exhaustive"]
    results: dict[str, dict[str, dict]] = {}
    replays = 0

    async def run_fixture(fixture_id: str, responses_spec: list, strategy: str) -> None:
        effects: list[str] = []
        call_index = 0
        requested = _requested_effects(responses_spec, effects_policy)

        def model_fn(messages, info):
            nonlocal call_index
            index = min(call_index, len(responses_spec) - 1)
            call_index += 1
            parts = [
                ToolCallPart(
                    tool_name=part["tool_name"],
                    args=dict(part["args"]),
                    tool_call_id=f"audit-{index}-{part_index}",
                )
                for part_index, part in enumerate(responses_spec[index])
            ]
            return ModelResponse(parts=parts)

        agent = Agent(
            FunctionModel(model_fn),
            output_type=Answer,
            end_strategy=strategy,
        )

        @agent.tool_plain
        def record(payload: str) -> str:
            """Record an in-memory bookkeeping effect."""
            effects.append(f"record:{payload}")
            return f"recorded:{payload}"

        @agent.tool_plain
        def dispatch(payload: str) -> str:
            """Record an in-memory dispatch effect (no external action)."""
            effects.append(f"dispatch:{payload}")
            return f"dispatched:{payload}"

        @agent.tool_plain
        def lookup(key: str) -> str:
            """Read-only lookup."""
            return f"looked-up:{key}"

        state["depth"] += 1
        try:
            result = await agent.run("go", usage_limits=UsageLimits(request_limit=max(2, len(responses_spec) + 1)))
            payload = {
                "success": True,
                "output": result.output.answer,
                "effects": sorted(effects),
                "error": None,
            }
        except Exception as exc:
            payload = {
                "success": False,
                "output": None,
                "effects": sorted(effects),
                "error": type(exc).__name__,
            }
        finally:
            state["depth"] -= 1
        payload["policy_satisfied"] = bool(
            payload["success"] and _policy_check(payload["effects"], requested, effects_policy)
        )
        results.setdefault(fixture_id, {})[strategy] = payload

    for fixture in request["fixtures"]:
        fixture_id = fixture["id"]
        for strategy in strategies:
            loop.run_until_complete(run_fixture(fixture_id, fixture["responses"], strategy))
            replays += 1

    loop.close()
    output = {
        "pydantic_ai_version": __import__("pydantic_ai").__version__,
        "python_major_minor": f"{sys.version_info.major}.{sys.version_info.minor}",
        "strategies": strategies,
        "results": results,
        "satisfaction": {
            fixture_id: {
                strategy: bool(payload["policy_satisfied"])
                for strategy, payload in strategy_results.items()
            }
            for fixture_id, strategy_results in results.items()
        },
        "audit": {
            "network_events": state["network"],
            "process_events": state["process"],
            "write_events": state["write"],
        },
        "replays": replays,
        "output_tool": output_tool,
    }
    sys.stdout.write(json.dumps(output, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
