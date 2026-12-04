"""Run the preserved auth-only probe, then the separate API collector."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import scripts.sberkassa_auth_only as auth_only
from scripts.sberkassa_api_collector import main as collector_main

WORKFLOW_STATUS = Path("/tmp/eid-auth-status")
TARGETS_FILE = Path("/tmp/shared-browser-targets.json")


def bind_auth_probe_to_exchange_tab() -> None:
    """Attach the E-ID observer to the exchange tab that initiates the Sberkassa handoff."""
    original_page_targets = auth_only.page_targets

    def page_targets_for_exchange_tab() -> list[dict]:
        items = original_page_targets()
        try:
            target_map = json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
            expected_id = str(target_map.get(auth_only.TARGET_URL, ""))
        except (OSError, json.JSONDecodeError):
            expected_id = ""
        return [item for item in items if str(item.get("id", "")) == expected_id] if expected_id else items

    auth_only.page_targets = page_targets_for_exchange_tab


def main() -> int:
    bind_auth_probe_to_exchange_tab()
    print("SBERKASSA_PIPELINE_STEP=AUTH_ONLY_START", flush=True)
    auth_result = auth_only.main()
    if auth_result != 0:
        WORKFLOW_STATUS.write_text("AUTH_TIMEOUT", encoding="utf-8")
        print("SBERKASSA_PIPELINE_STEP=AUTH_ONLY_FAILED", flush=True)
        return auth_result

    auth_status_file = Path("/tmp/sberkassa-auth-status")
    auth_status = auth_status_file.read_text(encoding="utf-8").strip() if auth_status_file.exists() else ""
    if auth_status not in {"SBERKASSA_AUTHENTICATED", "SBERKASSA_RESTORED_PROFILE_ROUTE_STABLE"}:
        WORKFLOW_STATUS.write_text("AUTH_TIMEOUT", encoding="utf-8")
        print("SBERKASSA_PIPELINE_STEP=AUTH_STATUS_MISSING", flush=True)
        return 1
    WORKFLOW_STATUS.write_text(auth_status, encoding="utf-8")

    if os.environ.get("SBERKASSA_AUTH_ONLY", "0") == "1":
        print("SBERKASSA_PIPELINE_STEP=AUTH_ONLY_COMPLETE", flush=True)
        return 0

    print("SBERKASSA_PIPELINE_STEP=API_COLLECTOR_START", flush=True)
    result = collector_main()
    if result == 0:
        WORKFLOW_STATUS.write_text("SBERKASSA_CAPTURE_COMPLETE", encoding="utf-8")
        print("SBERKASSA_PIPELINE_STEP=COMPLETE", flush=True)
    else:
        WORKFLOW_STATUS.write_text("SBERKASSA_CAPTURE_FAILED", encoding="utf-8")
        print("SBERKASSA_PIPELINE_STEP=API_COLLECTOR_FAILED", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
