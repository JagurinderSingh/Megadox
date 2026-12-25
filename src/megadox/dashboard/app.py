"""Megadox Market & On-Demand Backfill Dashboard (Streamlit)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from megadox.core.dates import today_ist
from megadox.core.db import get_engine
from megadox.dashboard.backfill import backfill_index_data
from megadox.dashboard.queries import (
    find_missing_trading_days,
    load_advance_decline,
    load_india_vix,
    load_indices,
    load_pipeline_health,
    load_price_history,
    load_valuation_history,
)

st.set_page_config(
    page_title="Megadox — NSE Index Analytics",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Subtle clean styling
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; }
    div[data-testid="stMetric"] {
        background: rgba(128, 128, 128, 0.08);
        border: 1px solid rgba(128, 128, 128, 0.2);
        border-radius: 10px;
        padding: 0.75rem 1rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def get_db_engine():
    return get_engine()


@st.cache_data(ttl=300)
def cached_indices() -> pd.DataFrame:
    return load_indices(get_db_engine())


@st.cache_data(ttl=120)
def cached_prices(index_id: int, start_date: date, end_date: date) -> pd.DataFrame:
    return load_price_history(get_db_engine(), index_id, start_date, end_date)


@st.cache_data(ttl=120)
def cached_valuations(index_id: int, start_date: date, end_date: date) -> pd.DataFrame:
    return load_valuation_history(get_db_engine(), index_id, start_date, end_date)


@st.cache_data(ttl=120)
def cached_vix(start_date: date, end_date: date) -> pd.DataFrame:
    return load_india_vix(get_db_engine(), start_date, end_date)


@st.cache_data(ttl=120)
def cached_adv_dec(start_date: date, end_date: date) -> pd.DataFrame:
    return load_advance_decline(get_db_engine(), start_date, end_date)


@st.cache_data(ttl=120)
def cached_health() -> list[dict[str, object]]:
    return load_pipeline_health(get_db_engine())


def _run_backfill_with_ui(
    index_id: int,
    index_name: str,
    start_date: date,
    end_date: date,
    data_type: str,
) -> None:
    """Run on-demand NSE backfill while streaming live extraction status."""
    lock_key = f"backfill_done_{data_type}_{index_id}_{start_date}_{end_date}"
    if st.session_state.get(lock_key):
        return

    with st.status(
        f"Fetching missing {data_type} data for **{index_name}** from backend...",
        expanded=True,
    ) as status:
        progress = st.progress(0.0)
        log_box = st.empty()
        lines: list[str] = []

        def on_progress(event: dict[str, object]) -> None:
            chunk = int(event.get("chunk", 1))
            total = max(int(event.get("total_chunks", 1)), 1)
            stage = str(event.get("stage", ""))
            if stage == "fetching":
                lines.append(
                    f"⏳ Chunk {chunk}/{total} — requesting `{event.get('range')}` "
                    f"from **{event.get('source')}**..."
                )
            elif stage == "stored":
                lines.append(
                    f"✅ Chunk {chunk}/{total} — extracted **{event.get('fetched')}** rows, "
                    f"stored **{event.get('written')}** rows in CockroachDB."
                )
                progress.progress(chunk / total)
            elif stage == "error":
                lines.append(f"⚠️ Chunk {chunk}/{total} — {event.get('message')}")
                progress.progress(chunk / total)
            log_box.markdown("\n\n".join(lines[-8:]))

        result = backfill_index_data(
            engine=get_db_engine(),
            index_id=index_id,
            index_long_name=index_name,
            start_date=start_date,
            end_date=end_date,
            data_type=data_type,
            on_progress=on_progress,
        )

        progress.progress(1.0)
        if result["errors"]:
            status.update(
                label=(
                    f"Synced {result['written']} {data_type} rows with "
                    f"{len(result['errors'])} warning(s)."
                ),
                state="complete",
            )
        else:
            status.update(
                label=(
                    f"Synced {result['written']} {data_type} rows from NSE India "
                    "and cached in CockroachDB."
                ),
                state="complete",
            )

    st.session_state[lock_key] = True
    st.cache_data.clear()


def _render_header() -> None:
    st.title("📊 Megadox — NSE Index Analytics")
    st.caption(
        "Cache-aside market dashboard backed by CockroachDB with on-demand NSE India backfill."
    )


def main() -> None:
    _render_header()

    try:
        indices_df = cached_indices()
    except Exception as exc:
        st.error(f"Could not connect to CockroachDB: {exc}")
        st.info("Check `.env` (`database_password_cockroach_db` or `DB_URL`) and retry.")
        return

    if indices_df.empty:
        st.warning("`index_metadata` is empty. Seed the table before using the dashboard.")
        return

    # ── Sidebar controls ──────────────────────────────────────────────────────
    with st.sidebar:
        st.header("Controls")
        labels = [
            f"{int(row.index_id)} — {row.index_long_name}"
            for row in indices_df.itertuples()
        ]
        default_idx = next(
            (i for i, lbl in enumerate(labels) if "NIFTY 50" in lbl and "NIFTY 500" not in lbl),
            0,
        )
        selected_label = st.selectbox("Select Index", labels, index=default_idx)
        selected_pos = labels.index(selected_label)
        selected_row = indices_df.iloc[selected_pos]
        index_id = int(selected_row["index_id"])
        index_name = str(selected_row["index_long_name"])

        default_end = today_ist()
        default_start = default_end - timedelta(days=90)
        date_range = st.date_input(
            "Date Range",
            value=(default_start, default_end),
            max_value=default_end,
        )
        if isinstance(date_range, tuple) and len(date_range) == 2:
            start_date, end_date = date_range
        else:
            start_date, end_date = default_start, default_end

        auto_fetch = st.toggle(
            "Auto-fetch missing data from NSE",
            value=False,
            help="When enabled, automatically fetches missing trading days from NSE and stores them in CockroachDB.",
        )
        manual_sync = st.button("🔄 Sync Missing Data Now", use_container_width=True)

        st.divider()
        st.caption(f"Index ID: `{index_id}`")
        st.caption(f"Last Source: `{selected_row.get('source') or 'N/A'}`")

    # ── Load DB cache ─────────────────────────────────────────────────────────
    price_df = cached_prices(index_id, start_date, end_date)
    val_df = cached_valuations(index_id, start_date, end_date)

    existing_price_dates = (
        pd.to_datetime(price_df["trade_date"]).dt.date.tolist() if not price_df.empty else []
    )
    existing_val_dates = (
        pd.to_datetime(val_df["trade_date"]).dt.date.tolist() if not val_df.empty else []
    )
    missing_price_days = find_missing_trading_days(existing_price_dates, start_date, end_date)
    missing_val_days = find_missing_trading_days(existing_val_dates, start_date, end_date)

    # ── On-demand backfill when gaps exist ────────────────────────────────────
    should_sync = manual_sync or (auto_fetch and (missing_price_days or missing_val_days))
    if should_sync and (missing_price_days or missing_val_days):
        if missing_price_days:
            _run_backfill_with_ui(
                index_id,
                index_name,
                min(missing_price_days),
                max(missing_price_days),
                "price",
            )
        if missing_val_days:
            _run_backfill_with_ui(
                index_id,
                index_name,
                min(missing_val_days),
                max(missing_val_days),
                "valuation",
            )
        price_df = cached_prices(index_id, start_date, end_date)
        val_df = cached_valuations(index_id, start_date, end_date)
        existing_price_dates = (
            pd.to_datetime(price_df["trade_date"]).dt.date.tolist() if not price_df.empty else []
        )
        missing_price_days = find_missing_trading_days(existing_price_dates, start_date, end_date)

    # ── Cache status banner ───────────────────────────────────────────────────
    if not missing_price_days and not missing_val_days:
        st.success(f"Loaded **{index_name}** directly from CockroachDB cache (no missing days).")
    else:
        st.info(
            f"**{len(missing_price_days)}** missing price day(s) and "
            f"**{len(missing_val_days)}** missing valuation day(s) detected for "
            f"`{start_date}` → `{end_date}`. Click **Sync Missing Data Now** in the sidebar "
            "to fetch them from NSE India and cache them in CockroachDB."
        )

    tab_price, tab_val, tab_health = st.tabs(
        ["📈 Price & OHLC", "💎 Valuation (PE / PB / Yield)", "🩺 Market & Pipeline Health"]
    )

    # ── Tab 1: Price & OHLC ───────────────────────────────────────────────────
    with tab_price:
        if price_df.empty:
            st.info("No price rows cached for this range yet.")
        else:
            latest = price_df.iloc[-1]
            prev = price_df.iloc[-2] if len(price_df) > 1 else latest
            close_val = float(latest["close_price"]) if pd.notna(latest["close_price"]) else 0.0
            prev_val = float(prev["close_price"]) if pd.notna(prev["close_price"]) else close_val
            pct_chg = ((close_val - prev_val) / prev_val * 100.0) if prev_val else 0.0

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Latest Close", f"{close_val:,.2f}", f"{pct_chg:+.2f}%")
            c2.metric("High", f"{float(latest['high_price']):,.2f}" if pd.notna(latest["high_price"]) else "—")
            c3.metric("Low", f"{float(latest['low_price']):,.2f}" if pd.notna(latest["low_price"]) else "—")
            c4.metric(
                "Turnover (₹ Cr)",
                f"{float(latest['turnover_inr_cr']):,.2f}" if pd.notna(latest["turnover_inr_cr"]) else "—",
            )

            fig = go.Figure(
                data=[
                    go.Candlestick(
                        x=price_df["trade_date"],
                        open=price_df["open_price"],
                        high=price_df["high_price"],
                        low=price_df["low_price"],
                        close=price_df["close_price"],
                        name=index_name,
                    )
                ]
            )
            fig.update_layout(
                title=f"{index_name} — OHLC Price History",
                xaxis_rangeslider_visible=False,
                height=440,
                margin=dict(l=20, r=20, t=50, b=20),
            )
            st.plotly_chart(fig, use_container_width=True)

            with st.expander("Raw Price Data"):
                st.dataframe(price_df, use_container_width=True)

    # ── Tab 2: Valuation ──────────────────────────────────────────────────────
    with tab_val:
        if val_df.empty:
            st.info("No valuation rows cached for this range yet.")
        else:
            latest_v = val_df.iloc[-1]
            c1, c2, c3 = st.columns(3)
            c1.metric("P/E Ratio", f"{float(latest_v['pe_ratio']):.2f}" if pd.notna(latest_v["pe_ratio"]) else "—")
            c2.metric("P/B Ratio", f"{float(latest_v['pb_ratio']):.2f}" if pd.notna(latest_v["pb_ratio"]) else "—")
            c3.metric("Div Yield (%)", f"{float(latest_v['div_yield']):.2f}%" if pd.notna(latest_v["div_yield"]) else "—")

            for col, label in [("pe_ratio", "P/E Ratio"), ("pb_ratio", "P/B Ratio"), ("div_yield", "Dividend Yield (%)")]:
                series = pd.to_numeric(val_df[col], errors="coerce").dropna()
                if series.empty:
                    continue
                vfig = go.Figure()
                vfig.add_trace(
                    go.Scatter(x=val_df["trade_date"], y=val_df[col], mode="lines", name=label)
                )
                if len(series) >= 5:
                    vfig.add_hline(
                        y=float(series.median()),
                        line_dash="dash",
                        annotation_text=f"Median ({series.median():.2f})",
                    )
                vfig.update_layout(
                    title=f"{index_name} — {label}",
                    height=290,
                    margin=dict(l=20, r=20, t=45, b=20),
                )
                st.plotly_chart(vfig, use_container_width=True)

            with st.expander("Raw Valuation Data"):
                st.dataframe(val_df, use_container_width=True)

    # ── Tab 3: Market & Pipeline Health ───────────────────────────────────────
    with tab_health:
        health = cached_health()
        cols = st.columns(len(health))
        for col, item in zip(cols, health):
            col.metric(
                str(item["table"]),
                f"{int(item['row_count']):,} rows",
                f"Latest: {item['latest_date'] or 'N/A'}",
            )

        vix_df = cached_vix(start_date, end_date)
        ad_df = cached_adv_dec(start_date, end_date)

        left, right = st.columns(2)
        with left:
            st.subheader("India VIX")
            if vix_df.empty:
                st.info("No India VIX rows in selected range.")
            else:
                vix_fig = go.Figure()
                vix_fig.add_trace(
                    go.Scatter(x=vix_df["trade_date"], y=vix_df["close_price"], mode="lines+markers", name="India VIX")
                )
                vix_fig.update_layout(height=300, margin=dict(l=15, r=15, t=20, b=20))
                st.plotly_chart(vix_fig, use_container_width=True)

        with right:
            st.subheader("Advance / Decline Ratio")
            if ad_df.empty:
                st.info("No Advance/Decline rows in selected range.")
            else:
                ad_fig = go.Figure()
                ad_fig.add_trace(
                    go.Bar(x=ad_df["trade_date"], y=ad_df["advance_decline_ratio"], name="A/D Ratio")
                )
                ad_fig.add_hline(y=1.0, line_dash="dash")
                ad_fig.update_layout(height=300, margin=dict(l=15, r=15, t=20, b=20))
                st.plotly_chart(ad_fig, use_container_width=True)


if __name__ == "__main__":
    main()
