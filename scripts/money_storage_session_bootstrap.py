#!/usr/bin/env python3
"""Minimal Money Storage session bootstrap.

The only completion condition is that Chromium has fully opened:
https://storage.money/deals#tab-3

No project modules, quote collectors, API probes, currency selectors, DOM data
checks, or E-ID automation are used. E-ID, when requested by the site, remains
a manual browser interaction.

The caller is responsible for gracefully stopping Chromium and encrypting the
entire profile after this script exits successfully.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import websocket

DEBUG_ENDPOINT = os.environ.get("CHROMIUM_DEBUG_ENDPOINT", "http://127.0.0.1:9222")
TARGET_URL = "https://storage.money/deals#tab-3"
PROFILE_DIR = Path(os.environ.get("CHROMIUM_PROFILE_DIR", "/tmp/eid-chromium-profile"))
STATUS_FILE = Path(os.environ.get("MONEY_STORAGE_STATUS_FILE", "/tmp/eid-auth-status"))
READY_MARKER = Path("money-storage-profile-ready.txt")
AUTH_MARKER = Path("session-authenticated.txt")
TIMEOUT_SECONDS = int(os.environ.get("MONEY_STORAGE_PAGE_TIMEOUT", "2100"))


def request_json(path: str, *, method: str = "GET") -> Any:
    request = urllib.request.Request(
        DEBUG_ENDPOINT.rstrip("/") + path,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def get_page_target() -> dict[str, Any]:
    targets = request_json("/json/list")
    pages = [item for item in targets if item.get("type") == "page"]
    for item in pages:
        url = str(item.get("url", ""))
        if "storage.money" in url or "e-id.cards" in url:
            return item
    if pages:
        return pages[0]
    encoded = urllib.parse.quote(TARGET_URL, safe="")
    return request_json("/json/new?" + encoded, method="PUT")


class CDP:
    def __init__(self, ws_url: str) -> None:
        self.ws = websocket.create_connection(
            ws_url, timeout=5, suppress_origin=True, enable_multithread=True
        )
        self.command_id = 0

    def close(self) -> None:
        self.ws.close()

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.command_id += 1
        command_id = self.command_id
        self.ws.send(json.dumps({
            "id": command_id,
            "method": method,
            "params": params or {},
        }))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            message = json.loads(self.ws.recv())
            if message.get("id") == command_id:
                if "error" in message:
                    raise RuntimeError(f"CDP {method} failed: {message['error']}")
                return message.get("result", {})
        raise TimeoutError(f"CDP command timed out: {method}")

    def evaluate(self, expression: str) -> Any:
        result = self.call("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": True,
        })
        remote = result.get("result", {})
        if remote.get("subtype") == "error":
            raise RuntimeError(remote.get("description", "JavaScript evaluation failed"))
        return remote.get("value")


def mark_page_opened() -> None:
    READY_MARKER.write_text(
        "MONEY_STORAGE_PAGE_OPENED\n"
        "url=https://storage.money/deals#tab-3\n",
        encoding="utf-8",
    )
    AUTH_MARKER.write_text("money_storage\n", encoding="utf-8")
    STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATUS_FILE.write_text("MONEY_STORAGE_RETURNED\n", encoding="utf-8")


def main() -> int:
    if not PROFILE_DIR.is_dir():
        print(f"CHROMIUM_PROFILE_MISSING path={PROFILE_DIR}", flush=True)
        return 2

    deadline = time.monotonic() + TIMEOUT_SECONDS
    try:
        target = get_page_target()
    except (OSError, urllib.error.URLError, ValueError) as exc:
        print(f"CHROMIUM_CDP_UNAVAILABLE error={type(exc).__name__}", flush=True)
        return 2

    ws_url = target.get("webSocketDebuggerUrl")
    if not ws_url:
        print("CHROMIUM_CDP_TARGET_HAS_NO_WEBSOCKET", flush=True)
        return 2

    cdp = CDP(str(ws_url))
    try:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        print("MONEY_STORAGE_TARGET_OPENING url=https://storage.money/deals#tab-3", flush=True)
        cdp.call("Page.navigate", {"url": TARGET_URL})

        last_state = None
        while time.monotonic() < deadline:
            try:
                state = cdp.evaluate(
                    "({url: location.href, ready: document.readyState})"
                )
            except Exception:
                time.sleep(2)
                continue

            if isinstance(state, dict):
                url = str(state.get("url", ""))
                ready = str(state.get("ready", ""))
                parsed = urllib.parse.urlparse(url)
                is_target = (
                    parsed.scheme == "https"
                    and parsed.netloc.lower() == "storage.money"
                    and parsed.path == "/deals"
                    and parsed.fragment == "tab-3"
                )
                current = (url, ready)
                if current != last_state:
                    # Do not print query strings or any page content.
                    print(
                        f"MONEY_STORAGE_PAGE_STATE host={parsed.netloc or 'unknown'} "
                        f"path={parsed.path or '/'} fragment={parsed.fragment or 'none'} "
                        f"ready={ready or 'unknown'}",
                        flush=True,
                    )
                    last_state = current

                if is_target and ready == "complete":
                    mark_page_opened()
                    print("MONEY_STORAGE_AUTHENTICATED=YES criterion=TARGET_PAGE_OPENED", flush=True)
                    print("MONEY_STORAGE_PROFILE_SAVE_REQUESTED=YES", flush=True)
                    return 0

            time.sleep(2)

        print("MONEY_STORAGE_PAGE_OPEN_TIMEOUT", flush=True)
        return 1
    finally:
        cdp.close()


if __name__ == "__main__":
    sys.exit(main())
