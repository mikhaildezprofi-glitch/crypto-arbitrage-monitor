import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from arbitrage_monitor.providers.sberkassa import (
    build_erub_rub_offer_quote,
    build_page_selected_offer_quote,
    extract_erub_rub_offer_records,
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

    def test_fewer_than_twenty_valid_rates_fails(self):
        rows = [offer("25", NOW.isoformat()) for _ in range(19)]
        quote = build_erub_rub_offer_quote({"offers": rows}, now=NOW)
        self.assertFalse(quote.available)
        self.assertIsNone(quote.rate)
        self.assertEqual(quote.selected_offer_count, 19)
        self.assertEqual(quote.reason, "fewer_than_20_valid_back_rates")

    def test_invalid_rates_are_skipped_until_twenty_valid_values_are_found(self):
        rows = [
            offer("NaN", "not-a-date"),
            offer(None, None),
            *[offer(str(index + 1), "not-a-date") for index in range(20)],
        ]
        rows[-1]["create_time"] = (NOW - timedelta(minutes=14)).isoformat()
        quote = build_erub_rub_offer_quote({"offers": rows}, now=NOW)
        self.assertTrue(quote.available)
        self.assertEqual(quote.selected_offer_count, 20)
        self.assertEqual(quote.rate, sum(Decimal(index) for index in range(1, 21)) / Decimal(20))
        self.assertTrue(quote.fresh)

    def test_malformed_and_stale_create_times_do_not_block_one_fresh_time(self):
        rows = [offer("25", "not-a-date") for _ in range(20)]
        rows[5]["create_time"] = (NOW - timedelta(minutes=16)).isoformat()
        rows[19]["create_time"] = (NOW - timedelta(minutes=15)).isoformat()
        quote = build_erub_rub_offer_quote({"offers": rows}, now=NOW)
        self.assertTrue(quote.available)
        self.assertEqual(quote.rate, Decimal("25"))

    def test_page_freshness_uses_time_only_row_independently_of_rates(self):
        rows = [{
            "from_currency": "RUB",
            "to_currency": "ERUB",
            "back_rate": str(20 + index),
            "create_time": (NOW - timedelta(hours=1)).isoformat(),
        } for index in range(20)]
        rows.append({"create_time": (NOW - timedelta(minutes=14)).isoformat()})
        quote, field = build_page_selected_offer_quote(
            {"offers": rows}, from_currency="RUB", to_currency="ERUB", now=NOW
        )
        self.assertEqual(field, "back_rate")
        self.assertTrue(quote.available)
        self.assertEqual(quote.rate, sum(Decimal(20 + i) for i in range(20)) / Decimal(20))

    def test_page_direction_rub_to_erub_uses_back_rate(self):
        rows = [{
            "from_currency": "RUB",
            "to_currency": "ERUB",
            "back_rate": "28.8",
            "rate": "0.03472222",
            "create_time": NOW.isoformat(),
        } for _ in range(20)]
        quote, field = build_page_selected_offer_quote(
            {"offers": rows}, from_currency="RUB", to_currency="ERUB", now=NOW
        )
        self.assertEqual(field, "back_rate")
        self.assertTrue(quote.available)
        self.assertEqual(quote.rate, Decimal("28.8"))

    def test_page_direction_erub_to_rub_uses_rate(self):
        rows = [{
            "from_currency": "ERUB",
            "to_currency": "RUB",
            "back_rate": "28.8",
            "rate": "0.03472222",
            "create_time": NOW.isoformat(),
        } for _ in range(20)]
        quote, field = build_page_selected_offer_quote(
            {"offers": rows}, from_currency="ERUB", to_currency="RUB", now=NOW
        )
        self.assertEqual(field, "rate")
        self.assertTrue(quote.available)
        self.assertEqual(quote.rate, Decimal("0.03472222"))

    def test_page_selected_quote_rejects_unsupported_direction(self):
        quote, field = build_page_selected_offer_quote(
            {"offers": []}, from_currency="RUB", to_currency="USDT", now=NOW
        )
        self.assertFalse(quote.available)
        self.assertEqual(field, "")

    def test_extracts_original_rate_fields_and_creation_time_from_api_offer_rows(self):
        payload = {
            "result": "ok",
            "data": [
                {"back_rate": "25.1", "rate": "0.0398", "create_time": 1795210000, "amount": "secret-not-retained"},
                {"nested": [{"back_rate": "25.2", "rate": "0.0396", "create_time": 1795210010}]},
            ],
        }
        records = extract_erub_rub_offer_records(payload)
        self.assertEqual(records, [
            {"back_rate": "25.1", "create_time": "1795210000", "rate": "0.0398"},
            {"back_rate": "25.2", "create_time": "1795210010", "rate": "0.0396"},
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


if __name__ == "__main__":
    unittest.main()
