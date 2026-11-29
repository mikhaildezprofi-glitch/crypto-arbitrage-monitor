#!/usr/bin/env python3
"""Persist a Money Storage Chromium profile after the requested URL is reached.

Authentication completion is intentionally defined by one condition only:
the live Chromium page is at https://storage.money/deals#tab-3.
This helper does not inspect page content, cookies, APIs, currencies, or rates.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from urllib.parse import urlsplit


EXPECTED_SCHEME = "https"
EXPECTED_HOST = "storage.money"
EXPECTED_PATH = "/deals"
EXPECTED_FRAGMENT = "tab-3"
CDP_ENDPOINT = os.environ.get("CHROMIUM_CDP_ENDPOINT", "http://127.0.0.1:9222")
WAIT_SECONDS = max(30, int(os.environ.get("MONEY_STORAGE_URL_WAIT_SECONDS", "1800")))
POLL_SECONDS = max(1, float(os.environ.get("MONEY_STORAGE_URL_POLL_SECONDS", "2")))
STATUS_FILE = Path(os.environ.get("MONEY_STORAGE_STATUS_FILE", "/tmp/eid-auth-status"))
WORKSPACE = Path(os.environ.get("GITHUB_WORKSPACE", os.getcwd()))


def is_expected_url(value: str) -> bool:
    """Match only the exact HTTPS origin, path, and fragment; reject query strings."""
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == EXPECTED_SCHEME
            and parsed.hostname == EXPECTED_HOST
            and parsed.port is None
            and parsed.username is None
            and parsed.password is None
            and parsed.path == EXPECTED_PATH
            and parsed.query == ""
            and parsed.fragment == EXPECTED_FRAGMENT
        )
    except ValueError:
        return False


def current_page_matches() -> bool:
    request_url = f"{CDP_ENDPOINT.rstrip('/')}/json/list"
    with urlopen(request_url, timeout=5) as response:
        targets = json.load(response)
    return any(
        target.get("type") == "page"
        and is_expected_url(str(target.get("url", "")))
        for target in targets
    )


def atomic_write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value, encoding="utf-8")
    temporary.replace(path)


def mark_url_reached() -> None:
    # These are the existing workflow's save gates. They are created only
    # after the exact requested browser URL has been observed through CDP.
    atomic_write(WORKSPACE / "money-storage-profile-ready.txt", "profile_ready\n")
    atomic_write(WORKSPACE / "session-authenticated.txt", "money_storage\n")
    atomic_write(STATUS_FILE, "AUTHENTICATED\n")
    print("MONEY_STORAGE_REQUIRED_URL_REACHED=YES", flush=True)
    print("MONEY_STORAGE_PROFILE_SAVE_ELIGIBLE=YES", flush=True)


def main() -> int:
    print("MONEY_STORAGE_URL_WATCHER=STARTED", flush=True)
    print("MONEY_STORAGE_AUTH_CRITERION=EXACT_DEALS_TAB_3_URL", flush=True)
    deadline = time.monotonic() + WAIT_SECONDS
    last_cdp_error = ""

    while time.monotonic() < deadline:
        try:
            if current_page_matches():
                mark_url_reached()
                return 0
            last_cdp_error = ""
        except (OSError, URLError, TimeoutError, json.JSONDecodeError) as error:
            last_cdp_error = type(error).__name__

        if last_cdp_error:
            print(f"MONEY_STORAGE_CDP_WAIT={last_cdp_error}", flush=True)
        time.sleep(POLL_SECONDS)

    atomic_write(STATUS_FILE, "AUTH_TIMEOUT\n")
    print("MONEY_STORAGE_REQUIRED_URL_TIMEOUT=YES", flush=True)
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("MONEY_STORAGE_URL_WATCHER_INTERRUPTED=YES", flush=True)
        raise SystemExit(130)
