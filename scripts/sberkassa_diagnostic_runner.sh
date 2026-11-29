#!/usr/bin/env bash
set -euo pipefail

# First reuse the proven manual E-ID handoff on /exchange. Only after that
# authenticated session is confirmed do we arm CDP and navigate to /deals.
export SBERKASSA_EXCHANGE_STATUS_FILE=/tmp/sberkassa-diagnostic-exchange-status
python3 scripts/sberkassa_exchange_chromium_probe.py
status="$(cat "$SBERKASSA_EXCHANGE_STATUS_FILE" 2>/dev/null || true)"
if [ "$status" != "SBERKASSA_EXCHANGE_SESSION_AUTHENTICATED" ]; then
  echo "SBERKASSA_DIAGNOSTIC_EXCHANGE_AUTH_NOT_CONFIRMED status=${status:-missing}" >&2
  exit 1
fi

python3 scripts/sberkassa_page_discovery.py
