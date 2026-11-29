import unittest
from pathlib import Path


class FourStepRunnerSyntaxTests(unittest.TestCase):
    def test_runner_compiles_and_uses_only_four_sources(self):
        root = Path(__file__).resolve().parents[1]
        runner = root / "scripts" / "run_four_step_quote_test.py"
        source = runner.read_text(encoding="utf-8")
        compile(source, str(runner), "exec")
        self.assertIn("FOUR_STEP_PROVIDER_KEYS", source)
        self.assertIn("profit_calculated", source)
        self.assertIn("roi_calculated", source)
        self.assertIn('"fifth_source_requested": False', source)
        self.assertIn("MoneyStorageSnapshotQuoteProvider", source)
        self.assertIn("SberkassaSnapshotQuoteProvider", source)
        self.assertIn("BlackBitQuoteProvider", source)
        self.assertIn("WinanceQuoteProvider", source)

    def test_combined_workflow_keeps_provider_sessions_isolated(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "four-step-quote-test.yml").read_text(encoding="utf-8")
        reusable = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        self.assertIn("target: money_storage", workflow)
        self.assertIn("target: sberkassa", workflow)
        self.assertIn("secrets: inherit", workflow)
        self.assertIn("needs: [money-storage, sberkassa]", workflow)
        self.assertIn("    if: always()", workflow)
        self.assertIn("        continue-on-error: true", workflow)
        self.assertIn("MONEY_STORAGE_SNAPSHOT:", workflow)
        self.assertIn("SBERKASSA_SNAPSHOT:", workflow)
        self.assertIn("workflow_call:", reusable)
        self.assertIn("PROFILE_SCOPE:", reusable)
        self.assertIn("chromium-profile-${{ env.PROFILE_SCOPE }}-${{ github.ref_name }}-", reusable)
        self.assertIn("sberkassa-profile-ready.txt", reusable)
        self.assertIn("CHROMIUM_PROFILE_SAVE_GUARD=SBERKASSA_AUTHENTICATED", reusable)
        self.assertIn("CHROMIUM_PROFILE_SAVE_GUARD=MONEY_STORAGE_AUTHENTICATED", reusable)
        self.assertIn("four-step-quote-test-${{ github.ref }}", workflow)
        self.assertIn("  cancel-in-progress: false", workflow)


    def test_full_collection_uses_one_chromium_process_with_three_tabs(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "full-read-only-collection.yml").read_text(encoding="utf-8")
        reusable = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        browser_script = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        reusable += "\n" + browser_script
        self.assertIn("target: all", workflow)
        self.assertIn("target: auth_only", workflow)
        self.assertIn("needs: [authenticate-and-promote-profile]", workflow)
        self.assertIn("needs: [authenticated-quote-collection]", workflow)
        self.assertIn("one shared Chromium, three tabs", workflow)
        self.assertIn('EXTRA_START_URLS=("https://sberkassa.site/deals#tab-3" "https://storage.money/deals#tab-3")', reusable)
        self.assertIn('CHROMIUM_START_URL="https://sberkassa.site/exchange"', reusable)
        self.assertIn("CHROMIUM_SINGLE_PROCESS=YES", reusable)
        self.assertIn("SHARED_CHROMIUM_THREE_TARGET_TABS=VERIFIED", reusable)
        self.assertIn("MONEY_STORAGE_STATUS_FILE=/tmp/money-storage-status", reusable)
        self.assertIn("SBERKASSA_STATUS_FILE=/tmp/sberkassa-sell-status", reusable)
        self.assertIn("SBERKASSA_EXCHANGE_STATUS_FILE=/tmp/sberkassa-exchange-status", reusable)
        self.assertIn("ALL_THREE_SHARED_BROWSER_TABS_COMPLETE=YES", reusable)
        self.assertIn("SHARED_PROFILE_AUTHENTICATION_MARKERS=ALL_THREE_VERIFIED", reusable)


    def test_sberkassa_combined_target_runs_only_two_collectors_in_one_profile(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        browser = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        self.assertIn("- sberkassa_all", workflow)
        self.assertIn("inputs.target == 'sberkassa_all'", workflow)
        self.assertIn('PROFILE_SCOPE:', workflow)
        self.assertIn('elif [ "$TARGET" = "sberkassa_all" ]; then', browser)
        self.assertIn('CHROMIUM_START_URL="https://sberkassa.site/exchange"', browser)
        self.assertIn('CHROMIUM_SESSION_RESTORE=FIRST_RUN_OPEN_EXCHANGE_ONLY', browser)
        self.assertIn('SBERKASSA_SEQUENCE=EXCHANGE_FIRST_DEALS_AFTER_RATE', browser)
        self.assertIn('SBERKASSA_INITIAL_EXCHANGE_TAB_ONLY=VERIFIED', browser)
        self.assertIn('SBERKASSA_DEALS_TAB_DEFERRED_UNTIL_EXCHANGE_COMPLETE=YES', browser)
        self.assertIn('SBERKASSA_EXCHANGE_STATUS_FILE=/tmp/sberkassa-exchange-status', browser)
        self.assertIn('SBERKASSA_DEALS_TAB_OPENED_AFTER_EXCHANGE=YES', browser)
        self.assertIn('SBERKASSA_DEALS_TAB_URL_VERIFIED=YES', browser)
        self.assertIn('SBERKASSA_DEALS_COLLECTOR_STARTED_AFTER_EXCHANGE=YES', browser)
        self.assertIn('SBERKASSA_PROFILE_SAVE_REQUIRES_BOTH_STAGES=YES', browser)
        self.assertIn('SBERKASSA_BOTH_COLLECTORS_COMPLETE=YES', browser)
        sequential = browser[browser.index('if [ "$TARGET" = "sberkassa_all" ]; then\n    SX_STATUS='):browser.index('elif [ "$TARGET" = "all" ]; then', browser.index('if [ "$TARGET" = "sberkassa_all" ]; then\n    SX_STATUS='))]
        self.assertIn('SBERKASSA_BROWSER_REMAINS_OPEN_FOR_MANUAL_AUTH=YES', sequential)
        self.assertIn('SBERKASSA_EXCHANGE_SESSION_EXPIRED|SBERKASSA_EXCHANGE_WAITING_FOR_AUTH', sequential)
        status_case_start = sequential.index('case "$SX_STATUS" in')
        status_case_end = sequential.index('if [ "$SBERKASSA_DEALS_STARTED" = "1" ]', status_case_start)
        status_case = sequential[status_case_start:status_case_end]
        self.assertIn('SBERKASSA_EXCHANGE_SESSION_EXPIRED|SBERKASSA_EXCHANGE_WAITING_FOR_AUTH', status_case)
        self.assertIn('SBERKASSA_MANUAL_EID_REQUIRED=YES', status_case)
        self.assertIn('SBERKASSA_BROWSER_REMAINS_OPEN_FOR_MANUAL_AUTH=YES', status_case)
        self.assertIn('SBERKASSA_EXCHANGE_AUTH_TIMEOUT|SBERKASSA_EXCHANGE_SELECTION_TIMEOUT', status_case)
        self.assertIn('SBERKASSA_EXCHANGE_STAGE_FAILED=$SX_STATUS', status_case)
        self.assertIn('SBERKASSA_STATUS_FILE=/tmp/sberkassa-sell-status', browser)
        self.assertNotIn('EXTRA_START_URLS=("https://sberkassa.site/deals#tab-3")', browser)
        deals_opened = browser.index('SBERKASSA_DEALS_TAB_OPENED_AFTER_EXCHANGE=YES')
        deals_started = browser.index('python3 scripts/sberkassa_chromium_probe.py', deals_opened)
        exchange_started = browser.index('python3 scripts/sberkassa_exchange_chromium_probe.py')
        self.assertLess(exchange_started, deals_opened)
        self.assertLess(deals_opened, deals_started)
        launch_start = browser.index('# Collectors attach to separate tabs')
        launch_end = browser.index('elif [ "$TARGET" = "all" ]; then', launch_start)
        self.assertNotIn('MONEY_STORAGE_STATUS_FILE=/tmp/money-storage-status', browser[launch_start:launch_end])

    def test_money_storage_auth_requires_initialized_protected_currency_controls(self):
        root = Path(__file__).resolve().parents[1]
        probe = (root / "scripts" / "shared_browser_auth_probe.py").read_text(encoding="utf-8")
        self.assertIn('key == ("storage.money", "/deals")', probe)
        self.assertIn('not state.get("moneyCurrencyFormReady")', probe)
        self.assertIn("moneyRequiredCurrencyOptionsReady", probe)
        self.assertIn("PAIR_SELECTION_IS_A_SEPARATE_COLLECTION_STEP", probe)
        self.assertNotIn("hasOwnProperty.call(fromOptions, 'ECR')", probe)
        self.assertNotIn("hasOwnProperty.call(toOptions, 'USDT')", probe)
        self.assertIn("money_option_counts=", probe)
        self.assertIn('return "AUTHENTICATION_UNCONFIRMED"', probe)
        self.assertIn('if state.get("bodyLength", 0) < 40:', probe)
        self.assertIn('if not state.get("moneyCurrencyFormReady"):', probe)
        bridge = (root / "scripts" / "money_storage_chromium_bridge.py").read_text(encoding="utf-8")
        self.assertIn('resolveKey(from, fromControl, "USDT")', bridge)
        self.assertIn('resolveKey(to, toControl, "ECR")', bridge)
        self.assertIn('display=USDT-ECR', bridge)


    def test_exchange_rate_reader_supports_live_input_value(self):
        root = Path(__file__).resolve().parents[1]
        probe = (root / "scripts" / "sberkassa_exchange_chromium_probe.py").read_text(encoding="utf-8")
        self.assertIn("rateElement.value", probe)
        self.assertIn("rateElement.getAttribute('data-rate')", probe)
        self.assertIn("displayed_rate_source", probe)
        self.assertIn("is_numeric_rate(rate_text)", probe)
        self.assertIn("final_rate_text", probe)
        self.assertIn("rates[to.currency_id][from.currency_id]", probe)
        self.assertIn("rate_numeric_text", probe)


    def test_authenticated_profile_cache_uses_attempt_unique_key_and_auth_marker(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        attempt_key = "${{ github.run_id }}-${{ github.run_attempt }}"
        self.assertEqual(workflow.count(attempt_key), 3)
        self.assertIn("hashFiles('shared-session-authenticated-tabs.txt') != ''", workflow)
        self.assertNotIn("hashFiles('auth-collection-complete.txt') != ''", workflow)
        self.assertIn("ALL_THREE_TABS_AUTHENTICATED", workflow)
        self.assertIn("(inputs.target == 'money_storage' || inputs.target == 'money_storage_auth')", workflow)
        self.assertIn("grep -qx 'money_storage' session-authenticated.txt", workflow)
        verification = workflow.split("verify-restored-money-storage-session:", 1)[1]
        verification = verification.split("      - name: Upload sanitized session-check diagnostics", 1)[0]
        browser = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        helper = (root / "scripts" / "money_storage_session_persistence.py").read_text(encoding="utf-8")
        self.assertIn("CHROMIUM_PROFILE_SAVE_BLOCKED: graceful shutdown and profile flush were not confirmed", workflow)
        self.assertIn("money_storage_session_persistence.py", browser)
        self.assertIn("MONEY_STORAGE_REQUIRED_URL_REACHED=YES", helper)
        self.assertIn("MONEY_STORAGE_PROFILE_SAVE_ELIGIBLE=YES", helper)
        self.assertIn('STATUS" != "AUTHENTICATED"', verification)
        self.assertNotIn("MONEY_STORAGE_OFFERS_JSON", verification)
        self.assertNotIn("MONEY_STORAGE_PAGE_DATA_VISIBLE", verification)

    def test_sberkassa_manual_auth_keeps_browser_open_and_emits_failure_report(self):
        root = Path(__file__).resolve().parents[1]
        probe_path = root / "scripts" / "sberkassa_chromium_probe.py"
        probe = probe_path.read_text(encoding="utf-8")
        compile(probe, str(probe_path), "exec")
        self.assertIn('auth_deadline = time.monotonic() + 120 if noninteractive else None', probe)
        self.assertIn('SBERKASSA_AUTH_MODE=MANUAL_HANDOFF_WAIT', probe)
        self.assertIn('write_diagnostic_report(', probe)
        self.assertIn('no_page_originated_public_deals_request_or_records', probe)
        self.assertIn('unhandled_probe_exception', probe)
        self.assertIn('STATUS_FILE.write_text("SBERKASSA_SESSION_AUTHENTICATED"', probe)
        self.assertIn('SBERKASSA_PROFILE_SAVE_AFTER_CAPTURE=YES', browser)
        self.assertIn('printf \'%s\\\\n\' profile_ready > sberkassa-profile-ready.txt', browser)
        self.assertIn('CHROMIUM_CLOSED_AND_PROFILE_FLUSHED', browser)


        browser = (root / "scripts" / "keep_browser_and_tunnel_alive.sh").read_text(encoding="utf-8")
        self.assertIn('SHARED_BROWSER_ALL_COLLECTORS_TERMINAL=YES', browser)
        self.assertIn('SHARED_BROWSER_FAILURES_RECORDED=YES', browser)
        self.assertIn('Wait for every collector to reach a terminal state', browser)
        self.assertIn('for i in $(seq 1 900); do', browser)
        self.assertIn('manual_login_not_completed_within_30_minute_browser_window', browser)
        self.assertIn('SBERKASSA_DIAGNOSTIC_REPORT_WRITTEN=sberkassa-diagnostic-report.json', browser)
        self.assertIn('authenticated_but_quote_capture_not_completed_within_30_minute_browser_window', browser)

        workflow = (root / ".github" / "workflows" / "browserless-eid-handoff-stable.yml").read_text(encoding="utf-8")
        self.assertIn("name: Publish Sberkassa failure diagnostics", workflow)
        self.assertIn("path: sberkassa-diagnostic-report.json", workflow)



if __name__ == "__main__":
    unittest.main()
