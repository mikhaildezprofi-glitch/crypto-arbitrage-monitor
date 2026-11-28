# Protected pages: complete read-only discovery specification

Status: DOM/resource inventory, sanitized API schema capture, and passive API-to-UI correlation implemented. All three pages inspect naturally-issued same-origin GET JSON responses across all same-origin paths, without preselecting endpoint names. Live mapping evidence requires a successful authenticated run.

## Entry and navigation order

Open these three URLs in three distinct tabs, in this exact order:

1. `https://sberkassa.site/exchange`
2. `https://sberkassa.site/deals#tab-3`
3. `https://storage.money/deals#tab-3`

If any page redirects to E-ID/login, the account owner completes the normal login manually. After a successful callback, if the provider returns the tab to its homepage or another landing page, navigate that same tab back to its original protected URL. Keep the original CDP target ID bound to the requested URL across redirects. Do not infer that login succeeded merely because the homepage or HTTP 200 loaded.

## Discovery before quote calculation

The first authenticated pass is an inventory and data-flow investigation, not a quote collector. Do not assume any currency, pair, direction, default selection, or quote field in advance. In particular, do not restrict discovery to USDT/ECR, ERUB/RUB, or RUB/USDT.

For each of the three pages, inspect and record:

- final URL, redirects, page title, page load and navigation timestamps, visible section/tab, and authentication/access state;
- visible page structure: headings, labels, tables, rows, cards, pagination, filters, dropdowns, form controls, selected values, all visible currency options, and displayed rates;
- all currencies and currency identifiers actually exposed by the UI or its read-only data responses, including alternate currencies and pairs;
- scripts and relevant static resources loaded by the page, with URL path, MIME type, status and cache/service-worker origin;
- same-origin and explicitly relevant third-party requests: method, path, resource type, sanitized query parameter names/values, status, MIME type, response timing, cache metadata and redirect chain;\n- for all three pages, naturally-issued same-origin GET JSON response schemas across all observed same-origin paths, without preselecting endpoint names. Bodies are parsed in memory and reduced to key paths, types, array sizes, and limited non-identifying currency/rate/status samples;
- JSON response structure: envelope keys, nested field names and types, representative sanitized currency/direction/rate/time values, pagination metadata and counts;
- whether data is rendered server-side, embedded in HTML/state, fetched through XHR/fetch, WebSocket, EventSource, or another observable mechanism;
- the mapping between displayed UI and underlying request/response fields, including exact currency/rate matches and explicit unresolved cases;
- observed errors, missing data, blocked requests, challenge pages, and limitations. Distinguish confirmed findings from hypotheses.

Do not publish raw HTML, arbitrary response bodies, complete browser storage, cookies, authorization headers, tokens, CSRF values, personal/account data, or E-ID callback codes. Store sanitized schema/metadata and only the minimum sample values needed to prove currency/rate mapping. Redact user-identifying values and request parameters that may contain secrets.

## Per-page outputs

Produce one sanitized JSON discovery artifact per page and a Markdown report that compares all three:

- `money-storage-discovery.json`
- `sberkassa-deals-discovery.json`
- `sberkassa-exchange-discovery.json`
- `PROTECTED_PAGES_DISCOVERY_REPORT.md`\n- `money_storage-api-schema.json`, `sberkassa_deals-api-schema.json`, `sberkassa_exchange-api-schema.json`\n- `API_SCHEMA_INSPECTION_REPORT.md`
- `sberkassa_exchange-api-ui-mapping.json`, `sberkassa_deals-api-ui-mapping.json`, `money_storage-api-ui-mapping.json`
- `API_UI_MAPPING_REPORT.md`

Each artifact must include: schema version, requested/final URL, captured-at and page-load UTC times, auth/access result, visible UI inventory, currency inventory, selected/default currency pair if any, request inventory, response schema samples, UI-to-data mapping, data-flow classification, errors, limitations, and evidence confidence.

## Safety and execution constraints

- GET-only observation. The schema inspector does not replay requests. On all three pages it observes naturally-issued same-origin requests and inspects response bodies only for GET JSON responses across all same-origin paths. No endpoint paths are preselected. Non-GET responses are ignored, not blocked or modified.
- Do not click exchange, submit, create, accept, pay, deposit, withdraw, transfer, or order controls.
- Do not enter amounts or change currency selectors during the discovery pass. Record every available option as presented. If a control cannot be inspected without interaction, mark it as requiring a separate explicitly approved manual inspection.
- Do not solve CAPTCHA, bypass E-ID/MFA, evade access controls, or export/replay session material.
- Use one Chromium process and the three existing tabs. Inspect the tabs sequentially to avoid concurrent load and ambiguous request ownership.
- Do not run the quote collectors or enable scheduled polling during discovery.
- Preserve all observed currency codes/names/IDs. Do not normalize unknown currencies to a known currency or discard them because they do not match the current arbitrage route.
- A currency/pair is not a valid arbitrage input until its meaning, direction, rate units, freshness semantics, and page/UI mapping are independently established.
- Existing route-specific quote calculations remain disabled for any unverified pair. The discovery phase must not silently change project route assumptions.

## Acceptance criteria

Discovery is complete only when all three pages have separate DOM and API schema artifacts, every observed currency option and relevant data request is inventoried, the displayed values are mapped to their data source or explicitly marked unresolved, and the report clearly separates confirmed facts, hypotheses, and unknowns. A successful login or page load alone is not completion. The schema pass does not itself prove UI-to-response mapping; the separate correlation pass reports exact matches and unresolved cases.
