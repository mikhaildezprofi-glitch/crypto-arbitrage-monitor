import unittest
from pathlib import Path


class MoneyStorageSessionVerificationWorkflowTests(unittest.TestCase):
    def test_restored_session_check_verifies_authorization_without_offers_read(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        verification = workflow.split("verify-restored-money-storage-session:", 1)[1]
        verification = verification.split("      - name: Upload sanitized session-check diagnostics", 1)[0]

        self.assertIn("MONEY_STORAGE_SESSION_CHECK=1", verification)
        self.assertIn("MONEY_STORAGE_NONINTERACTIVE=1", verification)
        self.assertIn("CHROMIUM_PROFILE_SHUTDOWN_VERIFIED=YES", workflow)
        bridge = (root / "scripts" / "money_storage_chromium_bridge.py").read_text(encoding="utf-8")
        self.assertIn("MONEY_STORAGE_AUTH_PROBE status={status}", bridge)
        self.assertIn("protected_wallet_probe=200", bridge)
        self.assertIn("Network.setBlockedURLs", bridge)
        self.assertIn('STATUS" != "SESSION_AUTHENTICATED"', verification)
        self.assertIn("SESSION_CHECK_RESULT status=$STATUS exit=$RESULT", verification)
        self.assertIn("SESSION_CHECK_PAGE_RELOAD=TRIGGERED", bridge)
        self.assertIn("MONEY_STORAGE_OFFERS_ENDPOINT=BLOCKED", bridge)
        self.assertNotIn("money-storage-current-offers.json", verification)
        self.assertNotIn("fetch_from_authenticated_page", verification)


if __name__ == "__main__":
    unittest.main()
