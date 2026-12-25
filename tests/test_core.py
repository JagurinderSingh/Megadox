"""Unit tests for shared Megadox core utilities."""

import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

# Ensure src/ is importable even without editable install
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from megadox.core.dates import format_nse_date, is_weekend
from megadox.core.http import (
    USER_AGENT_IMPERSONATES,
    is_empty_value,
    select_user_agent_and_impersonate,
)
from megadox.core.logging import configure_logging


class TestCoreDates(unittest.TestCase):
    def test_format_nse_date(self) -> None:
        self.assertEqual(format_nse_date(date(2026, 12, 25)), "25-12-2026")

    def test_is_weekend(self) -> None:
        self.assertFalse(is_weekend(date(2026, 12, 25)))  # Friday
        self.assertTrue(is_weekend(date(2026, 12, 26)))   # Saturday
        self.assertTrue(is_weekend(date(2026, 12, 27)))   # Sunday


class TestCoreHttp(unittest.TestCase):
    def test_select_user_agent_and_impersonate_matches_map(self) -> None:
        ua, imp = select_user_agent_and_impersonate()
        self.assertIn(ua, USER_AGENT_IMPERSONATES)
        self.assertEqual(imp, USER_AGENT_IMPERSONATES[ua])

    def test_is_empty_value(self) -> None:
        for empty in [None, "", " ", "-", "NaN", "NULL", "null", "0", 0]:
            self.assertTrue(is_empty_value(empty), f"Expected empty: {empty!r}")
        for non_empty in ["123.45", 42, "NIFTY 50"]:
            self.assertFalse(is_empty_value(non_empty), f"Expected non-empty: {non_empty!r}")


class TestCoreLogging(unittest.TestCase):
    def test_configure_logging_returns_named_logger(self) -> None:
        logger = configure_logging("megadox.test")
        self.assertEqual(logger.name, "megadox.test")


class TestCoreDbUrl(unittest.TestCase):
    def test_db_url_env_override(self) -> None:
        # Import lazily so missing optional deps don't break pure tests
        try:
            from megadox.core.db import get_database_url
        except ModuleNotFoundError:
            self.skipTest("sqlalchemy/dotenv not installed in current environment")

        with mock.patch.dict(os.environ, {"DB_URL": "sqlite:///:memory:"}, clear=False):
            self.assertEqual(get_database_url(), "sqlite:///:memory:")


if __name__ == "__main__":
    unittest.main()
