import hashlib
import unittest
from pathlib import Path


class SberkassaProbeSyntaxTests(unittest.TestCase):
    def test_compatibility_probe_is_api_only(self):
        root = Path(__file__).resolve().parents[1]
        path = root / "scripts" / "sberkassa_chromium_probe.py"
        source = path.read_text(encoding="utf-8")
        compile(source, str(path), "exec")
        self.assertIn("scripts.sberkassa_auth_and_collect", source)
        for forbidden in ("Runtime.evaluate", "document.", "localStorage", "sessionStorage", "indexedDB", "caches.open", "caches.keys"):
            self.assertNotIn(forbidden, source)

    def test_auth_probe_binds_to_the_existing_deals_tab_without_dom(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "sberkassa_auth_only.py").read_text(encoding="utf-8")
        compile(source, "sberkassa_auth_only.py", "exec")
        self.assertIn("/tmp/shared-browser-targets.json", source)
        self.assertIn("expected_id", source)
        self.assertIn("Page.frameNavigated", source)
        self.assertNotIn("Runtime.evaluate", source)
        self.assertNotIn("document.", source)
        self.assertNotIn("localStorage", source)
        self.assertNotIn("indexedDB", source)
        self.assertNotIn("caches.open", source)

    def test_api_collector_targets_only_deals_and_uses_approved_fields(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "sberkassa_api_collector.py").read_text(encoding="utf-8")
        compile(source, "sberkassa_api_collector.py", "exec")
        self.assertIn("Network.getResponseBody", source)
        self.assertIn("/public_deals/fetch", source)
        self.assertIn('path.rstrip("/") == "/deals"', source)
        self.assertIn('["back_rate", "create_time"]', source)
        self.assertIn('["rate"]', source)
        self.assertNotIn("Runtime.evaluate", source)
        self.assertNotIn("indexedDB", source)
        self.assertNotIn("caches.open", source)

    def test_auth_only_probe_blob_is_preserved(self):
        root = Path(__file__).resolve().parents[1]
        data = (root / "scripts" / "sberkassa_auth_only.py").read_bytes()
        blob_sha = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\\0" + data).hexdigest()
        self.assertEqual(blob_sha, "8096c1d4d03079aae2a021dfd59b529166b590a4")


if __name__ == "__main__":
    unittest.main()
