"""Pure, read-only Sberkassa offer quote rules.

The active page direction selects the source rate field:
- RUB -> ERUB uses back_rate;
- ERUB -> RUB uses rate.

Freshness is independent from rate selection and uses create_time.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any


FRESHNESS_WINDOW = timedelta(minutes=15)
MAX_OFFERS = 20
FROM_KEYS = ("from", "from_currency", "give_currency", "currency_from", "source_currency", "src")
TO_KEYS = ("to", "to_currency", "receive_currency", "currency_to", "target_currency", "dst")


@dataclass(frozen=True)
class SberkassaOfferQuote:
    rate: Decimal | None
    fresh: bool
    fresh_offer_created_at: datetime | None
    matching_offer_count: int
    selected_offer_count: int
    reason: str | None = None

    @property
    def available(self) -> bool:
        return self.fresh and self.rate is not None and self.reason is None


def _currency_code(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("code", "symbol", "name", "currency"):
            result = _currency_code(value.get(key))
            if result:
                return result
        return None
    if isinstance(value, str):
        normalized = value.strip().upper()
        return normalized if normalized in {"ERUB", "RUB"} else None
    return None


def _direction_matches(offer: dict[str, Any]) -> bool:
    source = next((_currency_code(offer.get(key)) for key in FROM_KEYS if _currency_code(offer.get(key))), None)
    target = next((_currency_code(offer.get(key)) for key in TO_KEYS if _currency_code(offer.get(key))), None)
    return source == "ERUB" and target == "RUB"


def _parse_created_at(value: Any) -> datetime | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().replace(".", "", 1).isdigit()):
            stamp = float(value)
            if stamp > 100_000_000_000:
                stamp /= 1000
            return datetime.fromtimestamp(stamp, tz=timezone.utc)
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return None


def _parse_rate(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        rate = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return rate if rate.is_finite() and rate > 0 else None


def _offer_rows(payload: Any):
    """Yield each offer-like dictionary once, preserving source order."""
    seen: set[int] = set()

    def walk(node: Any):
        if isinstance(node, dict):
            identity = id(node)
            if identity in seen:
                return
            seen.add(identity)
            if "back_rate" in node:
                yield node
                return
            for value in node.values():
                if isinstance(value, (dict, list)):
                    yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                if isinstance(value, (dict, list)):
                    yield from walk(value)

    yield from walk(payload)


def _offer_time_rows(payload: Any):
    """Yield time-bearing offer rows independently of rate fields."""
    seen: set[int] = set()

    def walk(node: Any):
        if isinstance(node, dict):
            identity = id(node)
            if identity in seen:
                return
            seen.add(identity)
            if "create_time" in node:
                yield node
            for value in node.values():
                if isinstance(value, (dict, list)):
                    yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                if isinstance(value, (dict, list)):
                    yield from walk(value)

    yield from walk(payload)



def extract_erub_rub_offer_records(payload: Any, limit: int = 500) -> list[dict[str, str | None]]:
    """Extract original back_rate/rate/create_time fields, preserving source order."""
    if limit < 1:
        raise ValueError("limit must be positive.")
    records: list[dict[str, str | None]] = []
    seen: set[int] = set()

    def walk(node: Any, depth: int = 0) -> None:
        if depth > 12 or len(records) >= limit:
            return
        if isinstance(node, dict):
            identity = id(node)
            if identity in seen:
                return
            seen.add(identity)
            if "back_rate" in node:
                back_rate = node.get("back_rate")
                create_time = node.get("create_time")
                rate = node.get("rate")
                record = {
                    "back_rate": str(back_rate)[:64] if back_rate is not None else None,
                    "create_time": str(create_time)[:64] if create_time is not None else None,
                }
                if rate is not None:
                    record["rate"] = str(rate)[:64]
                records.append(record)
                return
            for child in node.values():
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)
        elif isinstance(node, list):
            for child in node:
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)

    walk(payload)
    return records


def build_erub_rub_offer_quote(
    payload: Any,
    *,
    now: datetime | None = None,
) -> SberkassaOfferQuote:
    """Evaluate freshness across all matching offers and average first 20 rates."""
    collected_at = now or datetime.now(timezone.utc)
    if collected_at.tzinfo is None:
        collected_at = collected_at.replace(tzinfo=timezone.utc)
    collected_at = collected_at.astimezone(timezone.utc)
    cutoff = collected_at - FRESHNESS_WINDOW

    matching = [row for row in _offer_rows(payload) if _direction_matches(row)]
    fresh_times = [
        created
        for row in matching
        if (created := _parse_created_at(row.get("create_time"))) is not None
        and cutoff <= created <= collected_at
    ]
    freshest = max(fresh_times) if fresh_times else None

    valid_rates = [
        rate for row in matching
        if (rate := _parse_rate(row.get("back_rate"))) is not None
    ]
    selected_rates = valid_rates[:MAX_OFFERS]
    if len(selected_rates) < MAX_OFFERS:
        return SberkassaOfferQuote(
            None, freshest is not None, freshest, len(matching),
            len(selected_rates), "fewer_than_20_valid_back_rates",
        )

    average = sum(selected_rates, Decimal("0")) / Decimal(MAX_OFFERS)
    if freshest is None:
        return SberkassaOfferQuote(average, False, None, len(matching), MAX_OFFERS, "no_offer_created_within_15_minutes")
    return SberkassaOfferQuote(average, True, freshest, len(matching), MAX_OFFERS)


def build_page_selected_offer_quote(
    payload: Any,
    *,
    from_currency: str,
    to_currency: str,
    now: datetime | None = None,
) -> tuple[SberkassaOfferQuote, str]:
    """Average the source field selected by the page's actual currency direction."""
    direction = (str(from_currency).upper(), str(to_currency).upper())
    rate_fields = {
        ("RUB", "ERUB"): "back_rate",
        ("ERUB", "RUB"): "rate",
    }
    rate_field = rate_fields.get(direction)
    if rate_field is None:
        return (
            SberkassaOfferQuote(None, False, None, 0, 0, "unsupported_page_currency_direction"),
            "",
        )

    collected_at = now or datetime.now(timezone.utc)
    if collected_at.tzinfo is None:
        collected_at = collected_at.replace(tzinfo=timezone.utc)
    collected_at = collected_at.astimezone(timezone.utc)
    cutoff = collected_at - FRESHNESS_WINDOW

    def matches(row: dict[str, Any]) -> bool:
        source = next((_currency_code(row.get(key)) for key in FROM_KEYS if _currency_code(row.get(key))), None)
        target = next((_currency_code(row.get(key)) for key in TO_KEYS if _currency_code(row.get(key))), None)
        return (source, target) == direction

    matching = [row for row in _offer_rows(payload) if matches(row)]
    # Freshness is a separate page-level check, not tied to valid rate rows.
    fresh_times = [
        created
        for row in _offer_time_rows(payload)
        if (created := _parse_created_at(row.get("create_time"))) is not None
        and cutoff <= created <= collected_at
    ]
    freshest = max(fresh_times) if fresh_times else None
    valid_rates = [
        rate for row in matching
        if (rate := _parse_rate(row.get(rate_field))) is not None
    ]
    selected_rates = valid_rates[:MAX_OFFERS]
    if len(selected_rates) < MAX_OFFERS:
        return (
            SberkassaOfferQuote(
                None, freshest is not None, freshest, len(matching),
                len(selected_rates), "fewer_than_20_valid_back_rates",
            ),
            rate_field,
        )

    average = sum(selected_rates, Decimal("0")) / Decimal(MAX_OFFERS)
    if freshest is None:
        return (
            SberkassaOfferQuote(average, False, None, len(matching), MAX_OFFERS, "no_offer_created_within_15_minutes"),
            rate_field,
        )
    return SberkassaOfferQuote(average, True, freshest, len(matching), MAX_OFFERS), rate_field


class SberkassaSnapshotQuoteProvider:
    """Read the latest page-selected RUB/ERUB offers from the public-deals query."""

    def __init__(self, snapshot_path: str = "sberkassa-current-inspection.json", *, max_snapshot_age_seconds: int = 900):
        if max_snapshot_age_seconds <= 0:
            raise ValueError("max_snapshot_age_seconds must be positive.")
        self.snapshot_path = snapshot_path
        self.max_snapshot_age_seconds = max_snapshot_age_seconds

    def fetch_quote(self):
        import json
        from pathlib import Path

        from ..models import Quote

        try:
            artifact = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise RuntimeError("Sberkassa authenticated inspection snapshot is missing.") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Sberkassa inspection snapshot cannot be read.") from exc

        if not isinstance(artifact, dict) or artifact.get("source") != "sberkassa.site" or artifact.get("read_only") is not True:
            raise RuntimeError("Sberkassa snapshot source or read-only marker is invalid.")
        try:
            captured_at = datetime.fromisoformat(str(artifact["captured_at_utc"]).replace("Z", "+00:00"))
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("Sberkassa snapshot capture time is missing or invalid.") from exc
        if captured_at.tzinfo is None:
            captured_at = captured_at.replace(tzinfo=timezone.utc)
        captured_at = captured_at.astimezone(timezone.utc)
        age = (datetime.now(timezone.utc) - captured_at).total_seconds()
        if age < -60 or age > self.max_snapshot_age_seconds:
            raise RuntimeError("Sberkassa inspection snapshot is future-dated or stale.")

        page = artifact.get("pages", {}).get("deals_everyone_offers", {})
        if page.get("url_path") != "/deals#tab-3":
            raise RuntimeError("Sberkassa snapshot is not from the Everyone Offers deals tab.")
        request = page.get("offer_request", {})
        records = page.get("offer_records")
        batches = page.get("offer_batches")
        if isinstance(batches, list) and batches:
            # The collector stores only the most recently observed page request.
            selected_batch = batches[-1]
            if not isinstance(selected_batch, dict):
                raise RuntimeError("Sberkassa snapshot contains a malformed page-request batch.")
            request = selected_batch.get("request", {})
            records = selected_batch.get("records")
        direction = (request.get("from"), request.get("to"))
        rate_fields = {("RUB", "ERUB"): "back_rate", ("ERUB", "RUB"): "rate"}
        rate_field = rate_fields.get(direction)
        if (
            request.get("path") != "/public_deals/fetch"
            or request.get("status") != 200
            or rate_field is None
        ):
            raise RuntimeError("Sberkassa snapshot has no supported page-originated RUB/ERUB request.")
        if not isinstance(records, list) or not records:
            raise RuntimeError("Sberkassa snapshot contains no offers for the page-selected direction.")

        normalized = []
        for row in records:
            if not isinstance(row, dict):
                raise RuntimeError("Sberkassa snapshot contains a malformed offer record.")
            normalized.append({
                "from_currency": request["from"],
                "to_currency": request["to"],
                "back_rate": row.get("back_rate"),
                "rate": row.get("rate"),
                "create_time": row.get("create_time"),
            })
        result, selected_rate_field = build_page_selected_offer_quote(
            {"offers": normalized},
            from_currency=request["from"],
            to_currency=request["to"],
            now=captured_at,
        )
        if not result.available or result.rate is None:
            raise RuntimeError(result.reason or f"Sberkassa {rate_field} quote is unavailable.")
        return Quote(
            source="Sberkassa",
            pair="ERUB/RUB",
            base_currency="ERUB",
            quote_currency="RUB",
            rate=result.rate,
            observed_at=captured_at,
        )


class SberkassaExchangeSnapshotQuoteProvider:
    """Validate the sanitized /exchange browser artifact for RUB -> USDT.

    The approved freshness anchor is Chromium's Page.loadEventFired timestamp
    for /exchange. This is deliberately distinct from the artifact write time.
    """

    def __init__(
        self,
        snapshot_path: str = "sberkassa-exchange-inspection.json",
        *,
        max_snapshot_age_seconds: int = 900,
    ):
        if max_snapshot_age_seconds <= 0:
            raise ValueError("max_snapshot_age_seconds must be positive.")
        self.snapshot_path = snapshot_path
        self.max_snapshot_age_seconds = max_snapshot_age_seconds

    @staticmethod
    def _timestamp(value: Any, field: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"Sberkassa exchange {field} is missing or invalid.") from exc
        if parsed.tzinfo is None:
            raise RuntimeError(f"Sberkassa exchange {field} must include a timezone.")
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _displayed_rate(value: Any) -> Decimal:
        import re

        if not isinstance(value, str):
            raise RuntimeError("Sberkassa exchange displayed rate text is missing.")
        match = re.fullmatch(
            r"\s*1\s*RUB\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s*USDT\s*",
            value,
            flags=re.IGNORECASE,
        )
        if not match:
            raise RuntimeError("Sberkassa exchange displayed rate text is not a RUB -> USDT rate.")
        try:
            rate = Decimal(match.group(1).replace(",", "."))
        except InvalidOperation as exc:
            raise RuntimeError("Sberkassa exchange displayed rate is invalid.") from exc
        if not rate.is_finite() or rate <= 0:
            raise RuntimeError("Sberkassa exchange displayed rate must be finite and positive.")
        return rate

    def fetch_quote(self):
        import json
        from pathlib import Path

        from ..models import Quote

        try:
            artifact = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise RuntimeError("Sberkassa exchange inspection snapshot is missing.") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Sberkassa exchange inspection snapshot cannot be read.") from exc

        if not isinstance(artifact, dict):
            raise RuntimeError("Sberkassa exchange snapshot must be a JSON object.")
        if (
            artifact.get("source") != "sberkassa.site"
            or artifact.get("page") != "/exchange"
            or artifact.get("read_only") is not True
        ):
            raise RuntimeError("Sberkassa exchange snapshot source, page, or read-only marker is invalid.")
        if artifact.get("http_methods_allowed") != ["GET"]:
            raise RuntimeError("Sberkassa exchange snapshot is not verified GET-only.")
        if artifact.get("blocked_non_get_request_count") != 0:
            raise RuntimeError("Sberkassa exchange snapshot reports blocked non-GET requests.")
        if artifact.get("freshness_basis") != "successful_exchange_page_load_time":
            raise RuntimeError("Sberkassa exchange freshness basis is invalid.")
        if artifact.get("rate_capture_mode") != "single_displayed_rate":
            raise RuntimeError("Sberkassa exchange rate capture mode is invalid.")

        page_loaded_at = self._timestamp(artifact.get("page_loaded_at_utc"), "page load time")
        observed_at = self._timestamp(artifact.get("observed_at_utc"), "observation time")
        captured_at = self._timestamp(artifact.get("captured_at_utc"), "capture time")
        if observed_at != page_loaded_at:
            raise RuntimeError("Sberkassa exchange observation time does not match the page load time.")

        now = datetime.now(timezone.utc)
        age = (now - page_loaded_at).total_seconds()
        capture_age = (now - captured_at).total_seconds()
        if age < -60 or age > self.max_snapshot_age_seconds:
            raise RuntimeError("Sberkassa exchange page load is future-dated or stale.")
        if capture_age < -60 or capture_age > self.max_snapshot_age_seconds:
            raise RuntimeError("Sberkassa exchange artifact capture is future-dated or stale.")

        selection = artifact.get("ui_selection")
        if not isinstance(selection, dict) or selection.get("selection_confirmed") is not True:
            raise RuntimeError("Sberkassa exchange currency selection is not confirmed.")
        if selection.get("selected_pair") != {"from": "RUB", "to": "USDT"}:
            raise RuntimeError("Sberkassa exchange selected pair is not RUB -> USDT.")
        if selection.get("sell_amount_entered") is not False or selection.get("exchange_submit_clicked") is not False:
            raise RuntimeError("Sberkassa exchange inspection exceeded the approved read-only scope.")

        rate = self._displayed_rate(selection.get("displayed_rate_text"))
        return Quote(
            source="Sberkassa Exchange",
            pair="RUB/USDT",
            base_currency="RUB",
            quote_currency="USDT",
            rate=rate,
            observed_at=page_loaded_at,
        )
