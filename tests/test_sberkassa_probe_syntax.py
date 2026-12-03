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

    def test_wrapper_binds_auth_probe_to_the_existing_deals_tab(self):
        root = Path(__file__).resolve().parents[1]
        auth = (root / "scripts" / "sberkassa_auth_only.py").read_text(encoding="utf-8")
        wrapper = (root / "scripts" / "sberkassa_auth_and_collect.py").read_text(encoding="utf-8")
        compile(auth, "sberkassa_auth_only.py", "exec")
        compile(wrapper, "sberkassa_auth_and_collect.py", "exec")
        self.assertIn("/tmp/shared-browser-targets.json", wrapper)
        self.assertIn("expected_id", wrapper)
        self.assertIn("auth_only.page_targets = page_targets_for_deals_tab", wrapper)
        self.assertNotIn("Runtime.evaluate", auth)
        self.assertNotIn("document.", auth)
        self.assertNotIn("localStorage", auth)
        self.assertNotIn("indexedDB", auth)
        self.assertNotIn("caches.open", auth)

    def test_api_collector_targets_deals_and_only_persists_approved_fields(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "sberkassa_api_collector.py").read_text(encoding="utf-8")
        compile(source, "sberkassa_api_collector.py", "exec")
        self.assertIn("Network.getResponseBody", source)
        self.assertIn("/public_deals/fetch", source)
        self.assertIn('path.rstrip("/") == "/deals"', source)
        self.assertIn('"back_rate"', source)
        self.assertIn('"create_time"', source)
        self.assertIn("Fetch.requestPaused", source)
        self.assertIn("Fetch.failRequest", source)
        self.assertIn('source != "ERUB" or target != "RUB"', source)
        self.assertNotIn("Runtime.evaluate", source)
        self.assertNotIn("indexedDB", source)
        self.assertNotIn("caches.open", source)

    def test_api_artifacts_are_published_by_the_browser_job_only(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        boundary = workflow.index("  # After the owner completes the one-time interactive E-ID handoff")
        offers_step = workflow.index("name: Publish Sberkassa current API offers")
        report_step = workflow.index("name: Publish Sberkassa API collection report")
        self.assertLess(offers_step, boundary)
        self.assertLess(report_step, boundary)
        self.assertIn("sberkassa-current-api-offers", workflow)
        self.assertIn("sberkassa-api-collection-report", workflow)
        self.assertNotIn("sberkassa-exchange-dom-diagnostic", workflow)

    def test_auth_only_probe_blob_is_preserved(self):
        root = Path(__file__).resolve().parents[1]
        data = (root / "scripts" / "sberkassa_auth_only.py").read_bytes()
        blob_sha = hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()
        self.assertEqual(blob_sha, "8096c1d4d03079aae2a021dfd59b529166b590a4")


if __name__ == "__main__":
    unittest.main()
