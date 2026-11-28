"""Sanitized schema capture for naturally-issued same-origin GET JSON responses."""
from __future__ import annotations
import base64, json, re, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
import websocket

DEBUG = "http://127.0.0.1:9222"
TARGETS = Path("/tmp/shared-browser-targets.json")
OUT = Path("protected-pages-discovery")
PAGES = [
    ("sberkassa_exchange", "https://sberkassa.site/exchange", "sberkassa.site", None),
    ("sberkassa_deals", "https://sberkassa.site/deals#tab-3", "sberkassa.site",
     {"/api/get_wallets", "/api/get_deals", "/public_deals/fetch"}),
    ("money_storage", "https://storage.money/deals#tab-3", "storage.money",
     {"/api/get_wallets", "/api/get_deals", "/public_deals/fetch"}),
]
SENSITIVE = re.compile(r"(?i)(email|phone|mobile|name|address|password|token|secret|cookie|auth|session|csrf|account|user.?id|ip|passport|wallet.?address)")
SAFE = re.compile(r"(?i)(currency|curr|symbol|code|rate|price|status|direction|from|to|count|total|page|limit|offset|success|type|pair)$")


def now():
    return datetime.now(timezone.utc).isoformat()


def schema(value, path="$", depth=0, out=None):
    if out is None:
        out = {}
    if depth > 12:
        return out
    typ = ("null" if value is None else "boolean" if isinstance(value, bool) else
           "number" if isinstance(value, (int, float)) else "string" if isinstance(value, str) else
           "array" if isinstance(value, list) else "object" if isinstance(value, dict) else "other")
    entry = out.setdefault(path, {"types": [], "occurrences": 0, "sample": None})
    if typ not in entry["types"]:
        entry["types"].append(typ)
    entry["occurrences"] += 1
    leaf = path.rsplit(".", 1)[-1].replace("[]", "")
    if entry["sample"] is None and SAFE.search(leaf) and not SENSITIVE.search(leaf):
        if typ in ("number", "boolean"):
            entry["sample"] = value
        elif typ == "string" and len(value) <= 48 and not re.search(r"@|\d{7,}", value):
            entry["sample"] = value
    if isinstance(value, dict):
        for key, child in value.items():
            if not SENSITIVE.search(str(key)):
                schema(child, path + "." + str(key), depth + 1, out)
    elif isinstance(value, list):
        entry["array_length"] = len(value)
        for child in value[:5]:
            schema(child, path + "[]", depth + 1, out)
    return out


def command(ws, ident, method, params=None):
    ws.send(json.dumps({"id": ident, "method": method, "params": params or {}}))
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        message = json.loads(ws.recv())
        if message.get("id") == ident:
            if message.get("error"):
                raise RuntimeError("CDP command failed")
            return message.get("result", {})
    raise TimeoutError("CDP command timeout")


def inspect_page(key, url, host, allow, target_id):
    with urllib.request.urlopen(DEBUG + "/json/list", timeout=5) as response:
        targets = json.loads(response.read().decode("utf-8"))
    target = next((x for x in targets if x.get("id") == target_id and x.get("type") == "page"), None)
    if not target:
        raise RuntimeError("bound tab unavailable")
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=15, suppress_origin=True)
    responses, errors = [], []
    try:
        command(ws, 1, "Network.enable", {"maxTotalBufferSize": 2000000, "maxResourceBufferSize": 500000})
        command(ws, 2, "Page.enable")
        ws.send(json.dumps({"id": 3, "method": "Page.reload", "params": {"ignoreCache": False}}))
        requests = {}
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            try:
                message = json.loads(ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            if message.get("id") == 3:
                continue
            method, params = message.get("method"), message.get("params", {})
            if method == "Network.requestWillBeSent":
                request = params.get("request", {})
                parsed = urlsplit(request.get("url", ""))
                if parsed.hostname == host and (allow is None or parsed.path in allow):
                    requests[params.get("requestId")] = {
                        "method": str(request.get("method", "")).upper(),
                        "path": parsed.path, "resource_type": params.get("type")}
            elif method == "Network.responseReceived":
                request = requests.get(params.get("requestId"))
                if not request or request["method"] != "GET":
                    continue
                response = params.get("response", {})
                mime = str(response.get("mimeType", "")).lower()
                status = int(response.get("status", 0) or 0)
                responses.append({
                    "request_id": params.get("requestId"), "path": request["path"],
                    "resource_type": request["resource_type"], "status": status,
                    "mime_type": mime, "body_status": "not_json_or_unavailable", "schema": None})
        # Read bodies only after event collection, so CDP command replies cannot consume
        # other Network events from the same websocket stream.
        for body_index, item in enumerate(responses):
            if "json" not in item["mime_type"] or not 200 <= item["status"] < 300:
                continue
            try:
                body = command(ws, 100 + body_index, 
                               "Network.getResponseBody", {"requestId": item["request_id"]})
                raw = body.get("body", "")
                if body.get("base64Encoded"):
                    raw = base64.b64decode(raw).decode("utf-8", "replace")
                item["schema"] = schema(json.loads(raw))
                item["body_status"] = "SCHEMA_CAPTURED"
            except Exception as exc:
                item["body_status"] = "BODY_UNAVAILABLE_OR_INVALID_JSON"
                errors.append({"path": item["path"], "error_type": type(exc).__name__})
        grouped = {}
        for item in responses:
            item.pop("request_id", None)
            group_key = (item["path"], item["status"], item["mime_type"])
            if group_key not in grouped:
                grouped[group_key] = item
                item["observed_request_count"] = 1
            else:
                grouped[group_key]["observed_request_count"] += 1
        return {
            "page_key": key, "requested_url": url, "captured_at_utc": now(),
            "request_inventory": list(grouped.values()), "errors": errors,
            "limitations": [
                "Only naturally-issued same-origin GET JSON responses are inspected; Exchange captures all same-origin paths, while Deals and Money Storage use the explicit endpoint allowlist.",
                "One ordinary page reload is used to observe requests; no request is replayed.",
                "Raw bodies are parsed in memory and discarded after schema extraction.",
                "Sensitive-key branches and identifying string samples are omitted.",
                "No UI-field mapping is asserted without independent evidence."]}
    finally:
        ws.close()


def main():
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    print("API_SCHEMA_INSPECTION=STARTED", flush=True)
    results = []
    for key, url, host, allow in PAGES:
        try:
            data = inspect_page(key, url, host, allow, targets[url])
        except Exception as exc:
            data = {"page_key": key, "requested_url": url, "captured_at_utc": now(),
                    "request_inventory": [], "errors": [{"error_type": type(exc).__name__}]}
        (OUT / (key + "-api-schema.json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        results.append(data)
        print("API_SCHEMA_PAGE=%s endpoints=%s errors=%s" %
              (key, len(data["request_inventory"]), len(data.get("errors", []))), flush=True)
        time.sleep(2)
    lines = ["# Sanitized API response schema inspection", "",
             "Only page-originated GET responses from the explicit same-origin allowlist were inspected.",
             "Raw bodies, headers, cookies, storage and identifying values were not persisted.", ""]
    for data in results:
        lines += ["## " + data["page_key"], ""]
        for item in data["request_inventory"]:
            lines.append("- GET %s: HTTP %s, MIME %s, %s, observations %s." %
                         (item["path"], item["status"], item["mime_type"],
                          item["body_status"], item.get("observed_request_count", 1)))
            if item.get("schema"):
                lines.append("  - Schema paths: %s; detailed field/type inventory is in the JSON artifact." %
                             len(item["schema"]))
        if not data["request_inventory"]:
            lines.append("No allowlisted JSON GET response schema was captured.")
        lines.append("")
    lines += ["## Interpretation limits", "",
              "- Endpoint presence does not prove it populates a specific UI component.",
              "- No request was replayed and no UI control was changed.",
              "- This is not a complete currency catalogue or a validated quote source."]
    (OUT / "API_SCHEMA_INSPECTION_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("API_SCHEMA_INSPECTION_COMPLETE=YES", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
