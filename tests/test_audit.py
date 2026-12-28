from __future__ import annotations

import sys

from finaleffects.audit import AuditWindow, add_delta, empty_delta


def test_audit_window_counts_network_process_and_writes() -> None:
    with AuditWindow() as window:
        sys.audit("socket.connect", None, ("127.0.0.1", 443))
        sys.audit("socket.getaddrinfo", "example.invalid", 443, 0, 0)
        sys.audit("subprocess.Popen", ["true"], -1, None, None)
        sys.audit("open", "/tmp/opencode/not-real.txt", "w", 0)
        sys.audit("open", "/tmp/opencode/ignored.pyc", "w", 0)
        sys.audit("os.mkdir", "/tmp/opencode/not-real-dir")
    assert window.delta["network_events"] == 2
    assert window.delta["process_events"] == 1
    assert window.delta["write_events"] == 2
    assert window.delta["write_events"] >= 1


def test_audit_events_outside_window_are_not_counted() -> None:
    with AuditWindow() as before:
        pass
    sys.audit("socket.connect", None, ("127.0.0.1", 80))
    sys.audit("subprocess.Popen", ["false"], -1, None, None)
    with AuditWindow() as after:
        sys.audit("open", "/tmp/opencode/pyc/ignored.pyc", "a", 0)
    assert before.delta == {"network_events": 0, "process_events": 0, "write_events": 0}
    assert after.delta == {"network_events": 0, "process_events": 0, "write_events": 0}


def test_delta_helpers() -> None:
    total = empty_delta()
    add_delta(total, {"network_events": 1, "process_events": 2, "write_events": 3})
    add_delta(total, {"network_events": 4, "process_events": 0, "write_events": 1})
    assert total == {"network_events": 5, "process_events": 2, "write_events": 4}
