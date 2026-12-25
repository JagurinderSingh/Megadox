"""HTTP fingerprinting and data-cleaning constants."""

import random

EMPTY_DATA_VALUES = [
    None,
    "None",
    "0",
    0,
    "-",
    "NaN",
    "Null",
    "NULL",
    "null",
    "none",
    "",
    " ",
    "nan",
]

USER_AGENT_IMPERSONATES: dict[str, str] = {
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36": "chrome124",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36": "chrome120",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0.0.0 Safari/537.36": "chrome116",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36": "chrome110",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/107.0.0.0 Safari/537.36": "chrome107",
}


def select_user_agent_and_impersonate() -> tuple[str, str]:
    """Return a matched (user_agent, curl_cffi_impersonate) pair."""
    user_agent = random.choice(list(USER_AGENT_IMPERSONATES.keys()))
    return user_agent, USER_AGENT_IMPERSONATES[user_agent]


def is_empty_value(value: object) -> bool:
    """Return True if a scraped field should be treated as missing/empty."""
    return value in EMPTY_DATA_VALUES
