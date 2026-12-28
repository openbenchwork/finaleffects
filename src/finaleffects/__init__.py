"""finaleffects: detect side effects silently activated by Pydantic AI upgrades."""

from __future__ import annotations

import sys

# Keep replay/audit processes from writing bytecode caches during audited windows.
sys.dont_write_bytecode = True

__version__ = "0.1.0"

__all__ = ["__version__"]
