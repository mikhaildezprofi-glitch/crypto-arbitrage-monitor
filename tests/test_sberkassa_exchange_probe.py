import unittest
from pathlib import Path


class SberkassaExchangeProbeTests(unittest.TestCase):
    def test_legacy_exchange_probe_is_disabled_and_contains_no_dom_or_storage_reads(self):
        root = Path(__file__).resolve().parents[1]
        path = root / "scripts" / "sberkassa_exchange_chromium_probe.py"
        source = path.read_text(encoding="utf-8")
        compile(source, str(path), "exec")
        self.assertIn("BLOCKED_API_SCHEMA_NOT_VALIDATED", source)
        for forbidden in ("Runtime.evaluate", "document.", "localStorage", "sessionStorage", "indexedDB", "caches.open", "Input.dispatchMouseEvent", "Network.getResponseBody"):
            self.assertNotIn(forbidden, source)

    def test_workflow_blocks_legacy_exchange_probe_and_keeps_leg_pending(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        shared = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        self.assertIn("- sberkassa_exchange", workflow)
        self.assertIn("SBERKASSA_EXCHANGE_COLLECTION_BLOCKED=LEGACY_DOM_STORAGE_DIAGNOSTICS_RETIRED", shared)
        self.assertIn("SBERKASSA_EXCHANGE_LEG=PENDING_API_SCHEMA", shared)
        self.assertNotIn("sberkassa-exchange-dom-diagnostic", workflow)

    def test_three_tab_auth_only_probe_is_read_only_and_checks_exact_tabs(self):
        root = Path(__file__).resolve().parents[1]
        path = root / "scripts" / "shared_browser_auth_probe.py"
        source = path.read_text(encoding="utf-8")
        compile(source, str(path), "exec")
        self.assertIn('("storage.money", "/deals")', source)
        self.assertIn('("sberkassa.site", "/deals")', source)
        self.assertIn('("sberkassa.site", "/exchange")', source)
        self.assertIn("ALL_THREE_TABS_AUTHENTICATED", source)
        self.assertIn("sberkassa_route_state(item)", source)
        self.assertIn("classify_sberkassa_route(key, state)", source)
        self.assertIn("SBERKASSA_AUTH_STATUS_FILE", source)
        self.assertNotIn("Runtime.evaluate", source[source.index("def sberkassa_route_state"):source.index("def classify(")])
        self.assertIn("TARGETS_FILE", source)

    def test_shared_browser_uses_three_distinct_tabs_and_two_supported_collectors(self):
        root = Path(__file__).resolve().parents[1]
        shared = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        deals = (root / "scripts" / "sberkassa_chromium_probe.py").read_text(encoding="utf-8")
        api_collector = (root / "scripts" / "sberkassa_api_collector.py").read_text(encoding="utf-8")
        self.assertIn("SHARED_CHROMIUM_THREE_TARGET_TABS=VERIFIED", shared)
        self.assertIn("CHROMIUM_SINGLE_PROCESS=YES PID=$BROWSER_PID", shared)
        self.assertIn("SUPPORTED_COLLECTORS_COMPLETE=YES", shared)
        self.assertIn("SBERKASSA_EXCHANGE_LEG=PENDING_API_SCHEMA", shared)
        self.assertIn("SBERKASSA_AUTH_ONLY=1", shared)
        self.assertIn("scripts.sberkassa_auth_and_collect", deals)
        self.assertIn('path.rstrip("/") == "/deals"', api_collector)


if __name__ == "__main__":
    unittest.main()
