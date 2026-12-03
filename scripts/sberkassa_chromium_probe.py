"""Compatibility entry point for the API-only Sberkassa deals collector.

All Sberkassa data is read from the page-originated JSON API response through
CDP Network events. This module intentionally performs no DOM or browser-storage
inspection; the implementation lives in the dedicated auth and API modules.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.sberkassa_auth_and_collect import main


if __name__ == "__main__":
    raise SystemExit(main())
