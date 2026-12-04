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


def navigate_authenticated_tab_to_deals() -> None:
    """Navigate the already authenticated Sberkassa tab to the deals page."""
    import websocket
    from urllib.parse import urlparse

    targets = auth_only.page_targets()
    candidates = [
        item for item in targets
        if urlparse(str(item.get("url", ""))).hostname == "sberkassa.site"
        and urlparse(str(item.get("url", ""))).path.rstrip("/") == "/exchange"
        and item.get("webSocketDebuggerUrl")
    ]
    if not candidates:
        raise RuntimeError("Authenticated Sberkassa /exchange tab was not found.")

    ws = websocket.create_connection(
        candidates[0]["webSocketDebuggerUrl"],
        timeout=5,
        suppress_origin=True,
        enable_multithread=True,
    )
    try:
        ws.send(json.dumps({
            "id": 1,
            "method": "Page.navigate",
            "params": {"url": "https://sberkassa.site/deals#tab-3"},
        }))
        while True:
            message = json.loads(ws.recv())
            if message.get("id") == 1:
                if message.get("error"):
                    raise RuntimeError("CDP navigation to Sberkassa deals failed.")
                break
    finally:
        ws.close()
    print("SBERKASSA_AUTHENTICATED_TAB_NAVIGATED_TO_DEALS=YES", flush=True)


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

    navigate_authenticated_tab_to_deals()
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
