"""Unit tests for Megadox dashboard query helpers and on-demand backfill cleaners."""

import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from megadox.dashboard.backfill import (
    clean_nse_price_row,
    clean_nse_valuation_row,
    iter_date_chunks,
)
from megadox.dashboard.queries import find_missing_trading_days


class TestDateChunking(unittest.TestCase):
    def test_iter_date_chunks_splits_into_30_day_windows(self) -> None:
        chunks = iter_date_chunks(date(2026, 1, 1), date(2026, 3, 15), max_days=30)
        self.assertEqual(
            chunks,
            [
                (date(2026, 1, 1), date(2026, 1, 30)),
                (date(2026, 1, 31), date(2026, 3, 1)),
                (date(2026, 3, 2), date(2026, 3, 15)),
            ],
        )

    def test_iter_date_chunks_empty_when_inverted(self) -> None:
        self.assertEqual(iter_date_chunks(date(2026, 5, 10), date(2026, 5, 1)), [])


class TestGapDetection(unittest.TestCase):
    def test_find_missing_trading_days_skips_weekends(self) -> None:
        # 2026-12-26 and 2026-12-27 are Sat/Sun
        existing = [date(2026, 12, 24)]
        missing = find_missing_trading_days(existing, date(2026, 12, 24), date(2026, 12, 28))
        self.assertNotIn(date(2026, 12, 26), missing)
        self.assertNotIn(date(2026, 12, 27), missing)
        self.assertNotIn(date(2026, 12, 24), missing)
        self.assertIn(date(2026, 12, 28), missing)


class TestBackfillCleaners(unittest.TestCase):
    def test_clean_nse_price_row(self) -> None:
        raw = {
            "EOD_TIMESTAMP": "25-Dec-2026",
            "EOD_OPEN_INDEX_VAL": "24,500.50",
            "EOD_HIGH_INDEX_VAL": "24,620.00",
            "EOD_LOW_INDEX_VAL": "-",
            "EOD_CLOSE_INDEX_VAL": "24,580.25",
            "HIT_TRADED_QTY": "123456",
            "HIT_TURN_OVER": "NaN",
        }
        cleaned = clean_nse_price_row(raw, index_id=3)
        self.assertIsNotNone(cleaned)
        assert cleaned is not None
        self.assertEqual(cleaned["index_id"], 3)
        self.assertEqual(cleaned["trade_date"], date(2026, 12, 25))
        self.assertEqual(cleaned["open_price"], Decimal("24500.50"))
        self.assertIsNone(cleaned["low_price"])
        self.assertIsNone(cleaned["turnover_inr_cr"])

    def test_clean_nse_valuation_row(self) -> None:
        raw = {
            "EOD_TIMESTAMP": "25 Dec 2026",
            "EOD_PE_RATIO": "22.45",
            "EOD_PB_RATIO": "3.80",
            "EOD_DIV_YIELD": "1.25",
        }
        cleaned = clean_nse_valuation_row(raw, index_id=3)
        self.assertIsNotNone(cleaned)
        assert cleaned is not None
        self.assertEqual(cleaned["pe_ratio"], Decimal("22.45"))
        self.assertEqual(cleaned["pb_ratio"], Decimal("3.80"))
        self.assertEqual(cleaned["div_yield"], Decimal("1.25"))

    def test_clean_returns_none_for_bad_date(self) -> None:
        self.assertIsNone(clean_nse_price_row({"EOD_TIMESTAMP": "not-a-date"}, index_id=3))
        self.assertIsNone(clean_nse_valuation_row({}, index_id=3))


if __name__ == "__main__":
    unittest.main()
