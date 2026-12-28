#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p .runtime
if [ ! -x .runtime/venv-v1/bin/python ]; then
  uv venv --python 3.12 .runtime/venv-v1
fi
uv pip install --python .runtime/venv-v1/bin/python -r experiments/requirements-v1.lock
