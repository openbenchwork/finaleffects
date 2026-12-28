#!/usr/bin/env python3
"""Deterministically regenerate the checked-in JSONL fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from finaleffects.fixtures import build_control_fixtures, build_mixed_fixtures, write_jsonl  # noqa: E402


def main() -> int:
    fixtures_dir = ROOT / "fixtures"
    write_jsonl(fixtures_dir / "responses.jsonl", build_mixed_fixtures())
    write_jsonl(fixtures_dir / "controls.jsonl", build_control_fixtures())
    print(f"wrote 20 mixed fixtures and 8 control fixtures under {fixtures_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
