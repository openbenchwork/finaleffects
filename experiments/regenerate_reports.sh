#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
uv run finaleffects gate --fixtures fixtures/ --json reports/report.json
uv run python experiments/check_gate.py
