#!/usr/bin/env bash
set -euo pipefail

# Run the production read-only offers collector on the dedicated blank tab.
# It opens /deals#tab-3 itself, waits for manual E-ID if required, returns
# explicitly from /account to /deals, and captures only the page-selected API
# request. It does not navigate away from the deals workflow or alter controls.
python3 scripts/sberkassa_chromium_probe.py
