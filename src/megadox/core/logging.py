"""Shared logging configuration for Megadox scripts."""

import logging


def configure_logging(name: str, level: int = logging.INFO) -> logging.Logger:
    """Configure root stream logging once and return a named logger."""
    logging.basicConfig(
        level=level,
        format="%(message)s",
        handlers=[logging.StreamHandler()],
    )
    return logging.getLogger(name)
