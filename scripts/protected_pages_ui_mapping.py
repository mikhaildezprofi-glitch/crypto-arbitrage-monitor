"""Correlate naturally-issued GET JSON responses with visible UI evidence.

This is a passive read-only pass: it reloads each already-authenticated tab once,
never changes controls, and stores only currency codes, displayed rates, schema
summaries and correlation metadata. Raw response bodies and personal data are
discarded in memory.
"""
from __future__ import annotations

import base64
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import websocket

DEBUG = "http://127.0.0.1:9222"
TARGETS = Path("/tmp/shared-browser-targets.json")
OUT = Path("protected-pages-discovery")
PAGES = [
    ("sberkassa_exchange", "https://sberkassa.site/exchange", "sberkassa.site"),
    ("sberkassa_deals", "https://sberkassa.site/deals#tab-3", "sberkassa.site"),
    ("money_storage", "https://storage.money/deals#tab-3", "storage.money"),
]
CURRENCY_FIELD = re.compile(r"(?i)(currency|curr|symbol)")
SENSITIVE_FIELD = re.compile(r"(?i)(email|phone|name|address|password|token|secret|cookie|auth|session|csrf|account|user.?id|ip|passport)")
RATE_FIELD = re.compile(r"(?i)(^|_)(rate|back_rate|exchange_rate|price_rate)($|_)")
CODE = re.compile(r"^[A-Z][A-Z0-9]{1,7}$")
RATE_LABEL = re.compile(
    r"(?i)([A-Z][A-Z0-9]{1,7})\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s*([A-Z][A-Z0-9]{1,7})"
)


def now():
    return datetime.now(timezone.utc).isoformat()


def norm_number(value):
    try:
        return format(float(str(value).replace(",", ".")), ".12g")
    except (TypeError, ValueError):
        return None


def command(ws, ident, method, params=None):
    ws.send(json.dumps({"id": ident, "method": method, "params": params or {}}))
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        message = json.loads(ws.recv())
        if message.get("id") == ident:
            if message.get("error"):
                raise RuntimeError("CDP command failed: " + method)
            return message.get("result", {})
    raise TimeoutError("CDP command timed out: " + method)


def walk(value, path="$"):
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = path + "." + str(key)
            yield from walk(child, child_path)
    elif isinstance(value, list):
        yield (path, value)
        for child in value[:100]:
            yield from walk(child, path + "[]")
    else:
        yield (path, value)


def response_evidence(payload):
    currencies = set()
    rates = {}
    arrays = {}
    for path, value in walk(payload):
        leaf = path.rsplit(".", 1)[-1].replace("[]", "")
        if isinstance(value, list):
            arrays[path] = len(value)
        if SENSITIVE_FIELD.search(leaf):
            continue
        if CURRENCY_FIELD.search(leaf) and "commission" not in leaf.lower() and isinstance(value, str):
            code = value.strip().upper()
            if CODE.fullmatch(code):
                currencies.add(code)
        if RATE_FIELD.search(leaf) and "commission" not in leaf.lower() and isinstance(value, (int, float)) and not isinstance(value, bool):
            rates.setdefault(leaf.lower(), set()).add(norm_number(value))
    return {
        "currency_codes": sorted(currencies),
        "rates": {key: sorted(x for x in values if x is not None)[:30]
                  for key, values in sorted(rates.items())},
        "array_paths": {key: value for key, value in sorted(arrays.items())[:30]},
    }


def ui_evidence(snapshot):
    currencies = set(snapshot.get("currency_codes", []))
    rates = snapshot.get("rate_labels", [])
    return {
        "currency_codes": sorted(currencies),
        "rate_labels": rates[:100],
        "rate_values": sorted({norm_number(item["value"]) for item in rates
                               if norm_number(item["value"]) is not None}),
        "currency_controls": snapshot.get("currency_controls", []),
        "offer_container_count": snapshot.get("offer_container_count", 0),
        "pair_not_quoted_visible": snapshot.get("pair_not_quoted_visible", False),
    }


def correlate(response, ui):
    currency_matches = sorted(set(response["currency_codes"]) & set(ui["currency_codes"]))
    api_rate_values = sorted({
        value for values in response["rates"].values() for value in values
    })
    rate_matches = sorted(set(api_rate_values) & set(ui["rate_values"]))
    has_offer_array = any(
        path.endswith(".data") or path.endswith(".offers") or path.endswith(".deals")
        for path, count in response["array_paths"].items() if count > 0
    )
    if rate_matches and len(currency_matches) >= 2:
        confidence = "STRONG_RATE_AND_CURRENCY_MATCH"
    elif currency_matches:
        confidence = "CURRENCY_ONLY_MATCH"
    else:
        confidence = "NO_DIRECT_MATCH"
    return {
        "matched_currency_codes": currency_matches,
        "matched_rate_values": rate_matches,
        "response_has_nonempty_offer_array": has_offer_array,
        "confidence": confidence,
    }


UI_EXPRESSION = r"""(() => {
  const visible = e => {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
  };
  const clean = s => String(s || '').replace(/\s+/g, ' ').trim().slice(0, 160);
  const codes = new Set();
  const controls = [];
  for (const e of Array.from(document.querySelectorAll('select'))) {
    if (!visible(e)) continue;
    const opts = Array.from(e.options || []).map(o => clean(o.textContent || o.value))
      .filter(x => /^[A-Z][A-Z0-9]{1,7}$/.test(x));
    opts.forEach(x => codes.add(x));
    controls.push({tag: e.tagName, id: e.id || '', className: String(e.className || '').slice(0, 100),
      selected: clean(e.selectedOptions?.[0]?.textContent), option_codes: opts.slice(0, 100)});
  }
  for (const e of Array.from(document.querySelectorAll('[role=combobox], [role=listbox], [role=option]'))) {
    if (!visible(e)) continue;
    const text = clean(e.innerText || e.getAttribute('aria-label'));
    const found = text.match(/\b[A-Z][A-Z0-9]{1,7}\b/g) || [];
    found.forEach(x => codes.add(x));
    controls.push({tag: e.tagName, id: e.id || '', className: String(e.className || '').slice(0, 100),
      role: e.getAttribute('role'), visible_codes: [...new Set(found)].slice(0, 30)});
  }
  const body = document.body?.innerText || '';
  const bodyCodes = body.match(/\b[A-Z][A-Z0-9]{1,7}\b/g) || [];
  bodyCodes.forEach(x => codes.add(x));
  const rateLabels = [];
  const re = /([A-Z][A-Z0-9]{1,7})\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s*([A-Z][A-Z0-9]{1,7})/gi;
  let m;
  while ((m = re.exec(body)) !== null) {
    rateLabels.push({from: m[1].toUpperCase(), value: m[2], to: m[3].toUpperCase()});
  }
  const offerSelectors = '[class*=deal], [class*=offer], [id*=deal], [id*=offer]';
  const offerCount = Array.from(document.querySelectorAll(offerSelectors))
    .filter(visible).filter(e => e.children.length > 0).length;
  return {
    url: location.href, title: document.title, ready_state: document.readyState,
    currency_codes: [...codes].sort().slice(0, 200),
    rate_labels: rateLabels.slice(0, 100),
    currency_controls: controls.slice(0, 100),
    offer_container_count: offerCount,
    pair_not_quoted_visible: /выбранная пара валют не котируется/i.test(body)
  };
})()"""


def inspect_page(key, url, host, target_id):
    with urllib.request.urlopen(DEBUG + "/json/list", timeout=5) as response:
        targets = json.loads(response.read().decode("utf-8"))
    target = next((item for item in targets
                   if item.get("id") == target_id and item.get("type") == "page"), None)
    if not target:
        raise RuntimeError("bound Chromium tab unavailable")
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=20,
                                     suppress_origin=True)
    requests = {}
    responses = []
    try:
        command(ws, 1, "Network.enable", {
            "maxTotalBufferSize": 50000000, "maxResourceBufferSize": 5000000
        })
        command(ws, 2, "Page.enable")
        ws.send(json.dumps({"id": 3, "method": "Page.reload",
                            "params": {"ignoreCache": False}}))
        deadline = time.monotonic() + 35
        load_seen = False
        last_network = time.monotonic()
        while time.monotonic() < deadline:
            try:
                message = json.loads(ws.recv())
            except websocket.WebSocketTimeoutException:
                if load_seen and time.monotonic() - last_network > 5:
                    break
                continue
            if message.get("id") == 3:
                continue
            method = message.get("method")
            params = message.get("params", {})
            if method == "Page.loadEventFired":
                load_seen = True
            elif method == "Network.requestWillBeSent":
                last_network = time.monotonic()
                request = params.get("request", {})
                parsed = urlsplit(request.get("url", ""))
                if parsed.hostname == host:
                    requests[params.get("requestId")] = {
                        "method": str(request.get("method", "")).upper(),
                        "path": parsed.path,
                        "resource_type": params.get("type"),
                    }
            elif method == "Network.responseReceived":
                last_network = time.monotonic()
                request = requests.get(params.get("requestId"))
                if request and request["method"] == "GET":
                    response = params.get("response", {})
                    responses.append({
                        "request_id": params.get("requestId"),
                        "path": request["path"],
                        "resource_type": request["resource_type"],
                        "status": int(response.get("status", 0) or 0),
                        "mime_type": str(response.get("mimeType", "")).lower(),
                    })
            elif method in ("Network.loadingFinished", "Network.loadingFailed"):
                last_network = time.monotonic()

        snapshot_result = command(ws, 4, "Runtime.evaluate", {
            "expression": UI_EXPRESSION, "returnByValue": True, "awaitPromise": True
        })
        snapshot = snapshot_result.get("result", {}).get("value")
        if not isinstance(snapshot, dict):
            raise RuntimeError("UI evidence snapshot unavailable")
        ui = ui_evidence(snapshot)
        mapped = []
        errors = []
        for index, item in enumerate(responses):
            mapping = {
                "path": item["path"], "method": "GET", "status": item["status"],
                "mime_type": item["mime_type"], "resource_type": item["resource_type"],
                "body_status": "not_json_or_unavailable", "response_evidence": None,
                "ui_correlation": None,
            }
            if "json" in item["mime_type"] and 200 <= item["status"] < 300:
                try:
                    body = command(ws, 100 + index, "Network.getResponseBody",
                                   {"requestId": item["request_id"]})
                    raw = body.get("body", "")
                    if body.get("base64Encoded"):
                        raw = base64.b64decode(raw).decode("utf-8", "replace")
                    payload = json.loads(raw)
                    evidence = response_evidence(payload)
                    mapping["response_evidence"] = evidence
                    mapping["ui_correlation"] = correlate(evidence, ui)
                    mapping["body_status"] = "SANITIZED_EVIDENCE_CAPTURED"
                except Exception as exc:
                    mapping["body_status"] = "BODY_UNAVAILABLE_OR_INVALID_JSON"
                    errors.append({"path": item["path"], "error_type": type(exc).__name__})
            mapped.append(mapping)

        # Collapse duplicate path/status/MIME observations without losing counts.
        grouped = {}
        for item in mapped:
            key_tuple = (item["path"], item["status"], item["mime_type"])
            if key_tuple not in grouped:
                grouped[key_tuple] = item
                item["observed_request_count"] = 1
            else:
                grouped[key_tuple]["observed_request_count"] += 1
        return {
            "schema_version": 1, "page_key": key, "requested_url": url,
            "final_url": snapshot.get("url"), "captured_at_utc": now(),
            "ui_evidence": ui, "request_mappings": list(grouped.values()),
            "errors": errors,
            "limitations": [
                "Correlation is based on response field semantics plus exact visible currency/rate matches in the post-load DOM.",
                "Currency-only matches are suggestive and do not prove a full dropdown catalogue.",
                "No control was clicked, changed, submitted or populated by this inspector.",
                "Raw response bodies and personal/account values are discarded in memory.",
                "A UI value with no matching response remains explicitly unresolved.",
            ],
        }
    finally:
        ws.close()


def main():
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    print("API_UI_MAPPING=STARTED", flush=True)
    results = []
    for key, url, host in PAGES:
        try:
            data = inspect_page(key, url, host, targets[url])
        except Exception as exc:
            data = {
                "schema_version": 1, "page_key": key, "requested_url": url,
                "captured_at_utc": now(), "ui_evidence": {},
                "request_mappings": [],
                "errors": [{"error_type": type(exc).__name__}],
                "limitations": ["Mapping capture failed; no mapping is asserted."],
            }
        (OUT / (key + "-api-ui-mapping.json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        results.append(data)
        # Failed/unavailable response inspection deliberately uses None for
        # ui_correlation. Treat it as unresolved instead of aborting the run.
        def confidence(item):
            correlation = item.get("ui_correlation")
            return correlation.get("confidence") if isinstance(correlation, dict) else None

        strong = sum(1 for item in data.get("request_mappings", [])
                     if confidence(item) == "STRONG_RATE_AND_CURRENCY_MATCH")
        currency = sum(1 for item in data.get("request_mappings", [])
                       if confidence(item) == "CURRENCY_ONLY_MATCH")
        print(f"API_UI_MAPPING_PAGE={key} strong={strong} currency_only={currency} "
              f"errors={len(data.get('errors', []))}", flush=True)
        time.sleep(2)

    lines = [
        "# API to UI mapping report", "",
        f"Captured at UTC: {now()}", "",
        "This report correlates naturally-issued same-origin GET JSON responses "
        "with visible currency controls and rate labels. Raw response bodies are not stored.", "",
    ]
    for data in results:
        ui = data.get("ui_evidence", {})
        lines += [f"## {data['page_key']}",
                  f"- Visible currency codes: {', '.join(ui.get('currency_codes', [])) or 'none'}",
                  f"- Visible rate labels: {len(ui.get('rate_labels', []))}",
                  f"- Visible offer containers (heuristic): {ui.get('offer_container_count', 0)}",
                  ""]
        for item in data.get("request_mappings", []):
            corr = item.get("ui_correlation") or {}
            evidence = item.get("response_evidence") or {}
            lines.append(
                f"- GET {item['path']}: HTTP {item['status']}; "
                f"currency matches={','.join(corr.get('matched_currency_codes', [])) or 'none'}; "
                f"rate matches={','.join(corr.get('matched_rate_values', [])) or 'none'}; "
                f"confidence={corr.get('confidence', 'UNRESOLVED')}."
            )
            if evidence.get("array_paths"):
                lines.append("  - Response arrays: " + ", ".join(
                    f"{path}={count}" for path, count in list(evidence["array_paths"].items())[:8]))
        if data.get("errors"):
            lines.append(f"- Capture errors: {len(data['errors'])}")
        lines.append("")
    lines += [
        "## Interpretation rules", "",
        "- STRONG_RATE_AND_CURRENCY_MATCH: a response contains rate fields and at least two "
        "currency codes that exactly match visible UI evidence.",
        "- CURRENCY_ONLY_MATCH: one or more response currency codes match visible UI evidence; "
        "this is not proof that the response supplies every dropdown option.",
        "- NO_DIRECT_MATCH: no exact currency/rate match was found.",
        "- The inspector does not infer mappings from endpoint names alone.",
        "- Any displayed rate without an exact response match remains unresolved.",
        "- No currency pairs, directions, freshness rules or fee treatment are inferred.",
    ]
    (OUT / "API_UI_MAPPING_REPORT.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("API_UI_MAPPING_COMPLETE=YES", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
