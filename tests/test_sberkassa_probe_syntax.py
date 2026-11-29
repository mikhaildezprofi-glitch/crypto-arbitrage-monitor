import unittest
from pathlib import Path


class SberkassaAuthOnlyTests(unittest.TestCase):
    def setUp(self):
        self.project_root = Path(__file__).resolve().parents[1]
        self.script_path = self.project_root / "scripts" / "sberkassa_auth_only.py"
        self.source = self.script_path.read_text(encoding="utf-8")

    def test_auth_probe_compiles_and_has_no_collection_logic(self):
        compile(self.source, str(self.script_path), "exec")
        self.assertIn("SBERKASSA_AUTH_ONLY=YES", self.source)
        self.assertIn("SBERKASSA_PROFILE_SAVE_ELIGIBLE=YES", self.source)
        self.assertIn("Page.navigate", self.source)
        self.assertNotIn("Network.enable", self.source)
        self.assertNotIn("Network.getResponseBody", self.source)
        self.assertNotIn("extract_offer_candidates", self.source)
        self.assertNotIn("back_rate", self.source)
        self.assertNotIn("create_time", self.source)
        self.assertNotIn("build_page_selected_offer_quote", self.source)

    def test_auth_probe_never_reads_page_or_browser_storage(self):
        forbidden = (
            "Runtime.evaluate",
            "document.",
            "DOM.",
            "indexedDB",
            "caches.",
            "Cache Storage",
            "localStorage",
            "sessionStorage",
            "Network.requestWillBeSent",
            "Network.responseReceived",
            "Network.getResponseBody",
            "Storage.getCookies",
            "Storage.getStorageKeyForFrame",
        )
        for marker in forbidden:
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.source)

    def test_workflow_runs_auth_only_and_encrypts_sberkassa_profile(self):
        workflow = (
            self.project_root / ".github" / "workflows"
            / "browserless-eid-handoff-stable.yml"
        ).read_text(encoding="utf-8")
        browser = (
            self.project_root / "scripts" / "keep_browser_and_tunnel_alive.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("sberkassa_auth", workflow)
        self.assertIn("default: sberkassa_auth", workflow)
        self.assertIn("scripts/sberkassa_auth_only.py", browser)
        self.assertIn("CHROMIUM_PROFILE_SAVE_GUARD=SBERKASSA_AUTHENTICATED", workflow)
        self.assertIn("SBERKASSA_LEGACY_COLLECTOR_TARGET_DISABLED", browser)
        self.assertFalse((self.project_root / "scripts" / "sberkassa_chromium_probe.py").exists())
        self.assertNotIn("sberkassa-current-inspection.json", workflow)

    def test_profile_is_promoted_only_after_eid_return_or_restored_route(self):
        self.assertIn('if eid_seen and is_sberkassa_deals(observer.current_url):', self.source)
        self.assertIn('SBERKASSA_RESTORED_PROFILE_ROUTE_STABLE', self.source)
        self.assertIn('Path("sberkassa-profile-ready.txt").write_text(', self.source)
        self.assertIn('Path("session-authenticated.txt").write_text(', self.source)


if __name__ == "__main__":
    unittest.main()
