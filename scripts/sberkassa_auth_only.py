"""Sberkassa auth gate based on a naturally issued API response observed via CDP.

Manual E-ID is performed by the user in visible Chromium. The probe reads only
CDP Network request/response events and Network.getResponseBody. It never reads
request headers, cookies, DOM, IndexedDB, Cache Storage, or replays requests.
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import websocket

DEBUG_ENDPOINT = "http://127.0.0.1:9222/json/list"
STATUS_FILE = Path(os.environ.get("SBERKASSA_AUTH_STATUS_FILE", "/tmp/sberkassa-auth-status"))
TARGET_URL = "https://sberkassa.site/deals#tab-3"
API_HOST = "sberkassa.site"
API_PATH = "/public_deals/fetch"
AUTH_TIMEOUT_SECONDS = int(os.environ.get("SBERKASSA_AUTH_TIMEOUT_SECONDS", "600"))
MAX_RESPONSE_BYTES = 5_000_000


def page_targets() -> list[dict]:
    request = urllib.request.Request(DEBUG_ENDPOINT, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        items = json.loads(response.read().decode("utf-8"))
    eligible = [
        item for item in items
        if item.get("type") == "page" and item.get("webSocketDebuggerUrl")
        and (
            urlparse(str(item.get("url", ""))).hostname == API_HOST
            or (urlparse(str(item.get("url", ""))).hostname or "").endswith(".e-id.cards")
            or urlparse(str(item.get("url", ""))).hostname == "e-id.cards"
        )
    ]
    return sorted(
        eligible,
        key=lambda item: 0 if (
            urlparse(str(item.get("url", ""))).hostname == "e-id.cards"
            or (urlparse(str(item.get("url", ""))).hostname or "").endswith(".e-id.cards")
        ) else 1,
    )


def is_sberkassa_protected_route(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme in ("https", "http")
        and parsed.hostname == API_HOST
        and parsed.path.rstrip("/") == "/deals"
    )


def offer_rows(payload: object) -> list[dict]:
    rows: list[dict] = []
    seen: set[int] = set()
    def walk(node: object, depth: int = 0) -> None:
        if depth > 16:
            return
        if isinstance(node, dict):
            if id(node) in seen:
                return
            seen.add(id(node))
            if "back_rate" in node:
                rows.append(node)
                return
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                if isinstance(value, (dict, list)):
                    walk(value, depth + 1)
    walk(payload)
    return rows


class NetworkAuthObserver:
    def __init__(self, target: dict):
        self.ws = websocket.create_connection(
            target["webSocketDebuggerUrl"], timeout=1,
            suppress_origin=True, enable_multithread=True,
        )
        self.current_url = str(target.get("url", ""))
        self.next_id = 0
        self.requests: dict[str, bool] = {}
        self.responses: dict[str, int] = {}
        self.result: str | None = None
        self.eid_seen = False
        self.auth_rejected = False

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass

    def command(self, method: str, params: dict | None = None, timeout: float = 8) -> dict:
        self.next_id += 1
        command_id = self.next_id
        self.ws.send(json.dumps({"id": command_id, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.ws.settimeout(min(1, max(0.1, deadline - time.monotonic())))
            try:
                message = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            if message.get("id") == command_id:
                if message.get("error"):
                    raise RuntimeError("CDP command failed: " + method)
                return message.get("result", {})
            self.handle_event(message)
        raise TimeoutError("CDP command timed out: " + method)

    def handle_event(self, message: dict) -> None:
        method = message.get("method")
        params = message.get("params", {})
        if method == "Page.frameNavigated":
            frame = params.get("frame", {})
            if not frame.get("parentId") and frame.get("url"):
                self.current_url = str(frame["url"])
                parsed = urlparse(self.current_url)
                host = (parsed.hostname or "").lower()
                if host == "e-id.cards" or host.endswith(".e-id.cards"):
                    if not self.eid_seen:
                        print("SBERKASSA_EID_HANDOFF=MANUAL_ACTION_REQUIRED", flush=True)
                    self.eid_seen = True
                print("SBERKASSA_TOP_LEVEL_NAVIGATION=" + host + (parsed.path or "/"), flush=True)
        elif method == "Page.navigatedWithinDocument" and params.get("url"):
            self.current_url = str(params["url"])
        elif method == "Network.requestWillBeSent":
            request = params.get("request", {})
            parsed = urlparse(str(request.get("url", "")))
            if parsed.hostname == API_HOST and parsed.path == API_PATH:
                request_id = str(params.get("requestId", ""))
                request_method = str(request.get("method", "")).upper()
                query = parse_qs(parsed.query, keep_blank_values=True)
                source = query.get("from", [""])[0].upper()
                destination = query.get("to", [""])[0].upper()
                if request_method == "GET" and source == "ERUB" and destination == "RUB":
                    self.requests[request_id] = True
                    print("SBERKASSA_API_NATURAL_REQUEST=SEEN method=GET path=/public_deals/fetch direction=ERUB->RUB", flush=True)
                else:
                    print("SBERKASSA_API_NATURAL_REQUEST=IGNORED_NON_GET", flush=True)
        elif method == "Network.responseReceived":
            request_id = str(params.get("requestId", ""))
            if request_id not in self.requests:
                return
            response = params.get("response", {})
            status = int(response.get("status", 0) or 0)
            mime = str(response.get("mimeType", "")).lower()
            self.responses[request_id] = status
            print("SBERKASSA_API_HTTP_STATUS=" + str(status), flush=True)
            if status in (401, 403):
                self.auth_rejected = True
                print("SBERKASSA_API_AUTH=REJECTED_MANUAL_EID_REQUIRED", flush=True)
            elif not 200 <= status < 300:
                self.result = "API_HTTP_ERROR"
            elif "json" not in mime:
                self.result = "API_NOT_JSON"
        elif method == "Network.loadingFinished":
            request_id = str(params.get("requestId", ""))
            if request_id not in self.responses or self.result is not None:
                return
            status = self.responses[request_id]
            if not 200 <= status < 300:
                return
            body_result = self.command("Network.getResponseBody", {"requestId": request_id}, timeout=10)
            body = body_result.get("body", "")
            try:
                raw = base64.b64decode(body, validate=True) if body_result.get("base64Encoded") else body.encode("utf-8")
                if len(raw) > MAX_RESPONSE_BYTES:
                    self.result = "API_BODY_TOO_LARGE"
                    return
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                self.result = "API_INVALID_JSON"
                return
            if isinstance(payload, dict) and "result" in payload and payload.get("result") != "ok":
                self.auth_rejected = True
                print("SBERKASSA_API_AUTH=APPLICATION_REJECTED_MANUAL_EID_REQUIRED", flush=True)
                return
            count = len(offer_rows(payload))
            print("SBERKASSA_API_JSON=VALID offers_with_back_rate=" + str(count), flush=True)
            if count < 1:
                self.result = "API_NO_BACK_RATE_OFFERS"
                return
            self.result = "API_AUTHENTICATED"
            print("SBERKASSA_API_AUTH=CONFIRMED_BY_NATURAL_RESPONSE", flush=True)


def main() -> int:
    STATUS_FILE.write_text("SBERKASSA_AUTH_WAITING", encoding="utf-8")
    print("SBERKASSA_AUTH_ONLY=YES", flush=True)
    print("SBERKASSA_AUTH_METHOD=MANUAL_EID_IN_CHROMIUM", flush=True)
    print("SBERKASSA_AUTH_PROOF=CDP_NETWORK_NATURAL_API_RESPONSE", flush=True)
    deadline = time.monotonic() + AUTH_TIMEOUT_SECONDS
    observer = None
    last_navigation = 0.0
    try:
        while time.monotonic() < deadline:
            try:
                if observer is None:
                    targets = page_targets()
                    if not targets:
                        time.sleep(1)
                        continue
                    observer = NetworkAuthObserver(targets[0])
                    observer.command("Page.enable")
                    observer.command("Network.enable", {"maxTotalBufferSize": 10_000_000, "maxResourceBufferSize": MAX_RESPONSE_BYTES})
                    host = (urlparse(observer.current_url).hostname or "").lower()
                    if is_sberkassa_protected_route(observer.current_url):
                        observer.command("Page.navigate", {"url": TARGET_URL})
                        last_navigation = time.monotonic()
                    print("SBERKASSA_AUTH_TAB_ATTACHED=YES", flush=True)
                    continue

                observer.ws.settimeout(1)
                try:
                    message = json.loads(observer.ws.recv())
                    observer.handle_event(message)
                except websocket.WebSocketTimeoutException:
                    pass

                if observer.result == "API_AUTHENTICATED":
                    status = "SBERKASSA_AUTHENTICATED"
                    STATUS_FILE.write_text(status, encoding="utf-8")
                    Path("sberkassa-profile-ready.txt").write_text(status + "\n", encoding="utf-8")
                    Path("session-authenticated.txt").write_text("sberkassa\n", encoding="utf-8")
                    print("SBERKASSA_PROFILE_SAVE_ELIGIBLE=YES", flush=True)
                    return 0

                host = (urlparse(observer.current_url).hostname or "").lower()
                path = urlparse(observer.current_url).path.rstrip("/")
                if observer.eid_seen and host == API_HOST and path != "/deals":
                    observer.command("Page.navigate", {"url": TARGET_URL})
                    observer.eid_seen = False
                    last_navigation = time.monotonic()
                    print("SBERKASSA_POST_EID_RETURN_TO_DEALS=STARTED", flush=True)
                elif observer.auth_rejected and host == API_HOST and path == "/deals":
                    # Do not replay the API call. Wait for the provider's own
                    # redirect or the user's manual navigation through E-ID.
                    if time.monotonic() - last_navigation > 20:
                        print("SBERKASSA_WAITING_FOR_MANUAL_EID=YES", flush=True)
                        last_navigation = time.monotonic()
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
