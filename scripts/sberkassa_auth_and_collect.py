"""Run the unchanged auth-only probe, then the separate API collector."""
from __future__ import annotations

from pathlib import Path

from scripts.sberkassa_auth_only import main as auth_main
from scripts.sberkassa_api_collector import main as collector_main

WORKFLOW_STATUS = Path("/tmp/eid-auth-status")


def main() -> int:
    print("SBERKASSA_PIPELINE_STEP=AUTH_ONLY_START", flush=True)
    auth_result = auth_main()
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
    # The collector reads this handoff file. Keep the auth-only probe unchanged.
    WORKFLOW_STATUS.write_text(auth_status, encoding="utf-8")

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
