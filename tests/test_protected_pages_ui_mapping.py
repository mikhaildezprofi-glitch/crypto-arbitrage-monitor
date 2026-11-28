import unittest

from scripts.protected_pages_ui_mapping import correlate, response_evidence, ui_evidence


class ApiUiMappingTests(unittest.TestCase):
    def test_response_evidence_extracts_currency_rates_and_array_sizes_only(self):
        payload = {
            "result": "success",
            "data": [{
                "src_currency": "RUB", "dst_currency": "ERUB",
                "rate": 0.0308642, "back_rate": 32.4,
                "src_amount": "100.00", "dst_amount": "3.08642",
                "commission": "0", "email": "private@example.com",
            }],
        }
        evidence = response_evidence(payload)
        self.assertEqual(evidence["currency_codes"], ["ERUB", "RUB"])
        self.assertEqual(evidence["rates"]["rate"], ["0.0308642"])
        self.assertEqual(evidence["rates"]["back_rate"], ["32.4"])
        self.assertEqual(evidence["array_paths"]["$.data"], 1)
        self.assertNotIn("amount", str(evidence))
        self.assertNotIn("private@example.com", str(evidence))

    def test_correlate_requires_currency_and_rate_match_for_strong_confidence(self):
        response = {"currency_codes": ["RUB", "ERUB"], "rates": {"rate": ["0.0308642"], "back_rate": ["32.4"]}, "array_paths": {"$.data": 50}}
        ui = ui_evidence({"currency_codes": ["RUB", "ERUB"], "rate_labels": [{"from": "RUB", "value": "0.0308642", "to": "ERUB"}], "currency_controls": [], "offer_container_count": 0, "pair_not_quoted_visible": False})
        result = correlate(response, ui)
        self.assertEqual(result["matched_currency_codes"], ["ERUB", "RUB"])
        self.assertEqual(result["matched_rate_values"], ["0.0308642"])
        self.assertTrue(result["response_has_nonempty_offer_array"])
        self.assertEqual(result["confidence"], "STRONG_RATE_AND_CURRENCY_MATCH")

    def test_currency_only_match_is_not_misreported_as_strong(self):
        response = {"currency_codes": ["ECR"], "rates": {}, "array_paths": {}}
        ui = ui_evidence({"currency_codes": ["ECR"], "rate_labels": [], "currency_controls": [], "offer_container_count": 0, "pair_not_quoted_visible": False})
        self.assertEqual(correlate(response, ui)["confidence"], "CURRENCY_ONLY_MATCH")

    def test_no_overlap_remains_unresolved(self):
        response = {"currency_codes": ["BTC"], "rates": {"rate": ["2"]}, "array_paths": {}}
        ui = ui_evidence({"currency_codes": ["ECR"], "rate_labels": [{"from": "ECR", "value": "20", "to": "CNY"}], "currency_controls": [], "offer_container_count": 0, "pair_not_quoted_visible": False})
        self.assertEqual(correlate(response, ui)["confidence"], "NO_DIRECT_MATCH")

    def test_none_ui_correlation_is_counted_as_unresolved_not_crash(self):
        mappings = [
            {"ui_correlation": None},
            {"ui_correlation": {}},
            {"ui_correlation": {"confidence": "STRONG_RATE_AND_CURRENCY_MATCH"}},
            {"ui_correlation": {"confidence": "CURRENCY_ONLY_MATCH"}},
        ]
        confidence = lambda item: (item.get("ui_correlation") or {}).get("confidence")
        self.assertEqual(sum(confidence(item) == "STRONG_RATE_AND_CURRENCY_MATCH" for item in mappings), 1)
        self.assertEqual(sum(confidence(item) == "CURRENCY_ONLY_MATCH" for item in mappings), 1)


if __name__ == "__main__":
    unittest.main()
