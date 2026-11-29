"""Read-only Sberkassa page discovery: arm CDP before navigating to /deals.

The report contains endpoint metadata, JSON schema paths, and allowlisted scalar
samples only. It never writes raw response bodies, cookies, tokens, auth headers,
or page storage values.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import websocket

CDP_LIST = "http://127.0.0.1:9222/json/list"
REPORT = Path("sberkassa-page-discovery.json")
STATUS = Path(os.environ.get("SBERKASSA_DIAGNOSTIC_STATUS_FILE", "/tmp/sberkassa-diagnostic-status"))
DEADLINE = int(os.environ.get("SBERKASSA_DIAGNOSTIC_TIMEOUT_SECONDS", "900"))
MAX_BODY = 2_000_000
SAFE_QUERY = {"from", "to", "offset", "limit"}
SENSITIVE = re.compile(r"(cookie|token|secret|password|auth|session|email|phone|name|address|wallet|account|card|csrf|signature)", re.I)
INTERESTING = re.compile(r"(rate|price|currency|direction|from|to|create|update|time|date|pair|type|side)", re.I)
NUMERIC = re.compile(r"[-+]?\d+(?:[.,]\d+)?")
CURRENCY = re.compile(r"^(RUB|ERUB|USDT|USD|EUR|BTC|ETH)$", re.I)


def now():
    return datetime.now(timezone.utc).isoformat()


def targets():
    with urllib.request.urlopen(CDP_LIST, timeout=5) as response:
        return [x for x in json.load(response) if x.get("type") == "page" and x.get("webSocketDebuggerUrl")]


def safe_query(url):
    query = parse_qs(urlparse(url).query, keep_blank_values=True)
    return {k: query[k][:3] for k in SAFE_QUERY if k in query}


def safe_path(path):
    parts = []
    for part in path.split("/"):
        if SENSITIVE.search(part) or re.fullmatch(r"[0-9a-fA-F-]{24,}", part) or re.fullmatch(r"\d{6,}", part):
            parts.append(":redacted")
        else:
            parts.append(part[:80])
    return "/".join(parts)[:180]


def safe_scalar(key, value):
    if SENSITIVE.search(key):
        return None
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        value = value.strip()
        if len(value) > 80:
            return None
        if NUMERIC.fullmatch(value) or CURRENCY.fullmatch(value):
            return value
        if re.fullmatch(r"\d{4}-\d\d-\d\d[T ][0-9:.+Z-]+", value):
            return value
    return None


def inspect_json(value):
    paths = Counter()
    samples = []
    def walk(node, path="$", depth=0):
        if depth > 12:
            return
        if isinstance(node, dict):
            for key, child in node.items():
                name = str(key)[:80]
                if SENSITIVE.search(name):
                    continue
                child_path = f"{path}.{name}"
                kind = "object" if isinstance(child, dict) else "array" if isinstance(child, list) else type(child).__name__
                paths[(child_path, kind)] += 1
                if INTERESTING.search(name):
                    sample = safe_scalar(name, child)
                    if sample is not None and len(samples) < 160:
                        samples.append({"path": child_path[:240], "type": kind, "sample": sample})
                if isinstance(child, (dict, list)):
                    walk(child, child_path, depth + 1)
        elif isinstance(node, list):
            paths[(path + "[]", "item")] += len(node)
            for child in node[:30]:
                if isinstance(child, (dict, list)):
                    walk(child, path + "[]", depth + 1)
    walk(value)
    return (
        [{"path": p, "type": t, "occurrences": n} for (p, t), n in paths.most_common(500)],
        samples,
        len(value) if isinstance(value, list) else None,
    )


class Discovery:
    def __init__(self, target):
        self.target = target
        self.ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=1, suppress_origin=True, enable_multithread=True)
        self.seq = 0
        self.pending = {}
        self.responses = []
        self.errors = []
        self.navs = []
        self.page_loaded = False

    def send(self, method, params=None):
        self.seq += 1
        self.ws.send(json.dumps({"id": self.seq, "method": method, "params": params or {}}))
        return self.seq

    def command(self, method, params=None, timeout=8):
        ident = self.send(method, params)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                raw = self.ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            msg = json.loads(raw)
            self.handle(msg)
            if msg.get("id") == ident:
                if msg.get("error"):
                    raise RuntimeError("CDP command failed: " + method)
                return msg.get("result", {})
        raise TimeoutError("CDP command timeout: " + method)

    def handle(self, msg):
        method = msg.get("method")
        p = msg.get("params", {})
        if method == "Page.frameNavigated":
            frame = p.get("frame", {})
            if not frame.get("parentId"):
                url = frame.get("url", "")
                parsed = urlparse(url)
                self.navs.append({"host": parsed.netloc, "path": safe_path(parsed.path), "fragment": parsed.fragment, "at_utc": now()})
        elif method == "Page.loadEventFired":
            self.page_loaded = True
        elif method == "Network.requestWillBeSent":
            req = p.get("request", {})
            parsed = urlparse(req.get("url", ""))
            if parsed.hostname == "sberkassa.site":
                self.pending[p.get("requestId", "")] = {
                    "url": req.get("url", ""),
                    "path": parsed.path,
                    "method": req.get("method", "GET"),
                    "resource_type": p.get("type", "unknown"),
                    "query": safe_query(req.get("url", "")),
                    "at_utc": now(),
                }
        elif method == "Network.responseReceived":
            resp = p.get("response", {})
            parsed = urlparse(resp.get("url", ""))
            if parsed.hostname != "sberkassa.site":
                return
            request = self.pending.get(p.get("requestId", ""), {})
            item = {
                "path": safe_path(parsed.path),
                "method": request.get("method", "unknown"),
                "resource_type": p.get("type", "unknown"),
                "status": int(resp.get("status", 0)),
                "mime_type": (resp.get("mimeType") or "unknown").split(";")[0][:80],
                "query": request.get("query", {}),
                "from_disk_cache": bool(resp.get("fromDiskCache", False)),
                "from_service_worker": bool(resp.get("fromServiceWorker", False)),
                "at_utc": now(),
                "request_id": p.get("requestId", ""),
                "base64_encoded": False,
            }
            self.responses.append(item)
        elif method == "Network.loadingFailed":
            self.errors.append({"request_id": p.get("requestId", ""), "error": str(p.get("errorText", ""))[:100], "at_utc": now()})

    def drain(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                raw = self.ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            self.handle(json.loads(raw))

    def fetch_bodies(self):
        for item in self.responses:
            if item.get("resource_type") not in ("XHR", "Fetch") or "json" not in item.get("mime_type", "").lower():
                continue
            rid = item.pop("request_id", "")
            if not rid:
                continue
            try:
                body_result = self.command("Network.getResponseBody", {"requestId": rid}, timeout=4)
                body = body_result.get("body", "")
                if len(body) > MAX_BODY:
                    item["body_inspection"] = "skipped_body_too_large"
                    continue
                raw = base64.b64decode(body) if body_result.get("base64Encoded") else body.encode("utf-8", "replace")
                parsed = json.loads(raw.decode("utf-8", "replace"))
                paths, samples, count = inspect_json(parsed)
                item["json_valid"] = True
                item["top_level_type"] = type(parsed).__name__
                item["top_level_count"] = count
                item["schema_paths"] = paths
                item["safe_samples"] = samples
            except Exception as exc:
                item["json_valid"] = False
                item["body_inspection"] = type(exc).__name__

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def main():
    page = next((x for x in targets() if "sberkassa.site/exchange" in x.get("url", "")), None)
    if not page:
        raise RuntimeError("Authenticated Sberkassa /exchange tab not found; diagnostic must run after manual E-ID handoff")
    cdp = Discovery(page)
    report = {
        "schema_version": 1,
        "source": "sberkassa.site",
        "mode": "authenticated_exchange_to_deals_read_only_discovery",
        "started_at_utc": now(),
        "target_id": page.get("id"),
        "instrumentation": ["Page.enable", "Network.enable", "Network.setCacheDisabled"],
        "navigations": [],
        "responses": [],
        "network_errors": [],
        "limitations": [
            "No raw response bodies are stored",
            "No cookies, authorization headers, tokens, page text, or storage values are collected",
            "Only JSON schema paths and allowlisted numeric/currency/time samples are retained",
        ],
    }
    try:
        cdp.command("Page.enable")
        cdp.command("Network.enable", {"maxTotalBufferSize": 20_000_000, "maxResourceBufferSize": 2_000_000})
        cdp.command("Network.setCacheDisabled", {"cacheDisabled": True})
        cdp.command("Page.navigate", {"url": "https://sberkassa.site/deals#tab-3"})
        print("SBERKASSA_DIAGNOSTIC_ARMED_BEFORE_DEALS_NAVIGATION=YES", flush=True)
        print("SBERKASSA_DIAGNOSTIC_PAGE_OPENED=/deals#tab-3", flush=True)
        deadline = time.monotonic() + DEADLINE
        last_count = 0
        stable_since = time.monotonic()
        while time.monotonic() < deadline:
            cdp.drain(2)
            if len(cdp.responses) != last_count:
                last_count = len(cdp.responses)
                stable_since = time.monotonic()
            current = next((x for x in targets() if x.get("id") == page.get("id")), None)
            current_url = current.get("url", "") if current else ""
            if current_url and urlparse(current_url).hostname == "sberkassa.site" and urlparse(current_url).path == "/deals":
                latest_document = [x for x in cdp.responses if x.get("resource_type") == "Document" and x.get("path") == "/deals"]
                authenticated_document = any(x.get("status") == 200 for x in latest_document)
                if authenticated_document and time.monotonic() - stable_since > 20 and cdp.responses:
                    break
            if current_url and urlparse(current_url).hostname not in ("sberkassa.site", None):
                print("SBERKASSA_DIAGNOSTIC_MANUAL_AUTH_REQUIRED=YES", flush=True)
            if current_url and urlparse(current_url).hostname == "sberkassa.site" and urlparse(current_url).path == "/deals":
                if any(x.get("path") == "/deals" and x.get("status") == 401 for x in cdp.responses):
                    print("SBERKASSA_DIAGNOSTIC_DEALS_UNAUTHORIZED_WAITING=YES", flush=True)
        cdp.fetch_bodies()
        report["navigations"] = cdp.navs
        report["responses"] = cdp.responses[:250]
        report["network_errors"] = cdp.errors[:100]
        report["finished_at_utc"] = now()
        report["status"] = "completed" if report["responses"] else "no_sberkassa_responses_observed"
        report["authenticated_page_confirmed"] = any(x.get("path") == "/deals" and x.get("status") == 200 for x in report["responses"])
        report["offers_endpoint_seen"] = any(x.get("path") == "/public_deals/fetch" and x.get("status") == 200 for x in report["responses"])
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        STATUS.write_text(report["status"] + "\n", encoding="utf-8")
        print("SBERKASSA_DIAGNOSTIC_STATUS=" + report["status"], flush=True)
        print("SBERKASSA_DIAGNOSTIC_REPORT_WRITTEN=" + str(REPORT), flush=True)
        if not report["responses"]:
            raise SystemExit(2)
    except Exception as exc:
        report["status"] = "failed"
        report["error_type"] = type(exc).__name__
        report["finished_at_utc"] = now()
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        STATUS.write_text("failed\n", encoding="utf-8")
        print("SBERKASSA_DIAGNOSTIC_FAILED=" + type(exc).__name__, flush=True)
        raise
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
