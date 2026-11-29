import ast
import unittest
from pathlib import Path


class SberkassaProbeTests(unittest.TestCase):
    def setUp(self):
        self.project_root = Path(__file__).resolve().parents[1]
        self.script_path = self.project_root / "scripts" / "sberkassa_chromium_probe.py"
        self.source = self.script_path.read_text(encoding="utf-8")

    def test_probe_compiles_and_scans_beyond_twenty_candidates(self):
        compile(self.source, str(self.script_path), "exec")
        self.assertIn("MAX_OFFERS = 20", self.source)
        self.assertIn("MAX_SCAN_RECORDS = 500", self.source)
        self.assertIn("def extract_offer_candidates", self.source)
        self.assertIn('"rate"', self.source)
        self.assertIn('"back_rate"', self.source)
        self.assertIn('"create_time"', self.source)
        self.assertIn("SBERKASSA_REQUIRED_FIELDS=rate,back_rate,create_time", self.source)
        self.assertIn("DEADLINE_SECONDS = 300", self.source)
        self.assertIn("build_page_selected_offer_quote", self.source)
        self.assertIn("SBERKASSA_CAPTURE_COMPLETE", self.source)

    def test_authentication_status_is_written_on_eid_callback_before_offer_capture(self):
        self.assertIn('if eid_provider_seen and host == "sberkassa.site" and not session_authenticated:', self.source)
        self.assertIn('STATUS_FILE.write_text("SBERKASSA_SESSION_AUTHENTICATED", encoding="utf-8")', self.source)
        self.assertIn('print("SBERKASSA_SESSION_AUTHENTICATED=YES", flush=True)', self.source)

    def test_probe_contains_no_page_or_storage_diagnostics(self):
        forbidden = (
            "document.body",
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

    def test_extractor_keeps_candidates_after_invalid_values(self):
        tree = ast.parse(self.source)
        function = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "extract_offer_candidates"
        )
        module = ast.Module(body=[function], type_ignores=[])
        namespace = {"MAX_SCAN_RECORDS": 500}
        exec(compile(module, str(self.script_path), "exec"), namespace)
        payload = {
            "offers": [
                {"back_rate": None, "create_time": None},
                *[
                    {"back_rate": str(index), "create_time": f"2026-11-30T10:{index:02d}:00Z"}
                    for index in range(1, 25)
                ],
            ]
        }
        records = namespace["extract_offer_candidates"](payload)
        self.assertEqual(len(records), 25)
        self.assertIsNone(records[0]["back_rate"])
        self.assertEqual(records[1]["back_rate"], "1")
        self.assertEqual(records[-1]["back_rate"], "24")
        self.assertEqual(set(records[0]), {"rate", "back_rate", "create_time"})
        self.assertIsNone(records[0]["rate"])


if __name__ == "__main__":
    unittest.main()
