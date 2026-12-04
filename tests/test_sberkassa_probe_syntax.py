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

    def test_wrapper_binds_auth_probe_to_the_existing_exchange_tab(self):
        root = Path(__file__).resolve().parents[1]
        auth = (root / "scripts" / "sberkassa_auth_only.py").read_text(encoding="utf-8")
        wrapper = (root / "scripts" / "sberkassa_auth_and_collect.py").read_text(encoding="utf-8")
        compile(auth, "sberkassa_auth_only.py", "exec")
        compile(wrapper, "sberkassa_auth_and_collect.py", "exec")
        self.assertIn("/tmp/shared-browser-targets.json", wrapper)
        self.assertIn("expected_id", wrapper)
        self.assertIn('target_map.get(auth_only.TARGET_URL, "")', wrapper)
        self.assertIn("auth_only.page_targets = page_targets_for_exchange_tab", wrapper)
        self.assertIn('TARGET_URL = "https://sberkassa.site/exchange"', auth)
        self.assertIn("is_sberkassa_protected_route", auth)
        self.assertNotIn("Runtime.evaluate", auth)
        self.assertNotIn("document.", auth)
        self.assertNotIn("localStorage", auth)
        self.assertNotIn("indexedDB", auth)
        self.assertNotIn("caches.open", auth)


    def test_manual_auth_timeout_starts_after_tunnel_and_is_ten_minutes(self):
        root = Path(__file__).resolve().parents[1]
        shell = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        shared = (root / "scripts" / "shared_browser_auth_probe.py").read_text(encoding="utf-8")
        auth = (root / "scripts" / "sberkassa_auth_only.py").read_text(encoding="utf-8")
        websocket_ready = shell.index('echo "PUBLIC_WEBSOCKET_HEALTHCHECK=HTTP_101"')
        auth_start = shell.index('echo "AUTH_PROBES_STARTED_AFTER_TUNNEL_READY=YES"')
        remote_url = shell.index('echo "REMOTE_BROWSER_URL=$TUNNEL_URL')
        self.assertLess(websocket_ready, auth_start)
        self.assertLess(auth_start, remote_url)
        self.assertIn("SBERKASSA_AUTH_TIMEOUT_SECONDS=600", shell)
        self.assertIn("SHARED_AUTH_TIMEOUT_SECONDS=600", shell)
        self.assertIn('os.environ.get("SHARED_AUTH_TIMEOUT_SECONDS", "600")', shared)
        self.assertIn('os.environ.get("SBERKASSA_AUTH_TIMEOUT_SECONDS", "600")', auth)
        self.assertNotIn("SBERKASSA_AUTH_TIMEOUT_SECONDS=120", shell)
        self.assertNotIn("SHARED_AUTH_TIMEOUT_SECONDS=120", shell)

    def test_missing_shared_tab_logs_sanitized_live_page_inventory(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "shared_browser_auth_probe.py").read_text(encoding="utf-8")
        compile(source, "shared_browser_auth_probe.py", "exec")
        self.assertIn('states[name] = "TAB_TARGET_MISSING"', source)
        self.assertIn("expected_target_missing live_page_count=%s live_pages=%s", source)
        self.assertIn('parsed_live.netloc + parsed_live.path', source)
        self.assertNotIn("webSocketDebuggerUrl", source[source.index("if not item:"):source.index("continue", source.index("if not item:")) + len("continue")])

    def test_restored_session_verification_runs_after_auth_only_profile_save(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        job = workflow.split("  verify-restored-money-storage-session:", 1)[1]
        self.assertIn("if: inputs.target == 'auth_only'", job)
        self.assertIn("needs: cloud-browser", job)
        self.assertIn("-auth_only-${{ github.run_id }}-${{ github.run_attempt }}", job)
        self.assertNotIn("if: inputs.target == 'money_storage'", job)

    def test_money_storage_session_cookies_are_restored_across_chromium_restart(self):
        root = Path(__file__).resolve().parents[1]
        shell = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        self.assertIn('RESTORING_PREVIOUS_BROWSER_SESSION=YES', shell)
        self.assertIn('${CHROMIUM_PROFILE_RESTORED:+--restore-last-session}', shell)
        verification = workflow.split("  verify-restored-money-storage-session:", 1)[1]
        self.assertIn("--restore-last-session", verification)
        self.assertNotIn('"https://storage.money/deals#tab-3"', verification)
        self.assertIn("CHROMIUM_PROFILE_RESTORED", shell)

    def test_profile_save_requires_dedicated_money_storage_auth_probe(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        shared_gate = source.index('if [ "$AUTH_STATUS" = "ALL_THREE_TABS_AUTHENTICATED" ]')
        dedicated_gate = source.index('MONEY_STORAGE_AUTH_STATUS="$(cat /tmp/money-storage-auth-status', shared_gate)
        marker_gate = source.index('cp session-authenticated.txt shared-session-authenticated-tabs.txt', shared_gate)
        self.assertLess(dedicated_gate, marker_gate)
        self.assertIn('MONEY_STORAGE_AUTH_STATUS" != "MONEY_STORAGE_AUTHENTICATED"', source[shared_gate:marker_gate])
        self.assertIn("MONEY_STORAGE_AUTH_CONFIRMATION_MISSING; profile save blocked", source[shared_gate:marker_gate])
        self.assertIn("cat /tmp/money-storage-auth-only.log", source[shared_gate:marker_gate])

    def test_money_storage_eid_return_navigation_has_one_owner(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "shared_browser_auth_probe.py").read_text(encoding="utf-8")
        compile(source, "shared_browser_auth_probe.py", "exec")
        self.assertIn('state_class == "POST_AUTH_REDIRECT_HOME" and name == "money_storage"', source)
        self.assertIn("POST_AUTH_REDIRECT_HOME_WAITING_FOR_BRIDGE", source)
        self.assertIn("owner=money_storage_bridge", source)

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


if __name__ == "__main__":
    unittest.main()
