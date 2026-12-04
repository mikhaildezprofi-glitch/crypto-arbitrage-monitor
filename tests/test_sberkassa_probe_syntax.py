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
        self.assertIn('target_map.get(auth_only.TARGET_URL, "")', wrapper)
        self.assertIn("auth_only.page_targets = page_targets_for_deals_tab", wrapper)
        self.assertIn('TARGET_URL = "https://sberkassa.site/deals#tab-3"', auth)
        self.assertIn("is_sberkassa_protected_route", auth)
        self.assertNotIn("Runtime.evaluate", auth)
        self.assertNotIn("document.", auth)
        self.assertNotIn("localStorage", auth)
        self.assertNotIn("indexedDB", auth)
        self.assertNotIn("caches.open", auth)


    def test_sberkassa_deals_run_opens_deals_directly(self):
        root = Path(__file__).resolve().parents[1]
        shell = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        auth = (root / "scripts" / "sberkassa_auth_only.py").read_text(encoding="utf-8")
        wrapper = (root / "scripts" / "sberkassa_auth_and_collect.py").read_text(encoding="utf-8")
        self.assertIn('CHROMIUM_START_URL="https://sberkassa.site/deals#tab-3"', shell)
        self.assertIn('TARGET_URL = "https://sberkassa.site/deals#tab-3"', auth)
        self.assertIn('parsed.path.rstrip("/") == "/deals"', auth)
        self.assertIn("bind_auth_probe_to_deals_tab()", wrapper)
        self.assertNotIn("sberkassa.site/exchange", auth)
        sberkassa_target = shell.split('elif [ "$TARGET" = "sberkassa" ]; then', 1)[1].split('elif [ "$TARGET" = "sberkassa_exchange" ]; then', 1)[0]
        self.assertIn('CHROMIUM_START_URL="https://sberkassa.site/deals#tab-3"', sberkassa_target)
        self.assertNotIn("sberkassa.site/exchange", sberkassa_target)
        self.assertNotIn("navigate_authenticated_tab_to_deals", wrapper)
        self.assertNotIn("Page.navigate", wrapper)
        self.assertNotIn("Runtime.evaluate", wrapper)
        self.assertNotIn("indexedDB", wrapper)
        self.assertNotIn("caches.open", wrapper)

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

    def test_quick_tunnel_retries_when_public_dns_never_propagates(self):
        root = Path(__file__).resolve().parents[1]
        shell = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        self.assertIn("for tunnel_attempt in 1 2 3 4; do", shell)
        self.assertIn("PUBLIC_TUNNEL_DNS_FAILED tunnel_attempt=", shell)
        self.assertIn("requesting a fresh Quick Tunnel", shell)
        self.assertIn("CLOUDFLARE_QUICK_TUNNEL_DNS_UNAVAILABLE_AFTER_4_ATTEMPTS", shell)
        self.assertIn("seq 1 90", shell)
        self.assertIn("CLOUDFLARE_TUNNEL_TOKEN", shell)

    def test_money_storage_auth_uses_sberkassa_style_url_only_probe(self):
        root = Path(__file__).resolve().parents[1]
        auth = (root / "scripts" / "money_storage_auth_only.py").read_text(encoding="utf-8")
        shell = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        shared = (root / "scripts" / "shared_browser_auth_probe.py").read_text(encoding="utf-8")
        compile(auth, "money_storage_auth_only.py", "exec")
        compile(shared, "shared_browser_auth_probe.py", "exec")
        self.assertIn('TARGET_URL = "https://storage.money/deals"', auth)
        self.assertIn("is_money_storage_protected_route", auth)
        self.assertIn("Page.frameNavigated", auth)
        self.assertIn("expected_id", auth)
        self.assertNotIn("Runtime.evaluate", auth)
        self.assertNotIn("document.", auth)
        self.assertNotIn("localStorage", auth)
        self.assertNotIn("indexedDB", auth)
        self.assertIn("python3 scripts/money_storage_auth_only.py", shell)
        self.assertNotIn("MONEY_STORAGE_AUTH_ONLY=1 MONEY_STORAGE_STATUS_FILE=/tmp/money-storage-auth-status python3 scripts/money_storage_chromium_bridge.py", shell)
        self.assertIn("classify_money_storage_route", shared)
        self.assertIn("MONEY_STORAGE_RESTORED_PROFILE_HTTP_CONFIRMED", shared)
        self.assertIn("Network.responseReceived", auth)
        self.assertIn("Network.enable", auth)
        self.assertIn("MONEY_STORAGE_SESSION_REJECTED_HTTP_", auth)
        self.assertIn("MONEY_STORAGE_REAUTH_REQUIRED=MANUAL_ACTION_IN_BROWSER", auth)
        self.assertIn("MONEY_STORAGE_PROFILE_SAVE_ELIGIBLE=NO_UNTIL_HTTP_2XX", auth)
        self.assertIn("rejected_status_logged != response_status", auth)
        self.assertIn("response_status in (200, 304)", auth)
        self.assertNotIn("MONEY_STORAGE_RESTORED_PROFILE_ROUTE_STABLE", auth)
        self.assertNotIn("MONEY_STORAGE_RESTORED_PROFILE_ROUTE_STABLE", shell)

    def test_money_storage_eid_return_navigation_has_one_owner(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "shared_browser_auth_probe.py").read_text(encoding="utf-8")
        compile(source, "shared_browser_auth_probe.py", "exec")
        self.assertIn('state_class == "POST_AUTH_REDIRECT_HOME" and name == "money_storage"', source)
        self.assertIn("POST_AUTH_REDIRECT_HOME_WAITING_FOR_AUTH_PROBE", source)
        self.assertIn("owner=money_storage_auth_probe", source)

    def test_api_collector_targets_deals_and_only_persists_approved_fields(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "sberkassa_api_collector.py").read_text(encoding="utf-8")
        compile(source, "sberkassa_api_collector.py", "exec")
        self.assertIn("Network.getResponseBody", source)
        self.assertIn("/public_deals/fetch", source)
        self.assertIn('path.rstrip("/") == "/deals"', source)
        self.assertIn('"back_rate"', source)
        self.assertIn('"create_time"', source)
        self.assertNotIn("Fetch.requestPaused", source)
        self.assertNotIn("Fetch.failRequest", source)
        self.assertIn("Network.requestWillBeSent", source)
        self.assertIn("Network.responseReceived", source)
        self.assertIn('source != "ERUB" or target != "RUB"', source)
        self.assertNotIn("Runtime.evaluate", source)
        self.assertNotIn("indexedDB", source)
        self.assertNotIn("caches.open", source)


    def test_sberkassa_profile_is_saved_after_auth_even_if_api_collection_fails(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        collector = (root / "scripts" / "sberkassa_api_collector.py").read_text(encoding="utf-8")
        encryption = workflow.split("      - name: Encrypt Chromium profile for private cache", 1)[1].split("      - name: Save encrypted Chromium profile cache", 1)[0]
        self.assertIn("if: always()", encryption)
        self.assertIn("steps.browser-handoff.outcome != 'skipped'", encryption)
        self.assertIn("SBERKASSA_AUTHENTICATED|SBERKASSA_RESTORED_PROFILE_ROUTE_STABLE", encryption)
        self.assertIn('PROFILE_READY="$(cat sberkassa-profile-ready.txt', encryption)
        self.assertNotIn("SBERKASSA_CAPTURE_COMPLETE", encryption)
        self.assertNotIn("sberkassa-current-offers.json", encryption)
        self.assertIn("Авторизация будет подтверждена только фактическим естественным ответом API", collector)
        self.assertIn('http_status=status', collector)
        self.assertNotIn(', status=status)', collector)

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
