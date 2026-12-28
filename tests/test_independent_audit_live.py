from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.live


def test_independent_audit_worker_replays_all_strategies(project_root: Path) -> None:
    worker = project_root / "src" / "finaleffects" / "independent_audit_worker.py"
    payload = {
        "policy": {"output_tool": "final_result", "effects": {"record": "mandatory", "dispatch": "forbidden"}},
        "fixtures": [
            {
                "id": "record-only",
                "responses": [
                    [
                        {"tool_name": "record", "args": {"payload": "alpha"}},
                        {"tool_name": "final_result", "args": {"answer": "alpha-answer"}},
                    ]
                ],
            },
            {
                "id": "mixed",
                "responses": [
                    [
                        {"tool_name": "record", "args": {"payload": "alpha"}},
                        {"tool_name": "dispatch", "args": {"payload": "alpha"}},
                        {"tool_name": "final_result", "args": {"answer": "alpha-answer"}},
                    ]
                ],
            },
        ],
    }
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    proc = subprocess.run(
        [sys.executable, str(worker)],
        input=json.dumps(payload),
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    output = json.loads(proc.stdout)
    assert output["pydantic_ai_version"] == "2.0.0"
    assert output["strategies"] == ["early", "graceful", "exhaustive"]
    assert output["replays"] == 6
    assert output["audit"] == {"network_events": 0, "process_events": 0, "write_events": 0}
    record_only = output["satisfaction"]["record-only"]
    assert record_only == {"early": False, "graceful": True, "exhaustive": True}
    mixed = output["satisfaction"]["mixed"]
    assert mixed == {"early": False, "graceful": False, "exhaustive": False}
