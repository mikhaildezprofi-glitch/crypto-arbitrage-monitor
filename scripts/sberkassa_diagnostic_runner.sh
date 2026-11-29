#!/usr/bin/env bash
set -euo pipefail

# Inspect the requested /deals page directly. Authentication, if required,
# is completed manually in that page's browser session; /exchange is not used.
python3 scripts/sberkassa_page_discovery.py
