"""Database connection helpers for CockroachDB."""

import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

DEFAULT_DB_HOST = "megadox-27437.j77.aws-ap-south-1.cockroachlabs.cloud"
DEFAULT_DB_PORT = "26257"
DEFAULT_DB_NAME = "index_value_strategy"
DEFAULT_DB_USER = "postgres"


def get_database_url() -> str:
    """Build the CockroachDB SQLAlchemy URL from environment variables.

    Checks ``DB_URL`` first, otherwise composes the URL using
    ``database_password_cockroach_db`` and optional host/port/db/user overrides.
    """
    load_dotenv()
    direct_url = os.getenv("DB_URL")
    if direct_url:
        return direct_url

    password = os.getenv("database_password_cockroach_db")
    if not password:
        raise ValueError(
            "Missing database credentials: set DB_URL or database_password_cockroach_db."
        )

    user = os.getenv("DB_USER", DEFAULT_DB_USER)
    host = os.getenv("DB_HOST", DEFAULT_DB_HOST)
    port = os.getenv("DB_PORT", DEFAULT_DB_PORT)
    dbname = os.getenv("DB_NAME", DEFAULT_DB_NAME)
    return f"cockroachdb://{user}:{password}@{host}:{port}/{dbname}?sslmode=verify-full"


def get_engine() -> Engine:
    """Create a SQLAlchemy engine connected to CockroachDB."""
    return create_engine(get_database_url())
