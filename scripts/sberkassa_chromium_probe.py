"""Minimal read-only collector for Sberkassa RUB -> ERUB offers.
Only sanitized rate/back_rate/create_time fields are retained. No DOM, browser
storage, Cache Storage, IndexedDB, page text, or diagnostic inventory is read.
"""
from __future__ import annotations
import base64, json, os, sys, time, urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import websocket

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path.cwd() / "src"))
from arbitrage_monitor.providers.sberkassa import build_page_selected_offer_quote

DEBUG_ENDPOINT = "http://127.0.0.1:9222/json/list"
STATUS_FILE = Path(os.environ.get("SBERKASSA_STATUS_FILE", "/tmp/eid-auth-status"))
ARTIFACT_FILE = Path("sberkassa-current-inspection.json")
DEADLINE_SECONDS = 300
MAX_OFFERS = 20
MAX_SCAN_RECORDS = 500


def page_targets() -> list[dict]:
    request = urllib.request.Request(DEBUG_ENDPOINT, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=3) as response:
        targets = json.loads(response.read().decode("utf-8"))
    return [item for item in targets if item.get("type") == "page" and item.get("webSocketDebuggerUrl")]


def extract_offer_candidates(payload: object) -> list[dict[str, str | None]]:
    """Extract bounded offer candidates; quote validation selects 20 valid rates."""
    records: list[dict[str, str | None]] = []
    def scalar(value: object) -> str | None:
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (str, int, float)):
            return str(value)[:64]
        return None

    def walk(node: object, depth: int = 0) -> None:
        if depth > 12 or len(records) >= MAX_SCAN_RECORDS:
            return
        if isinstance(node, dict):
            # The API response can wrap the offers in metadata objects that
            # contain a generic "rate" field. That field is not an offer and
            # must never terminate traversal or enter the collected dataset.
            # Prefer offer records carrying back_rate; recurse through wrapper
            # objects and collect create_time-only leaf records independently.
            children = [value for value in node.values() if isinstance(value, (dict, list))]
            if "back_rate" in node:
                records.append({
                    "back_rate": scalar(node.get("back_rate")),
                    "create_time": scalar(node.get("create_time")),
                })
                return
            if "create_time" in node and not children:
                records.append({
                    "back_rate": None,
                    "create_time": scalar(node.get("create_time")),
                })
                return
            for value in children:
                walk(value, depth + 1)
                if len(records) >= MAX_SCAN_RECORDS:
                    return
        elif isinstance(node, list):
            for value in node:
                if isinstance(value, (dict, list)):
                    walk(value, depth + 1)
                    if len(records) >= MAX_SCAN_RECORDS:
                        return
    walk(payload)
    return records


class CDP:
    def __init__(self, ws_url: str, target: dict):
        self.ws = websocket.create_connection(ws_url, timeout=0.5, suppress_origin=True, enable_multithread=True)
        self.next_id = 0
        self.current_url = str(target.get("url", ""))
        self.requests: dict[str, dict] = {}
        self.ready_bodies: list[str] = []
        self.completed_batch: tuple[dict, list[dict[str, str]]] | None = None

    def close(self) -> None:
        try:
            self.ws.close()
        except websocket.WebSocketException:
            pass

    def _receive(self, timeout: float = 0.5) -> dict | None:
        self.ws.settimeout(timeout)
        try:
            message = json.loads(self.ws.recv())
        except websocket.WebSocketTimeoutException:
            return None
        if "method" in message:
            self.event(message)
        return message

    def command(self, method: str, params: dict | None = None, timeout: float = 8) -> dict:
        self.next_id += 1
        command_id = self.next_id
        self.ws.send(json.dumps({"id": command_id, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = self._receive(min(0.5, max(0.05, deadline - time.monotonic())))
            if message and message.get("id") == command_id:
                if "error" in message:
                    raise RuntimeError("CDP command failed: " + method)
                return message.get("result", {})
        raise TimeoutError("CDP command timed out: " + method)

    def event(self, message: dict) -> None:
        method, params = message.get("method", ""), message.get("params", {})
        if method == "Page.frameNavigated":
            frame = params.get("frame", {})
            if not frame.get("parentId"):
                self.current_url = str(frame.get("url", ""))
                print("SBERKASSA_NAVIGATION=" + urlparse(self.current_url).path, flush=True)
        elif method == "Page.navigatedWithinDocument":
            if params.get("url"):
                self.current_url = str(params["url"])
        elif method == "Network.requestWillBeSent":
            request = params.get("request", {})
            parsed = urlparse(request.get("url", ""))
            page_url = urlparse(self.current_url)
            if (parsed.hostname != "sberkassa.site" or parsed.path != "/public_deals/fetch"
                or str(request.get("method", "GET")).upper() != "GET"
                or page_url.hostname != "sberkassa.site"
                or page_url.path.rstrip("/") != "/deals"):
                return
            query = parse_qs(parsed.query, keep_blank_values=True)
            direction = (query.get("from", [""])[0].upper(), query.get("to", [""])[0].upper())
            if direction == ("RUB", "ERUB"):
                self.requests[str(params.get("requestId", ""))] = {
                    "path": parsed.path, "from": "RUB", "to": "ERUB", "status": None
                }
        elif method == "Network.responseReceived":
            request_id = str(params.get("requestId", ""))
            if request_id in self.requests:
                self.requests[request_id]["status"] = int(params.get("response", {}).get("status", 0))
        elif method == "Network.loadingFinished":
            request_id = str(params.get("requestId", ""))
            request = self.requests.get(request_id)
            if request and request.get("status") == 200:
                self.ready_bodies.append(request_id)
            elif request:
                self.requests.pop(request_id, None)
        elif method == "Network.loadingFailed":
            self.requests.pop(str(params.get("requestId", "")), None)

    def pump(self, timeout: float = 0.5) -> None:
        self._receive(timeout)

    def collect_one_batch(self) -> tuple[dict, list[dict[str, str]]] | None:
        if self.completed_batch:
            return self.completed_batch
        if not self.ready_bodies:
            return None
        request_id = self.ready_bodies.pop(0)
        request = self.requests.pop(request_id, None)
        if not request:
            return None
        result = self.command("Network.getResponseBody", {"requestId": request_id}, timeout=8)
        body = result.get("body", "")
        raw = base64.b64decode(body, validate=True) if result.get("base64Encoded") else body.encode("utf-8")
        records = extract_offer_candidates(json.loads(raw.decode("utf-8")))
        if not records:
            print("SBERKASSA_OFFERS_EMPTY=YES", flush=True)
            return None
        self.completed_batch = (request, records)
        return self.completed_batch


def connect() -> CDP:
    deadline = time.monotonic() + 120
    last_error = "no eligible Chromium page"
    while time.monotonic() < deadline:
        try:
            targets = page_targets()
            target = next((item for item in targets
                if urlparse(item.get("url", "")).hostname == "sberkassa.site"
                and urlparse(item.get("url", "")).path.rstrip("/") == "/deals"), None)
            if target is None:
                target = next((item for item in targets
                    if urlparse(item.get("url", "")).scheme == "about"
                    and urlparse(item.get("url", "")).path == "blank"), None)
            if target:
                print("CHROMIUM_TAB_ATTACHED=YES", flush=True)
                return CDP(target["webSocketDebuggerUrl"], target)
        except Exception as exc:
            last_error = type(exc).__name__
        time.sleep(1)
    raise RuntimeError("Could not attach to Sberkassa Chromium tab: " + last_error)


def write_artifact(request: dict, records: list[dict[str, str]]) -> tuple[Decimal, bool, datetime | None]:
    captured_at = datetime.now(timezone.utc)
    offers = [{"from_currency": "RUB", "to_currency": "ERUB",
               "back_rate": row["back_rate"], "create_time": row["create_time"]}
              for row in records]
    quote, field = build_page_selected_offer_quote(
        {"offers": offers}, from_currency="RUB", to_currency="ERUB", now=captured_at
    )
    if field != "back_rate" or not quote.available or quote.rate is None:
        raise RuntimeError(quote.reason or "back_rate quote validation failed")
    batch = {"request": request, "records": records}
    artifact = {
        "schema_version": 4, "captured_at_utc": captured_at.isoformat(),
        "source": "sberkassa.site", "read_only": True,
        "pages": {"deals_everyone_offers": {
            "url_path": "/deals#tab-3", "offer_request": request,
            "offer_records": records, "offer_batches": [batch],
            "quote_validation": {
                "available": True, "rate_field": "back_rate", "averaged_offer_count": MAX_OFFERS,
                "average_back_rate": str(quote.rate), "fresh": quote.fresh,
                "freshest_create_time_utc": quote.fresh_offer_created_at.isoformat()
                    if quote.fresh_offer_created_at else None,
            },
        }},
    }
    ARTIFACT_FILE.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return quote.rate, quote.fresh, quote.fresh_offer_created_at


def main() -> int:
    STATUS_FILE.write_text("SBERKASSA_WAITING_FOR_LOGIN", encoding="utf-8")
    cdp = None
    eid_provider_seen = False
    callback_navigation_started = False
    session_authenticated = False
    deals_deadline: float | None = None
    noninteractive = os.environ.get("SBERKASSA_NONINTERACTIVE") == "1"
    auth_deadline = time.monotonic() + 120 if noninteractive else None
    try:
        cdp = connect()
        cdp.command("Page.enable")
        cdp.command("Network.enable")
        cdp.command("Page.navigate", {"url": "https://sberkassa.site/deals#tab-3"})
        print("SBERKASSA_COLLECTOR_READY=YES", flush=True)
        print("SBERKASSA_REQUIRED_FIELDS=back_rate,create_time", flush=True)
        while True:
            cdp.pump(0.5)
            parsed = urlparse(cdp.current_url)
            host = (parsed.hostname or "").lower()
            if host == "e-id.cards" or host.endswith(".e-id.cards"):
                if not eid_provider_seen:
                    print("EID_HANDOFF=MANUAL_LOGIN_REQUIRED", flush=True)
                eid_provider_seen = True
            if eid_provider_seen and host == "sberkassa.site" and not session_authenticated:
                session_authenticated = True
                STATUS_FILE.write_text("SBERKASSA_SESSION_AUTHENTICATED", encoding="utf-8")
                print("EID_HANDOFF=RETURNED_TO_SBERKASSA", flush=True)
                print("SBERKASSA_SESSION_AUTHENTICATED=YES", flush=True)
                if parsed.path.rstrip("/") != "/deals" and not callback_navigation_started:
                    callback_navigation_started = True
                    cdp.command("Page.navigate", {"url": "https://sberkassa.site/deals#tab-3"})
                    continue
            is_deals_tab = (host == "sberkassa.site"
                and parsed.path.rstrip("/") == "/deals" and parsed.fragment == "tab-3")
            if is_deals_tab and deals_deadline is None:
                deals_deadline = time.monotonic() + DEADLINE_SECONDS
                print("SBERKASSA_OFFERS_WAIT_STARTED=YES", flush=True)
            batch = cdp.collect_one_batch()
            if batch:
                request, records = batch
                rate, fresh, freshest = write_artifact(request, records)
                age = (datetime.now(timezone.utc) - freshest).total_seconds() if freshest else None
                if not session_authenticated:
                    session_authenticated = True
                    STATUS_FILE.write_text("SBERKASSA_SESSION_AUTHENTICATED", encoding="utf-8")
                    print("SBERKASSA_SESSION_AUTHENTICATED=YES", flush=True)
                print("SBERKASSA_PAGE_OFFERS candidates=%s from=RUB to=ERUB status=200" % len(records), flush=True)
                print("SBERKASSA_BACK_RATE_AVERAGE=" + str(rate), flush=True)
                print("SBERKASSA_CREATE_TIME_SCAN_COUNT=%s" % len(records), flush=True)
                print("SBERKASSA_FRESHNESS=" + ("FRESH" if fresh else "STALE"), flush=True)
                if age is not None:
                    print("SBERKASSA_FRESHEST_CREATE_TIME_AGE_SECONDS=%.1f" % age, flush=True)
                summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
                if summary_path:
                    with open(summary_path, "a", encoding="utf-8") as summary:
                        summary.write("\n## Sberkassa RUB → ERUB\n")
                        summary.write("- Captured the first 20 back_rate values and their create_time values.\n")
                        summary.write(f"- Average back_rate: {rate}.\n")
                        summary.write(f"- Freshness (15-minute rule): {'fresh' if fresh else 'stale'}.\n")
                STATUS_FILE.write_text("SBERKASSA_CAPTURE_COMPLETE", encoding="utf-8")
                print("SBERKASSA_CAPTURE_COMPLETE=YES", flush=True)
                return 0
            if deals_deadline is not None and time.monotonic() >= deals_deadline:
                STATUS_FILE.write_text("SBERKASSA_CAPTURE_TIMEOUT", encoding="utf-8")
                print("SBERKASSA_CAPTURE_TIMEOUT=YES", flush=True)
                return 1
            if auth_deadline is not None and time.monotonic() >= auth_deadline:
                STATUS_FILE.write_text("AUTH_TIMEOUT", encoding="utf-8")
                print("AUTH_TIMEOUT=YES", flush=True)
                return 1
    except Exception as exc:
        STATUS_FILE.write_text("SBERKASSA_CAPTURE_FAILED", encoding="utf-8")
        print("SBERKASSA_CAPTURE_FAILED=" + type(exc).__name__, flush=True)
        return 1
    finally:
        if cdp is not None:
            cdp.close()


if __name__ == "__main__":
    raise SystemExit(main())
