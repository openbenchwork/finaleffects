#!/usr/bin/env python3
"""Automated gate check for finaleffects.

Reads checked-in report evidence (default ``reports/report.json``) and the
checked-in policy manifest, recomputes every pre-registered success and kill
criterion, writes ``reports/gate.json`` and exits non-zero when the gate fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from finaleffects.gate import evaluate_gate  # noqa: E402
from finaleffects.policy import load_policy  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the pre-registered finaleffects gate.")
    parser.add_argument("--report", default=str(ROOT / "reports" / "report.json"))
    parser.add_argument("--policy", default=str(ROOT / "fixtures" / "policy.yaml"))
    parser.add_argument("--out", default=str(ROOT / "reports" / "gate.json"))
    args = parser.parse_args(argv)

    report_path = Path(args.report)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    policy = load_policy(args.policy)
    gate = evaluate_gate(report, policy)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(gate, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(gate, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if gate["gate_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
