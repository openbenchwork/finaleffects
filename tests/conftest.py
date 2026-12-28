from __future__ import annotations

from pathlib import Path

import pytest

from finaleffects.policy import load_policy

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def project_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def policy():
    return load_policy(ROOT / "fixtures" / "policy.yaml")
