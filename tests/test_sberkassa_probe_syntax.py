import ast
import unittest
from pathlib import Path


class SberkassaProbeTests(unittest.TestCase):
    def setUp(self):
        self.project_root = Path(__file__).resolve().parents[1]
        self.script_path = self.project_root / "scripts" / "sberkassa_chromium_probe.py"
        self.source = self.script_path.read_text(encoding="utf-8")

    def test_probe_compiles_and_uses_only_the_required_quote_fields(self):
        compile(self.source, str(self.script_path), "exec")
        self.assertIn('MAX_OFFERS = 20', self.source)
        self.assertIn('"back_rate"', self.source)
        self.assertIn('"create_time"', self.source)
        self.assertIn('"/public_deals/fetch"', self.source)
        self.assertIn('("RUB", "ERUB")', self.source)
        self.assertIn('DEADLINE_SECONDS = 300', self.source)
        self.assertIn('build_page_selected_offer_quote', self.source)
        self.assertIn('SBERKASSA_CAPTURE_COMPLETE', self.source)

    def test_probe_contains_no_page_or_storage_diagnostics(self):
        forbidden = (
            "Runtime.evaluate",
            "document.body",
            "document.querySelector",
            "sourceInventory",
            "quoteLines",
            "quoteDom",
            "timeMetadata",
            "caches.keys()",
            "indexedDB",
            "localStorage",
            "sessionStorage",
            "Network.webSocketFrameReceived",
            "Network.eventSourceMessageReceived",
            "extract_quote_fields",
            "extract_offer_schema_samples",
            "write_diagnostic_report",
            "DIAGNOSTIC_FILE",
            "PAGE_UPDATE_MARKERS",
            "HTTP_DIAG",
            "JSON_SCHEMA",
            "Fetch.enable",
            "Network.setCacheDisabled",
        )
        for marker in forbidden:
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.source)

    def test_extractor_keeps_only_first_twenty_back_rate_and_create_time_pairs(self):
        tree = ast.parse(self.source)
        function = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "extract_first_twenty"
        )
        module = ast.Module(body=[function], type_ignores=[])
        namespace = {"MAX_OFFERS": 20}
        exec(compile(module, str(self.script_path), "exec"), namespace)
        payload = {
            "offers": [
                {"back_rate": str(index + 1), "rate": "ignored", "create_time": f"2026-11-30T10:{index:02d}:00Z",
                 "commission": "ignored"}
                for index in range(25)
            ]
        }
        records = namespace["extract_first_twenty"](payload)
        self.assertEqual(len(records), 20)
        self.assertEqual(records[0]["back_rate"], "1")
        self.assertEqual(records[-1]["back_rate"], "20")
        self.assertEqual(set(records[0]), {"back_rate", "create_time"})

        malformed_first = {"offers": [
            {"back_rate": None, "create_time": None},
            *[
                {"back_rate": str(index), "create_time": f"2026-11-30T10:{index:02d}:00Z"}
                for index in range(1, 25)
            ],
        ]}
        preserved = namespace["extract_first_twenty"](malformed_first)
        self.assertEqual(len(preserved), 20)
        self.assertIsNone(preserved[0]["back_rate"])
        self.assertIsNone(preserved[0]["create_time"])
        self.assertEqual(preserved[-1]["back_rate"], "19")


if __name__ == "__main__":
    unittest.main()
