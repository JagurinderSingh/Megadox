"""Database connection helpers for CockroachDB."""

import os
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

DEFAULT_DB_HOST = "megadox-27437.j77.aws-ap-south-1.cockroachlabs.cloud"
DEFAULT_DB_PORT = "26257"
DEFAULT_DB_NAME = "index_value_strategy"
DEFAULT_DB_USER = "postgres"
DEFAULT_SSLMODE = "verify-full"


def _resolve_sslrootcert() -> str:
    """Return an explicit CA bundle path or 'system' for libpq verify-full TLS."""
    override = (os.getenv("DB_SSLROOTCERT") or "").strip()
    if override:
        return override
    try:
        import certifi

        ca_bundle = certifi.where()
        if ca_bundle:
            return ca_bundle
    except Exception:
        pass
    return "system"


def get_database_url() -> str:
    """Build the CockroachDB SQLAlchemy URL from environment variables.

    Checks ``DB_URL`` first, otherwise composes the URL using
    ``database_password_cockroach_db`` and optional host/port/db/user/TLS overrides.
    """
    load_dotenv()
    direct_url = (os.getenv("DB_URL") or "").strip()
    if direct_url:
        return direct_url

    password = (os.getenv("database_password_cockroach_db") or "").strip()
    if not password:
        raise ValueError(
            "Missing database credentials: set DB_URL or database_password_cockroach_db."
        )

    user = (os.getenv("DB_USER") or "").strip() or DEFAULT_DB_USER
    host = (os.getenv("DB_HOST") or "").strip() or DEFAULT_DB_HOST
    port = (os.getenv("DB_PORT") or "").strip() or DEFAULT_DB_PORT
    dbname = (os.getenv("DB_NAME") or "").strip() or DEFAULT_DB_NAME
    sslmode = (os.getenv("DB_SSLMODE") or "").strip() or DEFAULT_SSLMODE

    encoded_user = quote_plus(user)
    encoded_password = quote_plus(password)
    query = f"sslmode={quote_plus(sslmode)}"
    if sslmode in {"verify-full", "verify-ca"}:
        sslrootcert = _resolve_sslrootcert()
        query += f"&sslrootcert={quote_plus(sslrootcert)}"

    return (
        f"cockroachdb://{encoded_user}:{encoded_password}"
        f"@{host}:{port}/{dbname}?{query}"
    )


def get_engine() -> Engine:
    """Create a SQLAlchemy engine connected to CockroachDB."""
    return create_engine(get_database_url())
