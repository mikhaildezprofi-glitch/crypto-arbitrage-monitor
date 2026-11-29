import unittest
from pathlib import Path


class MoneyStorageSessionVerificationWorkflowTests(unittest.TestCase):
    def test_session_verification_uses_only_the_exact_requested_url(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        verification = workflow.split("verify-restored-money-storage-session:", 1)[1]
        verification = verification.split("      - name: Upload sanitized session-check diagnostics", 1)[0]
        same_runner = workflow.split("      - name: Same-runner restore check using the encrypted profile", 1)[1]
        same_runner = same_runner.split("      - name: Save encrypted Chromium profile cache", 1)[0]

        helper_path = root / "scripts" / "money_storage_session_persistence.py"
        helper = helper_path.read_text(encoding="utf-8")
        compile(helper, str(helper_path), "exec")

        self.assertIn("scripts/money_storage_session_persistence.py", verification)
        self.assertIn("scripts/money_storage_session_persistence.py", same_runner)
        self.assertIn("https://storage.money/deals#tab-3", verification)
        self.assertIn("https://storage.money/deals#tab-3", same_runner)
        self.assertIn('STATUS" != "AUTHENTICATED"', verification)
        self.assertIn('CHECK_STATUS" != "AUTHENTICATED"', same_runner)
        self.assertIn("SESSION_CHECK_RESULT status=$STATUS exit=$RESULT", verification)
        self.assertIn("MONEY_STORAGE_REQUIRED_URL_REACHED", verification)
        self.assertIn("EXPECTED_HOST = \"storage.money\"", helper)
        self.assertIn("EXPECTED_PATH = \"/deals\"", helper)
        self.assertIn("EXPECTED_FRAGMENT = \"tab-3\"", helper)
        self.assertIn('parsed.query == ""', helper)
        self.assertNotIn("money_storage_chromium_bridge.py", verification)
        self.assertNotIn("money_storage_chromium_bridge.py", same_runner)
        self.assertNotIn("MONEY_STORAGE_OFFERS_JSON", verification)
        self.assertNotIn("MONEY_STORAGE_PAGE_DATA_VISIBLE", verification)
        self.assertNotIn("get_wallets", helper)
        self.assertNotIn("offer_json", helper)
        self.assertIn("CHROMIUM_PROFILE_SHUTDOWN_VERIFIED=YES", workflow)
        self.assertIn("MONEY_STORAGE_PROFILE_SAVE_ELIGIBLE=YES", helper)


if __name__ == "__main__":
    unittest.main()
