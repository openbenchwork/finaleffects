"""Real Pydantic AI replay engines (V2 in-process, V1 via pinned worker)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from .audit import AuditWindow
from .fixtures import PartSpec

SUPPORTED_STRATEGIES: tuple[str, ...] = ("early", "graceful", "exhaustive")


class FinalAnswer(BaseModel):
    answer: str


@dataclass(frozen=True)
class ReplayResult:
    success: bool
    output: str | None
    effects: tuple[str, ...]
    error: str | None
    audit: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "output": self.output,
            "effects": list(self.effects),
            "error": self.error,
        }


@dataclass(frozen=True)
class ReplayRequest:
    responses: tuple[tuple[PartSpec, ...], ...]
    end_strategy: str | None  # None means "do not pass end_strategy; use runtime default"


class ReplayBackend(Protocol):
    def replay(self, request: ReplayRequest) -> ReplayResult: ...


def _responses_to_worker_payload(responses: tuple[tuple[PartSpec, ...], ...]) -> list[list[dict[str, Any]]]:
    return [[{"tool_name": part.tool_name, "args": dict(part.args)} for part in response] for response in responses]


def _worker_payload_to_responses(payload: list[list[dict[str, Any]]]) -> tuple[tuple[PartSpec, ...], ...]:
    return tuple(
        tuple(PartSpec(tool_name=str(part["tool_name"]), args=dict(part["args"])) for part in response)
        for response in payload
    )


class V2ReplayEngine:
    """Runs real pydantic-ai V2 ``Agent.run()`` with deterministic FunctionModel responses."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()

    def close(self) -> None:
        self._loop.close()

    def __enter__(self) -> V2ReplayEngine:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def replay(self, request: ReplayRequest) -> ReplayResult:
        return self._loop.run_until_complete(self._replay(request))

    async def _replay(self, request: ReplayRequest) -> ReplayResult:
        from pydantic_ai import Agent, UsageLimits
        from pydantic_ai.messages import ModelResponse, ToolCallPart
        from pydantic_ai.models.function import FunctionModel

        effects: list[str] = []
        responses = request.responses
        call_count = 0

        def respond(messages: Any, info: Any) -> ModelResponse:
            nonlocal call_count
            index = min(call_count, len(responses) - 1)
            call_count += 1
            parts = [
                ToolCallPart(
                    tool_name=part.tool_name,
                    args=dict(part.args),
                    tool_call_id=f"call-{index}-{part_index}",
                )
                for part_index, part in enumerate(responses[index])
            ]
            return ModelResponse(parts=parts)

        agent_kwargs: dict[str, Any] = {}
        if request.end_strategy is not None:
            agent_kwargs["end_strategy"] = request.end_strategy
        agent = Agent(
            FunctionModel(respond),
            output_type=FinalAnswer,
            **agent_kwargs,
        )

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
        success = False
        output: str | None = None
        error: str | None = None
        with AuditWindow() as window:
            try:
                result = await agent.run("go", usage_limits=UsageLimits(request_limit=request_limit))
                success = True
                output = result.output.answer
            except Exception as exc:  # error class is deterministic evidence
                error = type(exc).__name__
        return ReplayResult(
            success=success,
            output=output,
            effects=tuple(sorted(effects)),
            error=error,
            audit=window.delta,
        )


class LegacyReplayClient:
    """Client for the standalone worker running pinned pydantic-ai 1.100.0 in Python 3.12."""

    def __init__(self, python_executable: str | Path, worker_path: str | Path | None = None) -> None:
        self._worker_path = Path(worker_path) if worker_path else Path(__file__).with_name("legacy_worker.py")
        env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self._proc = subprocess.Popen(
            [str(python_executable), "-u", str(self._worker_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        assert self._proc.stdout is not None and self._proc.stdin is not None
        hello_line = self._proc.stdout.readline()
        if not hello_line:
            stderr = self._proc.stderr.read() if self._proc.stderr else ""
            raise RuntimeError(f"legacy worker failed to start: {stderr}")
        hello = json.loads(hello_line)
        if hello.get("type") != "hello":
            raise RuntimeError(f"legacy worker handshake failed: {hello!r}")
        self.pydantic_ai_version = str(hello["pydantic_ai_version"])
        self.default_end_strategy = str(hello["default_end_strategy"])
        self.python_major_minor = str(hello.get("python_major_minor", ""))

    def replay(self, request: ReplayRequest) -> ReplayResult:
        assert self._proc.stdin is not None and self._proc.stdout is not None
        payload = {
            "responses": _responses_to_worker_payload(request.responses),
            "end_strategy": request.end_strategy,
        }
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            stderr = self._proc.stderr.read() if self._proc.stderr else ""
            raise RuntimeError(f"legacy worker stopped unexpectedly: {stderr}")
        raw = json.loads(line)
        return ReplayResult(
            success=bool(raw["success"]),
            output=raw["output"],
            effects=tuple(raw["effects"]),
            error=raw["error"],
            audit=dict(raw["audit"]),
        )

    def close(self) -> None:
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
            self._proc.wait(timeout=10)
        except Exception:
            self._proc.kill()
        finally:
            if self._proc.stderr is not None:
                self._proc.stderr.close()
            if self._proc.stdout is not None:
                self._proc.stdout.close()

    def __enter__(self) -> LegacyReplayClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def default_v1_python(root: str | Path) -> Path:
    return Path(root) / ".runtime" / "venv-v1" / "bin" / "python"


def inspect_v2_default_strategy() -> str:
    from inspect import signature

    from pydantic_ai import Agent

    return str(signature(Agent.__init__).parameters["end_strategy"].default)


def python_major_minor() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"
