import unittest
from pathlib import Path


class SberkassaProbeSyntaxTests(unittest.TestCase):
    def test_probe_script_compiles_without_importing_browser_dependencies(self):
        project_root = Path(__file__).resolve().parents[1]
        script_path = project_root / "scripts" / "sberkassa_chromium_probe.py"
        source = script_path.read_text(encoding="utf-8")
        compile(source, str(script_path), "exec")
        self.assertIn("SBERKASSA_CALLBACK_CONFIRMED", source)
        self.assertIn('auth_host == "e-id.cards"', source)
        self.assertIn('auth_host == "sberkassa.site"', source)
        self.assertNotIn('auth_url.path.rstrip("/") == "/login"', source)
        self.assertIn("sberkassa-current-inspection.json", source)
        self.assertIn("eid_provider_seen", source)
        # Page changes are deliberately human-operated; the probe only observes.
        self.assertIn('"Runtime.evaluate"', source)
        self.assertNotIn('"Page.navigate"', source)
        self.assertIn('r"(rate|price|updated|timestamp|date|time)"', source)
        self.assertNotIn("volume|reserve|commission", source)

    def test_sberkassa_uses_money_storage_style_first_twenty_average(self):
        project_root = Path(__file__).resolve().parents[1]
        readme = (project_root / "README.md").read_text(encoding="utf-8")
        self.assertIn("arithmetic mean of the first 20 matching offers", readme)
        self.assertIn("Do not use commissions, offer amounts, volumes, reserves", readme)
        self.assertIn("single displayed rate without inventing an average", readme)

    def test_sberkassa_workflow_starts_from_its_own_login_page(self):
        project_root = Path(__file__).resolve().parents[1]
        workflow = (project_root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        self.assertIn('CHROMIUM_START_URL="https://sberkassa.site/login"', workflow)
        self.assertIn('BRIDGE_SCRIPT="scripts/sberkassa_auth_and_collect.py"', workflow)
        self.assertIn('CHROMIUM_START_URL="https://storage.money/account"', workflow)
        self.assertIn('name: sberkassa-current-inspection', workflow)
        self.assertIn('path: sberkassa-current-inspection.json', workflow)

    def test_auth_collect_wrapper_adds_project_root_before_imports(self):
        project_root = Path(__file__).resolve().parents[1]
        script_path = project_root / "scripts" / "sberkassa_auth_and_collect.py"
        source = script_path.read_text(encoding="utf-8")
        compile(source, str(script_path), "exec")
        root_setup = "PROJECT_ROOT = Path(__file__).resolve().parents[1]"
        self.assertIn(root_setup, source)
        self.assertLess(source.index(root_setup), source.index("from scripts.sberkassa_auth_only"))
        self.assertIn("sys.path.insert(0, str(PROJECT_ROOT))", source)

    def test_auth_only_file_matches_the_preserved_git_blob(self):
        import hashlib
        project_root = Path(__file__).resolve().parents[1]
        data = (project_root / "scripts" / "sberkassa_auth_only.py").read_bytes()
        git_blob_sha = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        self.assertEqual(git_blob_sha, "8096c1d4d03079aae2a021dfd59b529166b590a4")

    def test_api_collector_uses_cdp_network_only(self):
        project_root = Path(__file__).resolve().parents[1]
        collector = (project_root / "scripts" / "sberkassa_api_collector.py").read_text(encoding="utf-8")
        self.assertIn("Network.getResponseBody", collector)
        self.assertIn("/public_deals/fetch", collector)
        self.assertIn("back_rate", collector)
        self.assertIn("create_time", collector)
        self.assertNotIn("Runtime.evaluate", collector)
        self.assertNotIn("indexedDB.open", collector)
        self.assertNotIn("caches.open", collector)


if __name__ == "__main__":
    unittest.main()
