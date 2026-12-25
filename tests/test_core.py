"""Unit and edge-case tests for Megadox core, notifications, packaging, and workflows."""

import os
import re
import sys
import tempfile
import tomllib
import unittest
from datetime import date
from email import message_from_string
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
    def test_format_nse_date_edge_cases(self) -> None:
        self.assertEqual(format_nse_date(date(2024, 2, 29)), "29-02-2024")
        self.assertEqual(format_nse_date(date(2026, 12, 31)), "31-12-2026")
        self.assertEqual(format_nse_date(date(2027, 1, 1)), "01-01-2027")

    def test_is_weekend(self) -> None:
        self.assertFalse(is_weekend(date(2026, 12, 25)))  # Friday
        self.assertTrue(is_weekend(date(2026, 12, 26)))   # Saturday
        self.assertTrue(is_weekend(date(2026, 12, 27)))   # Sunday


class TestCoreHttp(unittest.TestCase):
    def test_select_user_agent_and_impersonate_matches_map(self) -> None:
        for _ in range(25):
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
    def _import_db(self):
        try:
            from megadox.core import db
            return db
        except ModuleNotFoundError:
            self.skipTest("sqlalchemy/dotenv not installed in current environment")

    def test_db_url_env_override(self) -> None:
        db = self._import_db()
        with mock.patch.dict(os.environ, {"DB_URL": "sqlite:///:memory:"}, clear=True):
            self.assertEqual(db.get_database_url(), "sqlite:///:memory:")

    def test_missing_password_raises(self) -> None:
        db = self._import_db()
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                db.get_database_url()

    def test_empty_host_falls_back_to_default(self) -> None:
        db = self._import_db()
        with mock.patch.dict(
            os.environ,
            {"database_password_cockroach_db": "s3cr3t", "DB_HOST": "   "},
            clear=True,
        ):
            self.assertIn(f"@{db.DEFAULT_DB_HOST}:", db.get_database_url())

    def test_password_special_chars_are_url_encoded(self) -> None:
        db = self._import_db()
        with mock.patch.dict(
            os.environ,
            {"database_password_cockroach_db": "p@ss/w:rd"},
            clear=True,
        ):
            self.assertIn("p%40ss%2Fw%3Ard", db.get_database_url())

    def test_verify_full_includes_sslrootcert(self) -> None:
        db = self._import_db()
        with mock.patch.dict(
            os.environ,
            {"database_password_cockroach_db": "s3cr3t", "DB_SSLROOTCERT": "system"},
            clear=True,
        ):
            url = db.get_database_url()
            self.assertIn("sslmode=verify-full", url)
            self.assertIn("sslrootcert=system", url)

    def test_sqlite_engine_select_one(self) -> None:
        db = self._import_db()
        from sqlalchemy import text

        with mock.patch.dict(os.environ, {"DB_URL": "sqlite:///:memory:"}, clear=True):
            engine = db.get_engine()
            try:
                with engine.connect() as conn:
                    self.assertEqual(conn.execute(text("SELECT 1")).scalar(), 1)
            finally:
                engine.dispose()


class TestEmailNotifier(unittest.TestCase):
    def _import_email(self):
        try:
            from megadox.notifications import send_log_email as email_mod
            return email_mod
        except ModuleNotFoundError:
            self.skipTest("python-dotenv not installed in current environment")

    def test_empty_log_dir_uses_default_logs_folder(self) -> None:
        email_mod = self._import_email()
        with mock.patch.dict(os.environ, {"LOG_DIR": ""}, clear=True):
            path = email_mod.get_log_file_path("25-12-2026")
            self.assertEqual(path, ROOT / "logs" / "fetch_log_25-12-2026.md")

    def test_missing_or_whitespace_env_vars_exit_one(self) -> None:
        email_mod = self._import_email()
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(email_mod.send_log_email(), 1)
        with mock.patch.dict(
            os.environ,
            {"sender_email": "   ", "receiver_email": "b@c.com", "email_app_password": "pw"},
            clear=True,
        ):
            self.assertEqual(email_mod.send_log_email(), 1)

    def test_attaches_log_and_sends(self) -> None:
        email_mod = self._import_email()
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / f"fetch_log_{format_nse_date()}.md"
            log_path.write_text("# Megadox\nOK\n", encoding="utf-8")
            env = {
                "sender_email": "a@b.com",
                "receiver_email": "c@d.com",
                "email_app_password": "fake",
                "LOG_DIR": td,
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(email_mod.ssl, "create_default_context"),
                mock.patch.object(email_mod.smtplib, "SMTP_SSL") as smtp_cls,
            ):
                rc = email_mod.send_log_email()
                raw_msg = smtp_cls.return_value.__enter__.return_value.sendmail.call_args[0][2]
                parsed = message_from_string(raw_msg)
                attachments = [p.get_filename() for p in parsed.walk() if p.get_filename()]
                self.assertEqual(rc, 0)
                self.assertEqual(attachments, [log_path.name])

    def test_smtp_and_ssl_errors_return_one(self) -> None:
        email_mod = self._import_email()
        with tempfile.TemporaryDirectory() as td:
            env = {
                "sender_email": "a@b.com",
                "receiver_email": "c@d.com",
                "email_app_password": "fake",
                "LOG_DIR": td,
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(
                    email_mod.ssl,
                    "create_default_context",
                    side_effect=email_mod.ssl.SSLError("ssl boom"),
                ),
            ):
                self.assertEqual(email_mod.send_log_email(), 1)
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(email_mod.ssl, "create_default_context"),
                mock.patch.object(email_mod.smtplib, "SMTP_SSL", side_effect=OSError("smtp boom")),
            ):
                self.assertEqual(email_mod.send_log_email(), 1)


class TestRepositoryContracts(unittest.TestCase):
    def test_requirements_is_utf8_no_bom(self) -> None:
        raw = (ROOT / "requirements.txt").read_bytes()
        self.assertFalse(raw.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")))
        raw.decode("utf-8")

    def test_pyproject_matches_requirements(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        proj_deps = sorted(d.strip() for d in pyproject["project"]["dependencies"])
        req_deps = sorted(
            ln.strip()
            for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        )
        self.assertEqual(proj_deps, req_deps)

    def test_env_example_documents_all_getenv_keys(self) -> None:
        env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
        keys = set()
        for pyfile in (ROOT / "src" / "megadox").rglob("*.py"):
            txt = pyfile.read_text(encoding="utf-8")
            for match in re.finditer(r'os\.getenv\(\s*["\']([^"\']+)["\']', txt):
                keys.add(match.group(1))
        missing = sorted(k for k in keys if k not in env_example)
        self.assertEqual(missing, [], f"Missing from .env.example: {missing}")

    def test_fetchers_have_weekend_guard_and_ist_dates(self) -> None:
        for name in ["advance_decline.py", "price.py", "valuation.py", "india_vix.py"]:
            txt = (ROOT / "src" / "megadox" / "fetchers" / name).read_text(encoding="utf-8")
            self.assertIn("is_weekend", txt, f"{name} missing weekend guard")
            self.assertNotIn("date.today()", txt, f"{name} still uses UTC date.today()")

    def test_workflows_reference_existing_modules(self) -> None:
        for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            txt = wf.read_text(encoding="utf-8")
            mods = re.findall(r"-m\s+(megadox\.[a-zA-Z0-9_.]+)", txt)
            for mod in mods:
                mod_path = ROOT / "src" / (mod.replace(".", "/") + ".py")
                self.assertTrue(mod_path.exists(), f"{wf.name} references missing module {mod}")


if __name__ == "__main__":
    unittest.main()
