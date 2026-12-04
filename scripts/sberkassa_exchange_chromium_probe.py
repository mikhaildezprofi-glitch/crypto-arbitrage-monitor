"""Disabled legacy Sberkassa exchange probe.

The former implementation inspected page DOM and browser storage. It is
intentionally retired. Exchange-rate discovery must be rebuilt using only
page-originated network/API responses and independently verified freshness.
"""
from __future__ import annotations


def main() -> int:
    print("SBERKASSA_EXCHANGE_COLLECTION=BLOCKED_API_SCHEMA_NOT_VALIDATED", flush=True)
    print("SBERKASSA_EXCHANGE_NEXT_STEP=NETWORK_ONLY_API_DISCOVERY", flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
