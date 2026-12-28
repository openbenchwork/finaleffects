"""Process-local audit counter used to evidence zero external requests/effects.

The counter is enabled only around real ``Agent.run()`` windows.  Python
bytecode-cache writes (``__pycache__``/``.pyc``) from lazy imports are ignored;
writes by application code, subprocess spawns and network activity are counted.
"""

from __future__ import annotations

import os
import sys
from typing import Any

_NETWORK_EVENTS = frozenset(
    {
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
)
_PROCESS_EVENTS = frozenset(
    {
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.posix_spawn",
        "os.spawn",
    }
)
_WRITE_PATH_EVENTS = frozenset(
    {
        "os.mkdir",
        "os.remove",
        "os.rename",
        "os.rmdir",
        "os.truncate",
        "shutil.copyfile",
    }
)

_state: dict[str, int] = {
    "depth": 0,
    "network_events": 0,
    "process_events": 0,
    "write_events": 0,
}
_installed = False


def _is_write_open(args: tuple[Any, ...]) -> bool:
    if not args:
        return False
    if len(args) >= 2 and isinstance(args[1], str):
        return any(flag in args[1] for flag in ("w", "a", "x", "+"))
    if len(args) >= 3 and isinstance(args[2], int):
        write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
        return bool(args[2] & write_flags)
    return False


def _ignored_write_path(args: tuple[Any, ...]) -> bool:
    if not args or not isinstance(args[0], str | bytes | os.PathLike):
        return True
    try:
        text = os.fsdecode(args[0])
    except TypeError:
        return True
    return text.endswith(".pyc") or "__pycache__" in text or text == os.devnull


def _hook(event: str, args: tuple[Any, ...]) -> None:
    if _state["depth"] <= 0:
        return
    if event in _NETWORK_EVENTS:
        _state["network_events"] += 1
    elif event in _PROCESS_EVENTS:
        _state["process_events"] += 1
    elif event == "open" and _is_write_open(args) and not _ignored_write_path(args):
        _state["write_events"] += 1
    elif event in _WRITE_PATH_EVENTS:
        _state["write_events"] += 1


def install_hook() -> None:
    """Install the single process audit hook (idempotent)."""
    global _installed
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True


def snapshot() -> dict[str, int]:
    return {
        "network_events": _state["network_events"],
        "process_events": _state["process_events"],
        "write_events": _state["write_events"],
    }


def delta(before: dict[str, int]) -> dict[str, int]:
    after = snapshot()
    return {key: after[key] - before.get(key, 0) for key in after}


class AuditWindow:
    """Context manager counting audited events inside an ``Agent.run()`` call."""

    def __init__(self) -> None:
        install_hook()
        self._before: dict[str, int] = {}
        self.delta: dict[str, int] = {}

    def __enter__(self) -> AuditWindow:
        self._before = snapshot()
        _state["depth"] += 1
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _state["depth"] -= 1
        self.delta = delta(self._before)


def empty_delta() -> dict[str, int]:
    return {"network_events": 0, "process_events": 0, "write_events": 0}


def add_delta(target: dict[str, int], extra: dict[str, int]) -> dict[str, int]:
    for key in ("network_events", "process_events", "write_events"):
        target[key] = target.get(key, 0) + int(extra.get(key, 0))
    return target
