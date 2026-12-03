import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from arbitrage_monitor.providers.sberkassa import (
    build_erub_rub_offer_quote,
    extract_erub_rub_offer_records,
    SberkassaSnapshotQuoteProvider,
)


NOW = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


def offer(rate, created, source="ERUB", target="RUB"):
    return {
        "from_currency": source,
        "to_currency": target,
        "back_rate": rate,
        "create_time": created,
    }


class SberkassaOfferQuoteTests(unittest.TestCase):
    def test_any_offer_within_15_minutes_confirms_freshness(self):
        payload = {"data": [
            *[offer("25.0", (NOW - timedelta(hours=2)).isoformat()) for _ in range(19)],
            offer("26.0", (NOW - timedelta(minutes=14)).isoformat()),
        ]}
        quote = build_erub_rub_offer_quote(payload, now=NOW)
        self.assertTrue(quote.available)
        self.assertEqual(quote.rate, Decimal("25.05"))
        self.assertEqual(quote.selected_offer_count, 20)

    def test_freshness_does_not_filter_first_twenty_average(self):
        rows = [offer("20", (NOW - timedelta(hours=3)).isoformat()) for _ in range(20)]
        rows.append(offer("40", (NOW - timedelta(minutes=5)).isoformat()))
        quote = build_erub_rub_offer_quote({"offers": rows}, now=NOW)
        self.assertTrue(quote.available)
        self.assertEqual(quote.rate, Decimal("20"))
        self.assertEqual(quote.selected_offer_count, 20)

    def test_stale_offers_keep_average_but_quote_is_unavailable(self):
        payload = {"offers": [
            offer("25", (NOW - timedelta(minutes=16)).isoformat()) for _ in range(20)
        ]}
        quote = build_erub_rub_offer_quote(payload, now=NOW)
        self.assertFalse(quote.available)
        self.assertEqual(quote.rate, Decimal("25"))
        self.assertEqual(quote.reason, "no_offer_created_within_15_minutes")

    def test_future_timestamp_does_not_confirm_freshness(self):
        payload = {"offers": [
            offer("25", (NOW + timedelta(seconds=1)).isoformat()) for _ in range(20)
        ]}
        quote = build_erub_rub_offer_quote(payload, now=NOW)
        self.assertFalse(quote.fresh)

    def test_wrong_direction_is_excluded(self):
        payload = {"offers": [
            offer("100", NOW.isoformat(), "RUB", "ERUB"),
            *[offer("25", NOW.isoformat(), "ERUB", "RUB") for _ in range(20)],
        ]}
        quote = build_erub_rub_offer_quote(payload, now=NOW)
        self.assertEqual(quote.rate, Decimal("25"))
        self.assertEqual(quote.matching_offer_count, 20)

    def test_fewer_than_twenty_matching_offers_are_unavailable(self):
        rows = [offer("25", NOW.isoformat()) for _ in range(19)]
        quote = build_erub_rub_offer_quote({"offers": rows}, now=NOW)
        self.assertFalse(quote.available)
        self.assertIsNone(quote.rate)
        self.assertEqual(quote.selected_offer_count, 19)
        self.assertEqual(quote.reason, "fewer_than_20_matching_offers")

    def test_invalid_back_rate_in_first_twenty_blocks_quote(self):
        rows = [offer("25", NOW.isoformat()) for _ in range(20)]
        rows[7]["back_rate"] = "NaN"
        quote = build_erub_rub_offer_quote({"offers": rows}, now=NOW)
        self.assertIsNone(quote.rate)
        self.assertEqual(quote.reason, "invalid_back_rate_in_first_20")

    def test_extracts_only_rate_and_creation_time_from_api_offer_rows(self):
        payload = {
            "result": "ok",
            "data": [
                {"back_rate": "25.1", "rate": "0.0398", "create_time": 1795210000, "amount": "secret-not-retained"},
                {"nested": [{"back_rate": "25.2", "rate": "0.0396", "create_time": 1795210010}]},
            ],
        }
        records = extract_erub_rub_offer_records(payload)
        self.assertEqual(records, [
            {"back_rate": "25.1", "create_time": "1795210000"},
            {"back_rate": "25.2", "create_time": "1795210010"},
        ])

    def test_offer_extraction_preserves_order_and_applies_limit(self):
        rows = [{"back_rate": str(i), "create_time": str(i)} for i in range(5)]
        self.assertEqual(
            extract_erub_rub_offer_records({"offers": rows}, limit=3),
            [
                {"back_rate": "0", "create_time": "0"},
                {"back_rate": "1", "create_time": "1"},
                {"back_rate": "2", "create_time": "2"},
            ],
        )

    def test_offer_extraction_does_not_duplicate_same_nested_object(self):
        row = {"back_rate": "25", "create_time": "1795210000"}
        self.assertEqual(
            extract_erub_rub_offer_records({"first": row, "second": row}),
            [{"back_rate": "25", "create_time": "1795210000"}],
        )

    def test_more_than_twenty_uses_only_first_twenty_rates(self):
        rows = [offer("10", NOW.isoformat()) for _ in range(20)]
        rows.append(offer("1000", NOW.isoformat()))
        quote = build_erub_rub_offer_quote({"offers": rows}, now=NOW)
        self.assertEqual(quote.rate, Decimal("10"))
        self.assertEqual(quote.selected_offer_count, 20)

    def test_snapshot_provider_consumes_api_collector_artifact(self):
        now = datetime.now(timezone.utc)
        offers = [
            {"back_rate": "25.0", "create_time": (now - timedelta(minutes=20)).isoformat()},
            *[{"back_rate": "25.1", "create_time": (now - timedelta(minutes=20)).isoformat()} for _ in range(18)],
            {"back_rate": "26.0", "create_time": (now - timedelta(minutes=5)).isoformat()},
        ]
        artifact = {
            "schema_version": 1,
            "source": "sberkassa.site",
            "page": "/deals#tab-3",
            "read_only": True,
            "request": {"method": "GET", "path": "/public_deals/fetch", "from": "ERUB", "to": "RUB", "status": 200},
            "collected_at_utc": now.isoformat(),
            "data_fields_used": ["back_rate", "create_time"],
            "data_fields_not_used_or_saved": ["rate"],
            "selected_offer_count": 20,
            "api_offer_count": 20,
            "fresh_create_time_found": True,
            "freshest_create_time_utc": (now - timedelta(minutes=5)).isoformat(),
            "freshness_age_seconds": 300,
            "offers": offers,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sberkassa-current-offers.json"
            path.write_text(json.dumps(artifact), encoding="utf-8")
            quote = SberkassaSnapshotQuoteProvider(str(path)).fetch_quote()
        self.assertEqual(quote.pair, "ERUB/RUB")
        self.assertEqual(quote.rate, Decimal("25.145"))
        self.assertEqual(quote.observed_at, now)

    def test_snapshot_provider_rejects_legacy_snapshot_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            path.write_text(json.dumps({"source": "sberkassa.site", "read_only": True, "captured_at_utc": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "page is invalid"):
                SberkassaSnapshotQuoteProvider(str(path)).fetch_quote()

    def test_snapshot_provider_rejects_rate_field_in_saved_offer_records(self):
        now = datetime.now(timezone.utc)
        artifact = {
            "source": "sberkassa.site", "page": "/deals#tab-3", "read_only": True,
            "request": {"method": "GET", "path": "/public_deals/fetch", "from": "ERUB", "to": "RUB", "status": 200},
            "collected_at_utc": now.isoformat(), "data_fields_used": ["back_rate", "create_time"],
            "data_fields_not_used_or_saved": ["rate"], "selected_offer_count": 20, "api_offer_count": 20,
            "fresh_create_time_found": True, "freshest_create_time_utc": now.isoformat(), "freshness_age_seconds": 0,
            "offers": [{"back_rate": "25", "create_time": now.isoformat(), "rate": "0.04"} for _ in range(20)],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "artifact.json"
            path.write_text(json.dumps(artifact), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "unexpected or missing fields"):
                SberkassaSnapshotQuoteProvider(str(path)).fetch_quote()


if __name__ == "__main__":
    unittest.main()
