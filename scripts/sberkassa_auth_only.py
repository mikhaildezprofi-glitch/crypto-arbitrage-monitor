"""Sberkassa authentication-only browser probe.

The user completes E-ID manually in the visible Chromium window. This probe
observes only top-level navigation URLs over CDP. It does not inspect page
content, page structure, API traffic, or browser persistence APIs.
A successful E-ID return is the only first-run signal that promotes the profile
for encrypted persistence.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import websocket

DEBUG_ENDPOINT = "http://127.0.0.1:9222/json/list"
STATUS_FILE = Path(os.environ.get("SBERKASSA_AUTH_STATUS_FILE", "/tmp/sberkassa-auth-status"))
TARGET_URL = "https://sberkassa.site/deals#tab-3"
AUTH_TIMEOUT_SECONDS = int(os.environ.get("SBERKASSA_AUTH_TIMEOUT_SECONDS", "1800"))
RESTORED_PROFILE = os.environ.get("CHROMIUM_PROFILE_RESTORED", "0") == "1"
RESTORED_STABLE_SECONDS = 12


def page_targets() -> list[dict]:
    request = urllib.request.Request(DEBUG_ENDPOINT, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        items = json.loads(response.read().decode("utf-8"))
    # In the shared three-tab browser, bind to the known deals tab ID so an
    # E-ID redirect on the exchange tab can never replace the deals tab.
    expected_id = ""
    try:
        target_map = json.loads(Path("/tmp/shared-browser-targets.json").read_text(encoding="utf-8"))
        expected_id = str(target_map.get(TARGET_URL, ""))
    except (OSError, json.JSONDecodeError):
        pass
    eligible = [
        item for item in items
        if item.get("type") == "page"
        and item.get("webSocketDebuggerUrl")
        and (
            urlparse(str(item.get("url", ""))).hostname == "sberkassa.site"
            or str(urlparse(str(item.get("url", ""))).hostname or "").endswith(".e-id.cards")
            or urlparse(str(item.get("url", ""))).hostname == "e-id.cards"
        )
    ]
    if expected_id:
        return [item for item in eligible if str(item.get("id", "")) == expected_id]
    # If the E-ID handoff has already started, attach to that tab first.
    return sorted(
        eligible,
        key=lambda item: 0 if (
            urlparse(str(item.get("url", ""))).hostname == "e-id.cards"
            or str(urlparse(str(item.get("url", ""))).hostname or "").endswith(".e-id.cards")
        ) else 1,
    )


class NavigationObserver:
    def __init__(self, target: dict):
        self.ws = websocket.create_connection(
            target["webSocketDebuggerUrl"], timeout=1,
            suppress_origin=True, enable_multithread=True,
        )
        self.current_url = str(target.get("url", ""))
        self.next_id = 0

    def close(self) -> None:
        try:
            self.ws.close()
        except websocket.WebSocketException:
            pass

    def command(self, method: str, params: dict | None = None) -> None:
        self.next_id += 1
        command_id = self.next_id
        self.ws.send(json.dumps({
            "id": command_id, "method": method, "params": params or {},
        }))
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.ws.settimeout(min(1, max(0.1, deadline - time.monotonic())))
            try:
                message = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            if message.get("id") == command_id:
                if message.get("error"):
                    raise RuntimeError("CDP navigation command failed")
                return
            self.event(message)
        raise TimeoutError("CDP command timed out")

    def event(self, message: dict) -> None:
        method = message.get("method")
        params = message.get("params", {})
        if method == "Page.frameNavigated":
            frame = params.get("frame", {})
            if not frame.get("parentId") and frame.get("url"):
                self.current_url = str(frame["url"])
                parsed = urlparse(self.current_url)
                print(
                    "SBERKASSA_TOP_LEVEL_NAVIGATION="
                    + (parsed.hostname or "") + (parsed.path or "/"),
                    flush=True,
                )
        elif method == "Page.navigatedWithinDocument" and params.get("url"):
            self.current_url = str(params["url"])

    def pump(self, timeout: float = 1) -> None:
        self.ws.settimeout(timeout)
        try:
            message = json.loads(self.ws.recv())
        except websocket.WebSocketTimeoutException:
            return
        self.event(message)


def is_sberkassa_deals(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme in ("https", "http")
        and parsed.hostname == "sberkassa.site"
        and parsed.path.rstrip("/") == "/deals"
    )


def main() -> int:
    STATUS_FILE.write_text("SBERKASSA_AUTH_WAITING", encoding="utf-8")
    print("SBERKASSA_AUTH_ONLY=YES", flush=True)
    print("SBERKASSA_AUTH_METHOD=MANUAL_EID_IN_CHROMIUM", flush=True)
    print("SBERKASSA_PROFILE_PERSISTENCE=ENCRYPTED_CACHE_AFTER_AUTH", flush=True)
    print("SBERKASSA_PAGE_DATA_COLLECTION=DISABLED", flush=True)

    deadline = time.monotonic() + AUTH_TIMEOUT_SECONDS
    observer = None
    eid_seen = False
    callback_navigation_started = False
    stable_since = None
    try:
        while time.monotonic() < deadline:
            try:
                if observer is None:
                    targets = page_targets()
                    if not targets:
                        time.sleep(1)
                        continue
                    observer = NavigationObserver(targets[0])
                    observer.command("Page.enable")
                    # Start at the protected route only when Chromium has not
                    # already followed its redirect to the E-ID provider.
                    current_host = (urlparse(observer.current_url).hostname or "").lower()
                    if current_host == "sberkassa.site":
                        observer.command("Page.navigate", {"url": TARGET_URL})
                    print("SBERKASSA_AUTH_TAB_ATTACHED=YES", flush=True)
                    continue

                observer.pump(1)
                parsed = urlparse(observer.current_url)
                host = (parsed.hostname or "").lower()
                if host == "e-id.cards" or host.endswith(".e-id.cards"):
                    if not eid_seen:
                        print("SBERKASSA_EID_HANDOFF=MANUAL_ACTION_REQUIRED", flush=True)
                    eid_seen = True
                    stable_since = None
                    continue

                if eid_seen and host == "sberkassa.site" and not is_sberkassa_deals(observer.current_url):
                    if not callback_navigation_started:
                        callback_navigation_started = True
                        observer.command("Page.navigate", {"url": TARGET_URL})
                        print("SBERKASSA_POST_EID_RETURN_TO_DEALS=STARTED", flush=True)
                    continue

                if eid_seen and is_sberkassa_deals(observer.current_url):
                    STATUS_FILE.write_text("SBERKASSA_AUTHENTICATED", encoding="utf-8")
                    Path("sberkassa-profile-ready.txt").write_text(
                        "SBERKASSA_AUTHENTICATED\n", encoding="utf-8"
                    )
                    Path("session-authenticated.txt").write_text(
                        "sberkassa\n", encoding="utf-8"
                    )
                    print("SBERKASSA_EID_RETURN_CONFIRMED=YES", flush=True)
                    print("SBERKASSA_PROFILE_SAVE_ELIGIBLE=YES", flush=True)
                    return 0

                # On later runs, the encrypted profile should bypass E-ID.
                # A stable return to the protected route is the URL-only
                # reuse check; no page content or storage is inspected.
                if RESTORED_PROFILE and is_sberkassa_deals(observer.current_url):
                    if stable_since is None:
                        stable_since = time.monotonic()
                    elif time.monotonic() - stable_since >= RESTORED_STABLE_SECONDS:
                        STATUS_FILE.write_text(
                            "SBERKASSA_RESTORED_PROFILE_ROUTE_STABLE", encoding="utf-8"
                        )
                        Path("sberkassa-profile-ready.txt").write_text(
                            "SBERKASSA_RESTORED_PROFILE_ROUTE_STABLE\n", encoding="utf-8"
                        )
                        Path("session-authenticated.txt").write_text(
                            "sberkassa\n", encoding="utf-8"
                        )
                        print("SBERKASSA_RESTORED_PROFILE_REUSED=YES", flush=True)
                        print("SBERKASSA_PROFILE_SAVE_ELIGIBLE=YES", flush=True)
                        return 0
                else:
                    stable_since = None
            except (OSError, RuntimeError, TimeoutError, websocket.WebSocketException) as exc:
                print("SBERKASSA_AUTH_RETRY=" + type(exc).__name__, flush=True)
                if observer:
                    observer.close()
                    observer = None
                time.sleep(2)

        STATUS_FILE.write_text("SBERKASSA_AUTH_TIMEOUT", encoding="utf-8")
        print("SBERKASSA_AUTH_TIMEOUT=YES", flush=True)
        return 1
    finally:
        if observer:
            observer.close()


if __name__ == "__main__":
    raise SystemExit(main())
