"""On-demand cache-aside backfill service for the Megadox dashboard.

Fetches missing price or valuation windows from NSE India in rolling 30-day
chunks, cleans the records, upserts them into CockroachDB, and emits progress
events so the Streamlit UI can display live extraction status.
"""

from __future__ import annotations

import random
import time
import urllib.parse
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

from megadox.core.dates import IST
from megadox.core.http import is_empty_value, select_user_agent_and_impersonate

ProgressCallback = Callable[[dict[str, object]], None]


def iter_date_chunks(
    start_date: date,
    end_date: date,
    max_days: int = 30,
) -> list[tuple[date, date]]:
    """Split [start_date, end_date] into inclusive rolling chunks of at most max_days."""
    if start_date > end_date or max_days < 1:
        return []
    chunks: list[tuple[date, date]] = []
    cursor = start_date
    while cursor <= end_date:
        chunk_end = min(cursor + timedelta(days=max_days - 1), end_date)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


def _to_decimal(value: object) -> Decimal | None:
    if is_empty_value(value):
        return None
    cleaned = str(value).strip().replace(",", "")
    if is_empty_value(cleaned):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _parse_nse_date(raw: object) -> date | None:
    if raw is None:
        return None
    txt = str(raw).strip()
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def clean_nse_price_row(record: dict[str, object], index_id: int) -> dict[str, object] | None:
    """Normalize a single NSE ``indicesHistory`` JSON row for DB upsert."""
    trade_date = _parse_nse_date(record.get("EOD_TIMESTAMP"))
    if trade_date is None:
        return None
    return {
        "index_id": index_id,
        "trade_date": trade_date,
        "open_price": _to_decimal(record.get("EOD_OPEN_INDEX_VAL")),
        "high_price": _to_decimal(record.get("EOD_HIGH_INDEX_VAL")),
        "low_price": _to_decimal(record.get("EOD_LOW_INDEX_VAL")),
        "close_price": _to_decimal(record.get("EOD_CLOSE_INDEX_VAL")),
        "shares_traded": _to_decimal(record.get("HIT_TRADED_QTY")),
        "turnover_inr_cr": _to_decimal(record.get("HIT_TURN_OVER")),
        "last_updated_time": datetime.now(IST),
    }


def clean_nse_valuation_row(
    record: dict[str, object],
    index_id: int,
) -> dict[str, object] | None:
    """Normalize a single NSE ``indicesYield`` JSON row for DB upsert."""
    trade_date = _parse_nse_date(record.get("EOD_TIMESTAMP"))
    if trade_date is None:
        return None
    return {
        "index_id": index_id,
        "trade_date": trade_date,
        "pe_ratio": _to_decimal(record.get("EOD_PE_RATIO")),
        "pb_ratio": _to_decimal(record.get("EOD_PB_RATIO")),
        "div_yield": _to_decimal(record.get("EOD_DIV_YIELD")),
        "last_updated_time": datetime.now(IST),
    }


def _create_nse_session():
    from curl_cffi import requests

    user_agent, impersonate = select_user_agent_and_impersonate()
    session = requests.Session(impersonate=impersonate)
    headers = {
        "User-Agent": user_agent,
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.nseindia.com/reports-indices-historical-index-data",
    }
    session.get("https://www.nseindia.com/", headers=headers, timeout=15)
    time.sleep(random.uniform(1.0, 2.0))
    return session, headers


def backfill_index_data(
    engine: Engine,
    index_id: int,
    index_long_name: str,
    start_date: date,
    end_date: date,
    data_type: str = "price",
    on_progress: ProgressCallback | None = None,
) -> dict[str, object]:
    """Fetch missing chunks for ``price`` or ``valuation`` from NSE and upsert to DB."""
    if data_type not in {"price", "valuation"}:
        raise ValueError(f"Unsupported data_type: {data_type!r}")

    chunks = iter_date_chunks(start_date, end_date, max_days=30)
    total_chunks = len(chunks)
    total_fetched = 0
    total_written = 0
    encoded_name = urllib.parse.quote(index_long_name)

    def emit(event: dict[str, object]) -> None:
        if on_progress is not None:
            on_progress(event)

    if not chunks:
        return {"chunks": 0, "fetched": 0, "written": 0, "errors": []}

    errors: list[str] = []
    from sqlalchemy import text
    session, headers = _create_nse_session()

    if data_type == "price":
        endpoint = "indicesHistory"
        cleaner = clean_nse_price_row
        upsert_sql = text(
            """
            INSERT INTO price_metadata (
                index_id, trade_date, open_price, high_price, low_price,
                close_price, shares_traded, turnover_inr_cr, last_updated_time
            ) VALUES (
                :index_id, :trade_date, :open_price, :high_price, :low_price,
                :close_price, :shares_traded, :turnover_inr_cr, :last_updated_time
            )
            ON CONFLICT (index_id, trade_date) DO UPDATE SET
                open_price = COALESCE(EXCLUDED.open_price, price_metadata.open_price),
                high_price = COALESCE(EXCLUDED.high_price, price_metadata.high_price),
                low_price = COALESCE(EXCLUDED.low_price, price_metadata.low_price),
                close_price = COALESCE(EXCLUDED.close_price, price_metadata.close_price),
                shares_traded = COALESCE(EXCLUDED.shares_traded, price_metadata.shares_traded),
                turnover_inr_cr = COALESCE(EXCLUDED.turnover_inr_cr, price_metadata.turnover_inr_cr),
                last_updated_time = EXCLUDED.last_updated_time
            """
        )
    else:
        endpoint = "indicesYield"
        cleaner = clean_nse_valuation_row
        upsert_sql = text(
            """
            INSERT INTO valuation_metadata (
                index_id, trade_date, pe_ratio, pb_ratio, div_yield, last_updated_time
            ) VALUES (
                :index_id, :trade_date, :pe_ratio, :pb_ratio, :div_yield, :last_updated_time
            )
            ON CONFLICT (index_id, trade_date) DO UPDATE SET
                pe_ratio = COALESCE(EXCLUDED.pe_ratio, valuation_metadata.pe_ratio),
                pb_ratio = COALESCE(EXCLUDED.pb_ratio, valuation_metadata.pb_ratio),
                div_yield = COALESCE(EXCLUDED.div_yield, valuation_metadata.div_yield),
                last_updated_time = EXCLUDED.last_updated_time
            """
        )

    for idx, (chunk_start, chunk_end) in enumerate(chunks, start=1):
        from_str = chunk_start.strftime("%d-%m-%Y")
        to_str = chunk_end.strftime("%d-%m-%Y")
        url = (
            f"https://www.nseindia.com/api/historicalOR/{endpoint}"
            f"?indexType={encoded_name}&from={from_str}&to={to_str}"
        )
        emit(
            {
                "stage": "fetching",
                "chunk": idx,
                "total_chunks": total_chunks,
                "source": "NSE India",
                "range": f"{from_str} → {to_str}",
                "data_type": data_type,
            }
        )
        try:
            resp = session.get(url, headers=headers, timeout=15)
            status_code = resp.status_code
            if status_code != 200:
                msg = f"HTTP {status_code} for {from_str} → {to_str}"
                errors.append(msg)
                emit({"stage": "error", "chunk": idx, "total_chunks": total_chunks, "message": msg})
                continue

            payload = resp.json()
            raw_rows = payload.get("data", []) if isinstance(payload, dict) else []
            cleaned = [
                row
                for item in raw_rows
                if isinstance(item, dict) and (row := cleaner(item, index_id)) is not None
            ]
            total_fetched += len(raw_rows)

            if cleaned:
                with engine.begin() as conn:
                    conn.execute(upsert_sql, cleaned)
                total_written += len(cleaned)

            emit(
                {
                    "stage": "stored",
                    "chunk": idx,
                    "total_chunks": total_chunks,
                    "source": "NSE India",
                    "range": f"{from_str} → {to_str}",
                    "fetched": len(raw_rows),
                    "written": len(cleaned),
                }
            )
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            errors.append(msg)
            emit({"stage": "error", "chunk": idx, "total_chunks": total_chunks, "message": msg})

        if idx < total_chunks:
            time.sleep(random.uniform(1.0, 2.5))

    return {
        "chunks": total_chunks,
        "fetched": total_fetched,
        "written": total_written,
        "errors": errors,
    }
