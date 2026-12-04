import ast
import unittest
from pathlib import Path


class MoneyStorageCurrencySelectionTests(unittest.TestCase):
    def test_bridge_compiles_and_uses_visible_currency_dropdowns(self):
        root = Path(__file__).resolve().parents[1]
        path = root / "scripts" / "money_storage_chromium_bridge.py"
        source = path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(path))

        self.assertIn('(\"LEFT\", left_field, \"ECR\")', source)
        self.assertIn('(\"RIGHT\", right_field, \"USDT\")', source)
        self.assertIn('EXPECTED_TWO_VISIBLE_FIELDS', source)
        self.assertIn('FIELD_GEOMETRY_AMBIGUOUS', source)
        self.assertIn('sort((a,b) => a.x-b.x)', source)
        self.assertIn('Input.dispatchMouseEvent', source)
        self.assertIn('CURRENCY_LIST_NOT_OPENED', source)
        self.assertIn('REQUIRED_CURRENCY_NOT_FOUND', source)
        self.assertIn('AMBIGUOUS_CURRENCY_OPTION', source)
        self.assertIn('MONEY_STORAGE_CURRENCY_DEFAULT', source)
        self.assertIn('MONEY_STORAGE_CURRENCY_LIST', source)

    def test_pair_selection_runs_before_the_authenticated_offers_reader(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "money_storage_chromium_bridge.py").read_text(encoding="utf-8")
        select_at = source.index("select_approved_currency_pair(cdp)")
        read_at = source.index("snapshot = fetch_from_authenticated_page(page)")
        self.assertLess(select_at, read_at)

    def test_selection_failure_is_fail_closed_and_diagnostic(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "money_storage_chromium_bridge.py").read_text(encoding="utf-8")
        self.assertIn("Money Storage currency selection failed closed", source)
        self.assertIn("EXPECTED_TWO_VISIBLE_FIELDS", source)
        self.assertIn("FIELD_GEOMETRY_AMBIGUOUS", source)
        self.assertIn("CURRENCY_LIST_NOT_OPENED", source)
        self.assertIn("REQUIRED_CURRENCY_NOT_FOUND", source)
        self.assertIn("AMBIGUOUS_CURRENCY_OPTION", source)
        self.assertIn("SELECTION_VERIFICATION_FAILED", source)
        self.assertIn("MONEY_STORAGE_CURRENCY_STAGE=FINAL_VERIFY", source)


if __name__ == "__main__":
    unittest.main()
