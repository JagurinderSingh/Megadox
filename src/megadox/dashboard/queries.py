"""Database query helpers and gap detection for the Megadox dashboard."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine


def expected_trading_days(start_date: date, end_date: date) -> list[date]:
    """Return expected NSE trading days between start_date and end_date (inclusive).

    Uses ``pandas_market_calendars`` (XNSE) when available, falling back to Mon-Fri
    weekdays if the optional calendar package is not installed.
    """
    if start_date > end_date:
        return []

    try:
        import pandas_market_calendars as mcal  # type: ignore

        xnse = mcal.get_calendar("XNSE")
        schedule = xnse.schedule(start_date=start_date, end_date=end_date)
        return [ts.date() for ts in schedule.index]
    except Exception:
        days: list[date] = []
        current = start_date
        while current <= end_date:
            if current.weekday() < 5:
                days.append(current)
            current += timedelta(days=1)
        return days


def find_missing_trading_days(
    existing_dates: Iterable[date],
    start_date: date,
    end_date: date,
) -> list[date]:
    """Return sorted expected trading days missing from ``existing_dates``."""
    existing_set = set(existing_dates)
    return [d for d in expected_trading_days(start_date, end_date) if d not in existing_set]


def load_indices(engine: Engine):
    """Return all indices from ``index_metadata`` ordered by index_id."""
    import pandas as pd
    from sqlalchemy import text

    query = text(
        """
        SELECT index_id, index_long_name, trading_index_name, source, last_updated_time
        FROM index_metadata
        ORDER BY index_id
        """
    )
    with engine.connect() as conn:
        return pd.read_sql(query, conn)


def load_price_history(
    engine: Engine,
    index_id: int,
    start_date: date,
    end_date: date,
):
    """Return OHLC price history for an index within [start_date, end_date]."""
    import pandas as pd
    from sqlalchemy import text

    query = text(
        """
        SELECT trade_date, open_price, high_price, low_price, close_price,
               shares_traded, turnover_inr_cr, last_updated_time
        FROM price_metadata
        WHERE index_id = :index_id
          AND trade_date BETWEEN :start_date AND :end_date
        ORDER BY trade_date
        """
    )
    with engine.connect() as conn:
        return pd.read_sql(
            query,
            conn,
            params={"index_id": index_id, "start_date": start_date, "end_date": end_date},
        )


def load_valuation_history(
    engine: Engine,
    index_id: int,
    start_date: date,
    end_date: date,
):
    """Return valuation history (PE, PB, Div Yield) for an index."""
    import pandas as pd
    from sqlalchemy import text

    query = text(
        """
        SELECT trade_date, pe_ratio, pb_ratio, div_yield, last_updated_time
        FROM valuation_metadata
        WHERE index_id = :index_id
          AND trade_date BETWEEN :start_date AND :end_date
        ORDER BY trade_date
        """
    )
    with engine.connect() as conn:
        return pd.read_sql(
            query,
            conn,
            params={"index_id": index_id, "start_date": start_date, "end_date": end_date},
        )


def load_india_vix(engine: Engine, start_date: date, end_date: date):
    """Return India VIX history within [start_date, end_date]."""
    import pandas as pd
    from sqlalchemy import text

    query = text(
        """
        SELECT trade_date, open_price, high_price, low_price, close_price,
               previous_close_price, points_change, percentage_change
        FROM india_vix_metadata
        WHERE trade_date BETWEEN :start_date AND :end_date
        ORDER BY trade_date
        """
    )
    with engine.connect() as conn:
        return pd.read_sql(query, conn, params={"start_date": start_date, "end_date": end_date})


def load_advance_decline(engine: Engine, start_date: date, end_date: date):
    """Return market-wide advance/decline history within [start_date, end_date]."""
    import pandas as pd
    from sqlalchemy import text

    query = text(
        """
        SELECT trade_date, advances, declines, advance_decline_ratio
        FROM advance_decline_metadata
        WHERE trade_date BETWEEN :start_date AND :end_date
        ORDER BY trade_date
        """
    )
    with engine.connect() as conn:
        return pd.read_sql(query, conn, params={"start_date": start_date, "end_date": end_date})


def load_pipeline_health(engine: Engine) -> list[dict[str, object]]:
    """Return row count and latest trade_date for each core metadata table."""
    tables = [
        ("price_metadata", "trade_date"),
        ("valuation_metadata", "trade_date"),
        ("india_vix_metadata", "trade_date"),
        ("advance_decline_metadata", "trade_date"),
    ]
    summary: list[dict[str, object]] = []
    from sqlalchemy import text
    with engine.connect() as conn:
        for table_name, date_col in tables:
            row = conn.execute(
                text(f"SELECT COUNT(*), MAX({date_col}) FROM {table_name}")
            ).fetchone()
            summary.append(
                {
                    "table": table_name,
                    "row_count": int(row[0]) if row and row[0] is not None else 0,
                    "latest_date": row[1] if row else None,
                }
            )
    return summary
