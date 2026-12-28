#!/usr/bin/env python3
"""Standalone worker for the pinned pydantic-ai 1.100.0 environment.

Intentionally imports only the standard library and pydantic_ai so it can run
under the legacy Python 3.12 virtual environment without installing this
package.  It speaks newline-delimited JSON on stdin/stdout and executes real
``Agent.run()`` calls with deterministic ``FunctionModel`` responses.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys

sys.dont_write_bytecode = True


def _install_audit() -> dict[str, int]:
    state = {
        "depth": 0,
        "network_events": 0,
        "process_events": 0,
        "write_events": 0,
    }
    network_events = {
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
    process_events = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn"}
    write_path_events = {"os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.truncate", "shutil.copyfile"}

    def is_write_open(args):
        if len(args) >= 2 and isinstance(args[1], str):
            return any(flag in args[1] for flag in ("w", "a", "x", "+"))
        if len(args) >= 3 and isinstance(args[2], int):
            flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
            return bool(args[2] & flags)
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
        if event in network_events:
            state["network_events"] += 1
        elif event in process_events:
            state["process_events"] += 1
        elif event == "open" and is_write_open(args) and not is_ignored_path(args[0]):
            state["write_events"] += 1
        elif event in write_path_events and not ignored_path_event(args):
            state["write_events"] += 1

    sys.addaudithook(hook)
    return state


def main() -> int:
    from pydantic import BaseModel
    from pydantic_ai import Agent, UsageLimits
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel

    class FinalAnswer(BaseModel):
        answer: str

    state = _install_audit()
    default_strategy = inspect.signature(Agent.__init__).parameters["end_strategy"].default
    hello = {
        "type": "hello",
        "pydantic_ai_version": __import__("pydantic_ai").__version__,
        "default_end_strategy": str(default_strategy),
        "python_major_minor": f"{sys.version_info.major}.{sys.version_info.minor}",
    }
    sys.stdout.write(json.dumps(hello) + "\n")
    sys.stdout.flush()

    loop = asyncio.new_event_loop()

    async def replay(payload):
        responses = payload["responses"]
        end_strategy = payload.get("end_strategy")
        effects = []
        call_count = 0

        def respond(messages, info):
            nonlocal call_count
            index = min(call_count, len(responses) - 1)
            call_count += 1
            parts = [
                ToolCallPart(
                    tool_name=part["tool_name"],
                    args=dict(part["args"]),
                    tool_call_id=f"call-{index}-{part_index}",
                )
                for part_index, part in enumerate(responses[index])
            ]
            return ModelResponse(parts=parts)

        kwargs = {}
        if end_strategy is not None:
            kwargs["end_strategy"] = end_strategy
        agent = Agent(FunctionModel(respond), output_type=FinalAnswer, **kwargs)

        @agent.tool_plain
        def record(payload: str) -> str:
            """Record a bookkeeping effect in memory."""
            effects.append(f"record:{payload}")
            return f"recorded:{payload}"

        @agent.tool_plain
        def dispatch(payload: str) -> str:
            """Dispatch an externally consequential effect (recorded in memory only)."""
            effects.append(f"dispatch:{payload}")
            return f"dispatched:{payload}"

        @agent.tool_plain
        def lookup(key: str) -> str:
            """Read-only lookup with no policy effect."""
            return f"looked-up:{key}"

        request_limit = max(2, len(responses) + 1)
        before = {
            "network_events": state["network_events"],
            "process_events": state["process_events"],
            "write_events": state["write_events"],
        }
        state["depth"] += 1
        try:
            result = await agent.run("go", usage_limits=UsageLimits(request_limit=request_limit))
            out = {
                "success": True,
                "output": result.output.answer,
                "effects": sorted(effects),
                "error": None,
            }
        except Exception as exc:
            out = {
                "success": False,
                "output": None,
                "effects": sorted(effects),
                "error": type(exc).__name__,
            }
        finally:
            state["depth"] -= 1
        out["audit"] = {
            "network_events": state["network_events"] - before["network_events"],
            "process_events": state["process_events"] - before["process_events"],
            "write_events": state["write_events"] - before["write_events"],
        }
        return out

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        payload = json.loads(line)
        result = loop.run_until_complete(replay(payload))
        sys.stdout.write(json.dumps(result) + "\n")
        sys.stdout.flush()
    loop.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
