"""Read-only Sberkassa API collector for an already authenticated Chromium session.

The collector observes the naturally issued same-origin /public_deals/fetch
response through CDP. It does not replay requests, inspect the DOM, read browser
storage, or access cookies/authorization headers.
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qs, urlparse


DEBUG_ENDPOINT = "http://127.0.0.1:9222/json/list"
TARGET_URL = "https://sberkassa.site/deals#tab-3"
API_HOST = "sberkassa.site"
API_PATH_SUFFIX = "/public_deals/fetch"
AUTH_STATUS_FILE = Path(os.environ.get("SBERKASSA_AUTH_STATUS_FILE", "/tmp/sberkassa-auth-status"))
REPORT_PATH = Path(os.environ.get("SBERKASSA_API_REPORT_PATH", "sberkassa-api-collection-report.json"))
OFFERS_PATH = Path(os.environ.get("SBERKASSA_API_OFFERS_PATH", "sberkassa-current-offers.json"))
COLLECTION_TIMEOUT_SECONDS = int(os.environ.get("SBERKASSA_API_TIMEOUT_SECONDS", "90"))
MAX_RESPONSE_BYTES = 5_000_000
MAX_OFFERS = 20
FRESHNESS_WINDOW = timedelta(minutes=15)


class CollectionError(RuntimeError):
    """A safe, user-facing collection failure."""


class StepReporter:
    def __init__(self) -> None:
        self.steps: list[dict] = []
        self.started_at = datetime.now(timezone.utc)

    def log(self, step: str, status: str, message: str, **details: object) -> None:
        entry = {
            "time_utc": datetime.now(timezone.utc).isoformat(),
            "step": step,
            "status": status,
            "message": message,
        }
        if details:
            entry["details"] = details
        self.steps.append(entry)
        print(
            "SBERKASSA_STEP=%s STATUS=%s MESSAGE=%s DETAILS=%s"
            % (step, status, message, json.dumps(details, ensure_ascii=False, sort_keys=True)),
            flush=True,
        )

    def save(self, result: dict | None = None, error: dict | None = None) -> None:
        report = {
            "schema_version": 1,
            "source": "sberkassa.site",
            "target": TARGET_URL,
            "started_at_utc": self.started_at.isoformat(),
            "finished_at_utc": datetime.now(timezone.utc).isoformat(),
            "steps": self.steps,
            "result": result,
            "error": error,
            "read_only": True,
            "data_fields_used": ["back_rate", "create_time"],
            "data_fields_not_used_or_saved": ["rate"],
            "prohibited_sources_not_used": ["DOM", "IndexedDB", "Cache Storage", "cookies", "authorization headers"],
        }
        REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_rate(value: object) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise CollectionError("В предложении отсутствует корректный back_rate.")
    try:
        parsed = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        raise CollectionError("Обнаружено некорректное значение back_rate.") from None
    if not parsed.is_finite() or parsed <= 0:
        raise CollectionError("back_rate должен быть конечным положительным числом.")
    return parsed


def parse_create_time(value: object) -> datetime | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            stamp = float(value)
            if stamp > 100_000_000_000:
                stamp /= 1000
            return datetime.fromtimestamp(stamp, tz=timezone.utc)
        text = str(value).strip()
        if not text:
            return None
        if text.replace(".", "", 1).isdigit():
            stamp = float(text)
            if stamp > 100_000_000_000:
                stamp /= 1000
            return datetime.fromtimestamp(stamp, tz=timezone.utc)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def offer_rows(payload: object) -> list[dict]:
    """Find offer objects by back_rate, preserving API order and deduplicating."""
    rows: list[dict] = []
    seen: set[int] = set()

    def walk(node: object, depth: int = 0) -> None:
        if depth > 16:
            return
        if isinstance(node, dict):
            identity = id(node)
            if identity in seen:
                return
            seen.add(identity)
            if "back_rate" in node:
                rows.append(node)
                return
            for child in node.values():
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)
        elif isinstance(node, list):
            for child in node:
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)

    walk(payload)
    return rows


def create_times(payload: object) -> list[object]:
    """Find create_time values independently from rate-bearing rows."""
    values: list[object] = []
    seen: set[int] = set()

    def walk(node: object, depth: int = 0) -> None:
        if depth > 16:
            return
        if isinstance(node, dict):
            identity = id(node)
            if identity in seen:
                return
            seen.add(identity)
            if "create_time" in node:
                values.append(node.get("create_time"))
            for child in node.values():
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)
        elif isinstance(node, list):
            for child in node:
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)

    walk(payload)
    return values


def evaluate_payload(payload: object, now: datetime | None = None) -> dict:
    collected_at = now or datetime.now(timezone.utc)
    if collected_at.tzinfo is None:
        collected_at = collected_at.replace(tzinfo=timezone.utc)
    collected_at = collected_at.astimezone(timezone.utc)

    if isinstance(payload, dict) and "result" in payload and payload.get("result") != "ok":
        raise CollectionError("API вернул result, отличный от ok.")

    rows = offer_rows(payload)
    if len(rows) < MAX_OFFERS:
        raise CollectionError(
            "API вернул меньше 20 предложений с back_rate: %s." % len(rows)
        )

    parsed_rates: list[Decimal] = []
    for index, row in enumerate(rows):
        try:
            parsed_rates.append(parse_rate(row.get("back_rate")))
        except CollectionError as exc:
            raise CollectionError("Предложение %s: %s" % (index + 1, str(exc))) from None

    selected = parsed_rates[:MAX_OFFERS]
    average = sum(selected, Decimal("0")) / Decimal(MAX_OFFERS)

    cutoff = collected_at - FRESHNESS_WINDOW
    fresh_times = []
    for raw_time in create_times(payload):
        parsed_time = parse_create_time(raw_time)
        if parsed_time is not None and cutoff <= parsed_time <= collected_at:
            fresh_times.append(parsed_time)
    if not fresh_times:
        raise CollectionError("Не найдено ни одного create_time не старше 15 минут.")

    newest = max(fresh_times)
    # Persist only the two approved API fields. The rate field is never read,
    # copied, logged, or written to the artifact.
    safe_records = [
        {
            "back_rate": str(selected[index]),
            "create_time": str(rows[index].get("create_time"))[:64]
            if rows[index].get("create_time") is not None else None,
        }
        for index in range(MAX_OFFERS)
    ]
    return {
        "average_back_rate_first_20": str(average),
        "selected_offer_count": MAX_OFFERS,
        "api_offer_count": len(rows),
        "fresh_create_time_found": True,
        "freshest_create_time_utc": newest.isoformat(),
        "freshness_age_seconds": round((collected_at - newest).total_seconds(), 3),
        "offers": safe_records,
    }


def page_targets() -> list[dict]:
    request = urllib.request.Request(DEBUG_ENDPOINT, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        targets = json.loads(response.read().decode("utf-8"))
    return [
        item for item in targets
        if item.get("type") == "page"
        and item.get("webSocketDebuggerUrl")
        and urlparse(str(item.get("url", ""))).hostname == API_HOST
        and urlparse(str(item.get("url", ""))).path.rstrip("/") == "/deals"
    ]


class ApiObserver:
    def __init__(self, target: dict, reporter: StepReporter):
        import websocket

        self.ws = websocket.create_connection(
            target["webSocketDebuggerUrl"],
            timeout=2,
            suppress_origin=True,
            enable_multithread=True,
        )
        self.reporter = reporter
        self.next_id = 0
        self.requests: dict[str, dict] = {}
        self.responses: dict[str, dict] = {}
        self.payload: object | None = None
        self.api_status: int | None = None

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass

    def command(self, method: str, params: dict | None = None, timeout: float = 8) -> dict:
        import websocket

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
                    raise CollectionError("Ошибка CDP-команды %s." % method)
                return message.get("result", {})
            self.handle_event(message)
        raise CollectionError("Тайм-аут CDP-команды %s." % method)

    def handle_event(self, message: dict) -> None:
        method = message.get("method")
        params = message.get("params", {})
        if method == "Fetch.requestPaused":
            request = params.get("request", {})
            parsed = urlparse(str(request.get("url", "")))
            request_method = str(request.get("method", "UNKNOWN")).upper()
            request_id = str(params.get("requestId", ""))
            if parsed.hostname == API_HOST and request_method != "GET":
                self.next_id += 1
                self.ws.send(json.dumps({
                    "id": self.next_id,
                    "method": "Fetch.failRequest",
                    "params": {"requestId": request_id, "errorReason": "BlockedByClient"},
                }))
                self.reporter.log(
                    "non_get_request_blocked", "OK",
                    "Заблокирован не-GET запрос к Sberkassa.",
                    path=parsed.path,
                )
            else:
                self.next_id += 1
                self.ws.send(json.dumps({
                    "id": self.next_id,
                    "method": "Fetch.continueRequest",
                    "params": {"requestId": request_id},
                }))
        elif method == "Network.requestWillBeSent":
            request = params.get("request", {})
            parsed = urlparse(str(request.get("url", "")))
            if parsed.hostname == API_HOST and parsed.path.endswith(API_PATH_SUFFIX):
                request_id = str(params.get("requestId", ""))
                request_method = str(request.get("method", "UNKNOWN")).upper()
                query = parse_qs(parsed.query, keep_blank_values=True)
                source = query.get("from", [""])[0].upper()
                target = query.get("to", [""])[0].upper()
                if request_method != "GET":
                    raise CollectionError("Запрос Sberkassa API должен использовать GET.")
                if source != "ERUB" or target != "RUB":
                    raise CollectionError("Естественный API-запрос имеет неверное направление: требуется ERUB -> RUB.")
                self.requests[request_id] = {
                    "method": request_method,
                    "path": parsed.path,
                    "from": source,
                    "to": target,
                }
                self.reporter.log(
                    "api_request_seen",
                    "OK",
                    "Обнаружен естественный GET-запрос страницы к API.",
                    method=request_method,
                    path=parsed.path,
                    direction="ERUB->RUB",
                )
        elif method == "Network.responseReceived":
            request_id = str(params.get("requestId", ""))
            request = self.requests.get(request_id)
            if not request:
                return
            response = params.get("response", {})
            status = int(response.get("status", 0) or 0)
            mime = str(response.get("mimeType", "")).lower()
            self.api_status = status
            self.responses[request_id] = {
                "status": status,
                "mime": mime,
                "url": str(response.get("url", "")),
            }
            self.reporter.log(
                "api_response_received",
                "OK" if 200 <= status < 300 else "ERROR",
                "Получен ответ API.",
                http_status=status,
                content_type=mime.split(";", 1)[0],
            )
            if not 200 <= status < 300:
                raise CollectionError("Sberkassa API вернул HTTP %s." % status)
            if "json" not in mime:
                raise CollectionError("Ответ Sberkassa API не имеет JSON content-type.")
        elif method == "Network.loadingFinished":
            request_id = str(params.get("requestId", ""))
            response = self.responses.get(request_id)
            if not response or self.payload is not None:
                return
            body_result = self.command(
                "Network.getResponseBody",
                {"requestId": request_id},
                timeout=10,
            )
            body = body_result.get("body", "")
            try:
                raw = base64.b64decode(body, validate=True) if body_result.get("base64Encoded") else body.encode("utf-8")
            except Exception:
                raise CollectionError("Не удалось декодировать тело JSON-ответа API.") from None
            if len(raw) > MAX_RESPONSE_BYTES:
                raise CollectionError("Тело ответа API превышает допустимый размер 5 МБ.")
            try:
                self.payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise CollectionError("Тело ответа API не является корректным JSON.") from None
            self.reporter.log(
                "api_json_body_read",
                "OK",
                "JSON-ответ API прочитан в памяти; исходное тело не сохраняется.",
                response_bytes=len(raw),
            )


def main() -> int:
    reporter = StepReporter()
    observer = None
    try:
        reporter.log("authorization_check", "START", "Проверка результата отдельного auth-only скрипта.")
        status = AUTH_STATUS_FILE.read_text(encoding="utf-8").strip() if AUTH_STATUS_FILE.exists() else ""
        if status not in {"SBERKASSA_AUTHENTICATED", "SBERKASSA_RESTORED_PROFILE_ROUTE_STABLE"}:
            raise CollectionError("Авторизация не подтверждена auth-only скриптом: %s." % (status or "status file missing"))
        reporter.log("authorization_check", "OK", "Авторизация подтверждена; auth-only файл не изменяется.", auth_status=status)

        reporter.log("chromium_attach", "START", "Подключение к уже запущенному Chromium через CDP.")
        deadline = time.monotonic() + 30
        targets = []
        last_error = "no matching Sberkassa tab"
        while time.monotonic() < deadline:
            try:
                targets = page_targets()
                if targets:
                    break
            except Exception as exc:
                last_error = type(exc).__name__
            time.sleep(1)
        if not targets:
            raise CollectionError("Не удалось найти вкладку Sberkassa в Chromium: %s." % last_error)
        observer = ApiObserver(targets[0], reporter)
        reporter.log("chromium_attach", "OK", "CDP-подключение установлено.", tab_host=API_HOST)

        reporter.log("network_observation_enable", "START", "Включение наблюдения только за сетевыми событиями CDP.")
        observer.command("Network.enable", {"maxTotalBufferSize": 10_000_000, "maxResourceBufferSize": MAX_RESPONSE_BYTES})
        observer.command("Fetch.enable", {"patterns": [{"urlPattern": "https://sberkassa.site/*", "requestStage": "Request"}]})
        observer.command("Page.enable")
        reporter.log("network_observation_enable", "OK", "Network и Page CDP domains включены; DOM и browser storage не читаются.")

        reporter.log("deals_page_navigation", "START", "Открытие выбранной вкладки «Всем предлагают» для естественного API-запроса.")
        observer.command("Page.navigate", {"url": TARGET_URL})
        reporter.log("deals_page_navigation", "OK", "Навигация инициирована; запросы не воспроизводятся вручную.", target=TARGET_URL)

        import websocket

        reporter.log("api_wait", "START", "Ожидание естественного ответа /public_deals/fetch.")
        deadline = time.monotonic() + COLLECTION_TIMEOUT_SECONDS
        while time.monotonic() < deadline and observer.payload is None:
            observer.ws.settimeout(1)
            try:
                message = json.loads(observer.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            observer.handle_event(message)
        if observer.payload is None:
            if observer.api_status is not None:
                raise CollectionError("Ответ API не получен или тело ответа недоступно.")
            raise CollectionError("За отведённое время запрос /public_deals/fetch не обнаружен.")
        reporter.log("api_wait", "OK", "Ответ API получен.")

        reporter.log("offer_validation", "START", "Проверка back_rate и create_time.")
        result = evaluate_payload(observer.payload)
        reporter.log(
            "offer_validation",
            "OK",
            "Найдено не менее 20 корректных back_rate и хотя бы один свежий create_time.",
            api_offer_count=result["api_offer_count"],
            selected_offer_count=result["selected_offer_count"],
            freshness_age_seconds=result["freshness_age_seconds"],
        )

        OFFERS_PATH.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "source": "sberkassa.site",
                    "page": "/deals#tab-3",
                    "read_only": True,
                    "request": {
                        "method": "GET",
                        "path": API_PATH_SUFFIX,
                        "from": "ERUB",
                        "to": "RUB",
                        "status": observer.api_status,
                    },
                    "collected_at_utc": datetime.now(timezone.utc).isoformat(),
                    "data_fields_used": ["back_rate", "create_time"],
                    "data_fields_not_used_or_saved": ["rate"],
                    **result,
                },
                ensure_ascii=False,
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
        reporter.log("artifact_write", "OK", "Сохранена выборка только из back_rate и create_time.", path=str(OFFERS_PATH))
        reporter.save(result={k: v for k, v in result.items() if k != "offers"})
        reporter.log("report_write", "OK", "Пошаговый отчёт сохранён.", path=str(REPORT_PATH))
        # Rewrite after the final report_write step so that it is also included.
        reporter.save(result={k: v for k, v in result.items() if k != "offers"})
        print("SBERKASSA_API_COLLECTION=SUCCESS", flush=True)
        return 0
    except Exception as exc:
        message = str(exc) if isinstance(exc, CollectionError) else "Внутренняя ошибка: %s." % type(exc).__name__
        reporter.log("collection", "ERROR", message, error_type=type(exc).__name__)
        try:
            reporter.save(error={"type": type(exc).__name__, "message": message})
        except Exception as report_exc:
            print("SBERKASSA_REPORT_WRITE_ERROR=%s" % type(report_exc).__name__, flush=True)
        print("SBERKASSA_API_COLLECTION=FAILED", flush=True)
        return 1
    finally:
        if observer is not None:
            observer.close()


if __name__ == "__main__":
    raise SystemExit(main())
