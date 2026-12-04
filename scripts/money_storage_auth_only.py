"""Money Storage authentication-only browser probe.

The user completes E-ID manually in the visible Chromium window. This probe
observes top-level navigation URLs and main-document HTTP response status over
CDP. It does not inspect page content, page structure, API payloads, or browser
persistence APIs.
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
STATUS_FILE = Path(os.environ.get("MONEY_STORAGE_AUTH_STATUS_FILE", "/tmp/money-storage-auth-status"))
TARGETS_FILE = Path(os.environ.get("SHARED_AUTH_TARGETS_FILE", "/tmp/shared-browser-targets.json"))
TARGET_URL = "https://storage.money/deals"
AUTH_TIMEOUT_SECONDS = int(os.environ.get("MONEY_STORAGE_AUTH_TIMEOUT_SECONDS", "600"))
RESTORED_PROFILE = os.environ.get("CHROMIUM_PROFILE_RESTORED", "0") == "1"
RESTORED_STABLE_SECONDS = 12


def page_targets() -> list[dict]:
    request = urllib.request.Request(DEBUG_ENDPOINT, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        items = json.loads(response.read().decode("utf-8"))
    eligible = [
        item for item in items
        if item.get("type") == "page"
        and item.get("webSocketDebuggerUrl")
        and (
            urlparse(str(item.get("url", ""))).hostname == "storage.money"
            or str(urlparse(str(item.get("url", ""))).hostname or "").endswith(".e-id.cards")
            or urlparse(str(item.get("url", ""))).hostname == "e-id.cards"
        )
    ]
    try:
        target_map = json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
        expected_id = str(target_map.get(TARGET_URL, ""))
    except (OSError, json.JSONDecodeError):
        expected_id = ""
    if expected_id:
        eligible = [item for item in eligible if str(item.get("id", "")) == expected_id]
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
        self.document_status: int | None = None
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
        if method == "Network.responseReceived":
            response = params.get("response", {})
            response_url = str(response.get("url", ""))
            if params.get("type") == "Document" and is_money_storage_protected_route(response_url):
                self.document_status = int(response.get("status", 0))
                print(
                    f"MONEY_STORAGE_DOCUMENT_HTTP_STATUS={self.document_status}",
                    flush=True,
                )
        elif method == "Page.frameNavigated":
            frame = params.get("frame", {})
            if not frame.get("parentId") and frame.get("url"):
                self.current_url = str(frame["url"])
                if not is_money_storage_protected_route(self.current_url):
                    self.document_status = None
                parsed = urlparse(self.current_url)
                print(
                    "MONEY_STORAGE_TOP_LEVEL_NAVIGATION="
                    + (parsed.hostname or "") + (parsed.path or "/"),
                    flush=True,
                )
        elif method == "Page.navigatedWithinDocument" and params.get("url"):
            self.current_url = str(params["url"])
            if not is_money_storage_protected_route(self.current_url):
                self.document_status = None

    def pump(self, timeout: float = 1) -> None:
        self.ws.settimeout(timeout)
        try:
            message = json.loads(self.ws.recv())
        except websocket.WebSocketTimeoutException:
            return
        self.event(message)


def is_money_storage_protected_route(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme in ("https", "http")
        and parsed.hostname == "storage.money"
        and parsed.path.rstrip("/") == "/deals"
    )


def main() -> int:
    STATUS_FILE.write_text("MONEY_STORAGE_AUTH_WAITING", encoding="utf-8")
    print("MONEY_STORAGE_AUTH_ONLY=YES", flush=True)
    print("MONEY_STORAGE_AUTH_METHOD=MANUAL_EID_IN_CHROMIUM", flush=True)
    print("MONEY_STORAGE_PROFILE_PERSISTENCE=ENCRYPTED_CACHE_AFTER_AUTH", flush=True)
    print("MONEY_STORAGE_PAGE_DATA_COLLECTION=DISABLED", flush=True)

    deadline = time.monotonic() + AUTH_TIMEOUT_SECONDS
    observer = None
    eid_seen = False
    callback_navigation_started = False
    stable_since = None
    rejected_status_logged = None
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
                    observer.command("Network.enable")
                    # A restored tab may already display /deals from session
                    # restore. Force a fresh main-document request so success
                    # is based on the server's current response, not the URL.
                    current_host = (urlparse(observer.current_url).hostname or "").lower()
                    if RESTORED_PROFILE and is_money_storage_protected_route(observer.current_url):
                        observer.document_status = None
                        observer.command("Page.reload", {"ignoreCache": True})
                    elif current_host == "storage.money":
                        observer.document_status = None
                        observer.command("Page.navigate", {"url": TARGET_URL})
                    print("MONEY_STORAGE_AUTH_TAB_ATTACHED=YES", flush=True)
                    continue

                observer.pump(1)
                parsed = urlparse(observer.current_url)
                host = (parsed.hostname or "").lower()
                if host == "e-id.cards" or host.endswith(".e-id.cards"):
                    if not eid_seen:
                        print("MONEY_STORAGE_EID_HANDOFF=MANUAL_ACTION_REQUIRED", flush=True)
                    eid_seen = True
                    stable_since = None
                    continue

                if eid_seen and host == "storage.money" and not is_money_storage_protected_route(observer.current_url):
                    if not callback_navigation_started:
                        callback_navigation_started = True
                        observer.document_status = None
                        observer.command("Page.navigate", {"url": TARGET_URL})
                        print("MONEY_STORAGE_POST_EID_RETURN_TO_DEALS=STARTED", flush=True)
                    continue

                if is_money_storage_protected_route(observer.current_url):
                    response_status = observer.document_status
                    if response_status in (401, 403):
                        rejected = f"MONEY_STORAGE_SESSION_REJECTED_HTTP_{response_status}"
                        STATUS_FILE.write_text(rejected, encoding="utf-8")
                        stable_since = None
                        # A restored session can expire between runners. Keep
                        # the browser and tunnel alive for the full manual
                        # re-authentication window instead of aborting before
                        # the user can complete the ordinary E-ID flow.
                        if rejected_status_logged != response_status:
                            print(f"{rejected}=YES", flush=True)
                            print("MONEY_STORAGE_REAUTH_REQUIRED=MANUAL_ACTION_IN_BROWSER", flush=True)
                            print("MONEY_STORAGE_PROFILE_SAVE_ELIGIBLE=NO_UNTIL_HTTP_2XX", flush=True)
                            rejected_status_logged = response_status
                        continue

                    # URL presence alone is not proof of authentication. Require
                    # a successful main-document response from the protected
                    # route before either first-run promotion or profile reuse.
                    if response_status in (200, 304):
                        if stable_since is None:
                            stable_since = time.monotonic()
                        elif time.monotonic() - stable_since >= RESTORED_STABLE_SECONDS:
                            if eid_seen:
                                status = "MONEY_STORAGE_AUTHENTICATED"
                                print("MONEY_STORAGE_EID_RETURN_CONFIRMED=YES", flush=True)
                            elif RESTORED_PROFILE:
                                status = "MONEY_STORAGE_RESTORED_PROFILE_HTTP_CONFIRMED"
                                print("MONEY_STORAGE_RESTORED_PROFILE_REUSED=YES", flush=True)
                            else:
                                status = ""
                            if status:
                                STATUS_FILE.write_text(status, encoding="utf-8")
                                Path("money_storage-profile-ready.txt").write_text(
                                    status + "\n", encoding="utf-8"
                                )
                                Path("session-authenticated.txt").write_text(
                                    "money_storage\n", encoding="utf-8"
                                )
                                print("MONEY_STORAGE_DOCUMENT_ACCESS_CONFIRMED=YES", flush=True)
                                print("MONEY_STORAGE_DOCUMENT_HTTP_STATUS=" + str(response_status), flush=True)
                                print("MONEY_STORAGE_PROFILE_SAVE_ELIGIBLE=YES", flush=True)
                                return 0
                    else:
                        stable_since = None
                else:
                    stable_since = None
            except (OSError, RuntimeError, TimeoutError, websocket.WebSocketException) as exc:
                print("MONEY_STORAGE_AUTH_RETRY=" + type(exc).__name__, flush=True)
                if observer:
                    observer.close()
                    observer = None
                time.sleep(2)

        STATUS_FILE.write_text("MONEY_STORAGE_AUTH_TIMEOUT", encoding="utf-8")
        print("MONEY_STORAGE_AUTH_TIMEOUT=YES", flush=True)
        return 1
    finally:
        if observer:
            observer.close()


if __name__ == "__main__":
    raise SystemExit(main())
