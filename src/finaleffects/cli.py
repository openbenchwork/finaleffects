"""Command line interface for finaleffects."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import __version__
from .gate import evaluate_gate
from .policy import load_policy
from .suite import run_suite, write_report


def _cmd_gate(args: argparse.Namespace) -> int:
    fixtures_dir = Path(args.fixtures).resolve()
    project_root = fixtures_dir.parent
    report = run_suite(
        project_root,
        runs=args.runs,
        v1_python=args.v1_python,
    )
    write_report(args.json, report)
    policy = load_policy(fixtures_dir / "policy.yaml")
    gate = evaluate_gate(report, policy)
    print(
        json.dumps(
            {
                "report": str(args.json),
                "gate_passed": gate["gate_passed"],
                "all_success_passed": gate["all_success_passed"],
                "kill_triggered": gate["kill_triggered"],
            },
            sort_keys=True,
        )
    )
    return 0 if gate["gate_passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="finaleffects", description="Audit Pydantic AI upgrade effect changes.")
    parser.add_argument("--version", action="version", version=f"finaleffects {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    gate_parser = subparsers.add_parser("gate", help="Run the fixture suite and write a canonical report.")
    gate_parser.add_argument(
        "--fixtures",
        default="fixtures",
        help="Directory containing responses.jsonl, controls.jsonl, policy.yaml",
    )
    gate_parser.add_argument("--json", required=True, help="Path for the report JSON")
    gate_parser.add_argument("--runs", type=int, default=3, help="Number of repeat runs (default 3)")
    gate_parser.add_argument("--v1-python", default=None, help="Python executable for the pinned V1 environment")
    gate_parser.set_defaults(func=_cmd_gate)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
