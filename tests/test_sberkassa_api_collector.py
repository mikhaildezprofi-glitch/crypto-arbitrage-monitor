import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from scripts.sberkassa_api_collector import (
    CollectionError,
    evaluate_payload,
    offer_rows,
    parse_create_time,
)


NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def offer(back_rate, created):
    return {"back_rate": back_rate, "create_time": created}


class SberkassaApiCollectorTests(unittest.TestCase):
    def test_averages_only_first_twenty_back_rates(self):
        rows = [
            offer(str(index + 1), (NOW - timedelta(hours=1)).isoformat())
            for index in range(20)
        ]
        rows.append(offer("9999", (NOW - timedelta(minutes=2)).isoformat()))
        result = evaluate_payload({"result": "ok", "data": rows}, now=NOW)
        self.assertEqual(
            Decimal(result["average_back_rate_first_20"]),
            sum(Decimal(index) for index in range(1, 21)) / Decimal(20),
        )
        self.assertEqual(result["selected_offer_count"], 20)
        self.assertTrue(result["fresh_create_time_found"])
        self.assertEqual(len(result["offers"]), 20)
        self.assertNotIn("rate", result["offers"][0])

    def test_freshness_is_confirmed_by_any_fresh_create_time(self):
        rows = [offer("25", "invalid-time") for _ in range(20)]
        rows[-1]["create_time"] = (NOW - timedelta(minutes=14)).isoformat()
        result = evaluate_payload({"data": rows}, now=NOW)
        self.assertTrue(result["fresh_create_time_found"])

    def test_stale_create_times_fail(self):
        rows = [
            offer("25", (NOW - timedelta(minutes=16)).isoformat())
            for _ in range(20)
        ]
        with self.assertRaisesRegex(CollectionError, "не старше 15 минут"):
            evaluate_payload({"data": rows}, now=NOW)

    def test_less_than_twenty_offers_fail(self):
        rows = [offer("25", NOW.isoformat()) for _ in range(19)]
        with self.assertRaisesRegex(CollectionError, "меньше 20"):
            evaluate_payload({"data": rows}, now=NOW)

    def test_invalid_back_rate_fails_closed(self):
        rows = [offer("25", NOW.isoformat()) for _ in range(20)]
        rows[7]["back_rate"] = "not-a-number"
        with self.assertRaisesRegex(CollectionError, "Предложение 8"):
            evaluate_payload({"data": rows}, now=NOW)

    def test_back_rate_must_be_positive_and_finite(self):
        for invalid in ("0", "-1", "NaN", "Infinity"):
            rows = [offer("25", NOW.isoformat()) for _ in range(20)]
            rows[0]["back_rate"] = invalid
            with self.subTest(invalid=invalid):
                with self.assertRaises(CollectionError):
                    evaluate_payload({"data": rows}, now=NOW)

    def test_nested_wrapper_is_not_mistaken_for_offer(self):
        rows = [offer("25", NOW.isoformat()) for _ in range(20)]
        payload = {"result": "ok", "data": {"wrapper": {"count": 20, "items": rows}}}
        self.assertEqual(len(offer_rows(payload)), 20)
        self.assertEqual(evaluate_payload(payload, now=NOW)["api_offer_count"], 20)

    def test_unix_milliseconds_are_parsed(self):
        stamp = int(NOW.timestamp() * 1000)
        self.assertEqual(parse_create_time(stamp), NOW)

class SberkassaApiCollectorSafetyTests(unittest.TestCase):
    def test_runtime_is_get_only_and_checks_exact_offer_direction(self):
        source = (
            __import__('pathlib').Path(__file__).resolve().parents[1]
            / 'scripts' / 'sberkassa_api_collector.py'
        ).read_text(encoding='utf-8')
        self.assertNotIn('Fetch.enable', source)
        self.assertNotIn('Fetch.requestPaused', source)
        self.assertNotIn('Fetch.failRequest', source)
        self.assertIn('request_method != "GET"', source)
        self.assertIn('source != "ERUB" or target != "RUB"', source)
        self.assertIn('Network.requestWillBeSent', source)
        self.assertIn('Network.responseReceived', source)
        self.assertIn('Network.getResponseBody', source)
        self.assertNotIn('Runtime.evaluate', source)
        self.assertNotIn('indexedDB', source)
        self.assertNotIn('caches.open', source)


if __name__ == "__main__":
    unittest.main()
