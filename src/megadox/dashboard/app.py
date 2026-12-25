"""Megadox Market Intelligence Terminal (Streamlit Dashboard)."""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# Ensure `src/` is importable on Streamlit Community Cloud without editable install
_SRC_DIR = str(Path(__file__).resolve().parents[2])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from megadox.core.dates import IST, today_ist
from megadox.core.db import get_engine
from megadox.dashboard.analytics import (
    compute_price_metrics,
    compute_valuation_percentiles,
    normalize_to_base_100,
)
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

# ── Page Config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Megadox · NSE Market Terminal",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Design System CSS ─────────────────────────────────────────────────────────
PALETTE = {
    "bg": "#111111",
    "surface": "#19191B",
    "surface_alt": "#242427",
    "border": "rgba(226, 226, 230, 0.13)",
    "text": "#F4F4F5",
    "muted": "#929298",
    "emerald": "#FF5A1F",
    "red": "#EF5A52",
    "amber": "#FF7A32",
    "cyan": "#D4D4D8",
    "violet": "#6246FF",
}

COMPARE_COLORS = ["#FF5A1F", "#6246FF", "#D4D4D8", "#FF9A58", "#9C8CFF"]

st.markdown(
    """
    <style>
    :root { color-scheme: dark; }
    html, body, [class*="css"] { font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    .stApp { background: #111112; color: #f4f4f5; }
    [data-testid="stHeader"] { background: rgba(17,17,18,.88); border-bottom: 1px solid rgba(226,226,230,.07); }
    [data-testid="stToolbar"] { right: 1rem; }
    .block-container {
        padding-top: 2.2rem;
        padding-bottom: 3rem;
        max-width: 1640px;
    }

    /* Sidebar polish */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #18181a 0%, #121213 100%);
        border-right: 1px solid rgba(226, 226, 230, 0.11);
    }
    .brand-box {
        padding: 0.45rem 0 1.15rem;
        border-bottom: 1px solid rgba(226, 226, 230, 0.14);
        margin-bottom: 1.35rem;
    }
    .brand-title {
        font-size: 1.18rem;
        font-weight: 650;
        letter-spacing: 0.12em;
        color: #F4F4F5;
        margin: 0;
    }
    .brand-sub {
        font-size: 0.7rem;
        font-weight: 600;
        letter-spacing: 0.14em;
        color: #FF7134;
        text-transform: uppercase;
        margin-top: 0.15rem;
    }

    /* Hero header */
    .hero-card {
        background: linear-gradient(112deg, rgba(255, 90, 31, .055), rgba(27,27,29,.94) 36%, rgba(98,70,255,.045));
        border: 1px solid rgba(226, 226, 230, 0.15);
        border-radius: 5px;
        padding: 1.5rem 1.65rem;
        margin: .2rem 0 1.2rem;
        min-height: 116px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.75rem;
    }
    .hero-name {
        font-size: clamp(1.55rem, 2.6vw, 2.25rem);
        font-weight: 560;
        letter-spacing: -.045em;
        color: #F4F4F5;
        margin: 0;
        line-height: 1.2;
    }
    .hero-meta {
        font-size: 0.78rem;
        color: #A0A0A6;
        margin-top: 0.25rem;
        line-height: 1.65;
    }
    .section-kicker { color: #ff7a32; font-size: .66rem; font-weight: 650; letter-spacing: .18em; line-height: 1.4; margin: 0 0 .35rem; text-transform: uppercase; }
    .pill-row { display: flex; gap: 0.5rem; flex-wrap: wrap; align-items: center; }
    .pill {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.72rem;
        font-weight: 500;
        padding: 0.3rem 0.65rem;
        border-radius: 3px;
        border: 1px solid rgba(226, 226, 230, 0.17);
        background: rgba(18, 18, 20, 0.8);
        color: #D4D4D8;
    }
    .pill-ok {
        border-color: rgba(255, 90, 31, 0.4);
        background: rgba(255, 90, 31, 0.09);
        color: #FF8A5B;
    }
    .pill-warn {
        border-color: rgba(255, 122, 50, 0.4);
        background: rgba(255, 122, 50, 0.09);
        color: #FFA270;
    }
    .pill-danger {
        border-color: rgba(239, 90, 82, 0.4);
        background: rgba(239, 90, 82, 0.09);
        color: #FF8B84;
    }

    /* KPI cards */
    .kpi-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
        gap: 0.65rem;
        margin-bottom: 1rem;
    }
    .kpi-card {
        background: linear-gradient(145deg, #1b1b1d, #171719);
        border: 1px solid rgba(226, 226, 230, 0.12);
        border-top: 1px solid rgba(255, 90, 31, 0.65);
        border-radius: 4px;
        padding: 1rem 1.05rem;
    }
    .kpi-card.neutral { border-top-color: rgba(212, 212, 216, 0.42); }
    .kpi-card.warn { border-top-color: rgba(255, 122, 50, 0.75); }
    .kpi-card.danger { border-top-color: rgba(239, 90, 82, 0.65); }
    .kpi-label {
        font-size: 0.7rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        color: #A0A0A6;
        margin-bottom: 0.3rem;
    }
    .kpi-value {
        font-family: 'SFMono-Regular', Consolas, monospace;
        font-size: 1.32rem;
        font-weight: 550;
        letter-spacing: -.04em;
        color: #F4F4F5;
        line-height: 1.2;
    }
    .kpi-delta {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.76rem;
        margin-top: 0.25rem;
    }
    .pos { color: #FF8A5B; }
    .neg { color: #FF8B84; }
    .muted { color: #A0A0A6; }

    /* Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 0.35rem;
        background: #18181a;
        padding: 0.32rem;
        border-radius: 4px;
        border: 1px solid rgba(226, 226, 230, 0.12);
    }
    .stTabs [data-baseweb="tab"] {
        height: 2.35rem;
        border-radius: 3px;
        padding: 0 1rem;
        font-size: 0.84rem;
        font-weight: 500;
        color: #A0A0A6;
    }
    .stTabs [aria-selected="true"] {
        background: rgba(255, 90, 31, 0.12) !important;
        color: #F4F4F5 !important;
        border: 1px solid rgba(255, 90, 31, 0.25);
    }

    /* Polished native Streamlit controls and data surfaces */
    [data-testid="stMetric"], [data-testid="stDataFrame"], [data-testid="stPlotlyChart"] { border-color: rgba(226,226,230,.12); }
    [data-testid="stPlotlyChart"] { background: linear-gradient(145deg, rgba(29,29,31,.82), rgba(22,22,24,.62)); border: 1px solid rgba(226,226,230,.11); border-radius: 4px; padding: .35rem .45rem; }
    [data-testid="stDataFrame"] { border: 1px solid rgba(226,226,230,.12); border-radius: 4px; overflow: hidden; }
    [data-testid="stTabs"] { margin-top: .5rem; }
    [data-testid="stTabs"] [data-testid="stVerticalBlock"] { gap: 1rem; }
    [data-testid="stExpander"] { border: 1px solid rgba(226,226,230,.12); border-radius: 4px; background: rgba(27,27,29,.58); }
    [data-testid="stAlert"] { border-radius: 4px; }
    [data-testid="stBaseButton-primary"] { background: #ff5a1f; border-color: #ff5a1f; color: #fff; }
    [data-testid="stBaseButton-primary"]:hover { background: #e94c15; border-color: #e94c15; }
    button[kind="secondary"], [data-baseweb="select"] > div, [data-baseweb="input"] > div { border-color: rgba(226,226,230,.17) !important; border-radius: 3px !important; }
    [data-baseweb="tag"] { background: rgba(98,70,255,.18) !important; border: 1px solid rgba(98,70,255,.3); }
    [role="radiogroup"] label { border-radius: 3px; }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h5 { letter-spacing: .12em; text-transform: uppercase; color: #c7c7cb; }
    [data-testid="stCaptionContainer"] { color: #89898f; }
    :focus-visible { outline: 2px solid #ff7a32 !important; outline-offset: 2px; }
    @media (max-width: 720px) {
      .block-container { padding: 1rem .8rem 2rem; }
      .hero-card { padding: 1.15rem; }
      .kpi-grid { grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); }
      .stTabs [data-baseweb="tab"] { padding: 0 .55rem; font-size: .76rem; }
      [data-testid="stPlotlyChart"] { padding: .1rem; }
    }
    @media (prefers-reduced-motion: reduce) { *, *::before, *::after { scroll-behavior: auto !important; animation-duration: .01ms !important; animation-iteration-count: 1 !important; transition-duration: .01ms !important; } }

    /* Hide default Streamlit footer */
    footer { visibility: hidden; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ── Cached DB Layer ───────────────────────────────────────────────────────────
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


# ── UI Helpers ────────────────────────────────────────────────────────────────
def _base_layout(height: int, title: str | None = None) -> dict[str, object]:
    return dict(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(29,29,31,0.72)",
        font=dict(family="Inter, sans-serif", color="#D4D4D8", size=12),
        title=dict(text=title or "", x=0.015, font=dict(size=14, color="#F4F4F5")),
        height=height,
        margin=dict(l=16, r=16, t=44 if title else 22, b=18),
        hovermode="x unified",
        xaxis=dict(gridcolor="rgba(226,226,230,0.075)", zeroline=False, linecolor="rgba(226,226,230,.15)"),
        yaxis=dict(gridcolor="rgba(226,226,230,0.075)", zeroline=False, linecolor="rgba(226,226,230,.15)"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )


def _kpi_card(
    label: str,
    value: str,
    subtext: str = "",
    sub_class: str = "muted",
    accent: str = "",
) -> str:
    return (
        f'<div class="kpi-card {accent}">'
        f'<div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}</div>'
        f'<div class="kpi-delta {sub_class}">{subtext}</div>'
        f"</div>"
    )


def _fmt_num(val: float | None, decimals: int = 2, suffix: str = "") -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{val:,.{decimals}f}{suffix}"


def _run_backfill_with_ui(
    index_id: int,
    index_name: str,
    start_date: date,
    end_date: date,
    data_type: str,
) -> None:
    """Run on-demand NSE backfill while streaming live chunk-by-chunk progress."""
    lock_key = f"backfill_done_{data_type}_{index_id}_{start_date}_{end_date}"
    if st.session_state.get(lock_key):
        return

    with st.status(
        f"Extracting missing **{data_type}** data for **{index_name}** from NSE India...",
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
                    f"⏳ **Chunk {chunk}/{total}** · Requesting `{event.get('range')}` "
                    f"from `{event.get('source')}`"
                )
            elif stage == "stored":
                lines.append(
                    f"✅ **Chunk {chunk}/{total}** · Extracted **{event.get('fetched')}** rows → "
                    f"stored **{event.get('written')}** rows in CockroachDB"
                )
                progress.progress(chunk / total)
            elif stage == "error":
                lines.append(f"⚠️ **Chunk {chunk}/{total}** · {event.get('message')}")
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
                    f"Synced {result['written']} {data_type} row(s) with "
                    f"{len(result['errors'])} warning(s)."
                ),
                state="complete",
            )
        else:
            status.update(
                label=(
                    f"Cached {result['written']} {data_type} row(s) from NSE India "
                    "into CockroachDB."
                ),
                state="complete",
            )

    st.session_state[lock_key] = True
    st.cache_data.clear()


def _resolve_preset_dates(preset: str, today: date) -> tuple[date, date]:
    if preset == "1M":
        return today - timedelta(days=30), today
    if preset == "3M":
        return today - timedelta(days=90), today
    if preset == "6M":
        return today - timedelta(days=182), today
    if preset == "1Y":
        return today - timedelta(days=365), today
    if preset == "YTD":
        return date(today.year, 1, 1), today
    return today - timedelta(days=90), today


# ── Main App ──────────────────────────────────────────────────────────────────
def main() -> None:
    now_ist = datetime.now(IST)
    today = today_ist()

    with st.sidebar:
        st.markdown(
            """
            <div class="brand-box">
                <div class="brand-title">📊 MEGADOX</div>
                <div class="brand-sub">NSE Market Intelligence</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    try:
        indices_df = cached_indices()
    except Exception as exc:
        st.error(f"Could not connect to CockroachDB: {exc}")
        st.info("Configure `.env` (`database_password_cockroach_db` or `DB_URL`) and reload.")
        return

    if indices_df.empty:
        st.warning("`index_metadata` is empty. Seed the table before using the terminal.")
        return

    # ── Sidebar Controls ──────────────────────────────────────────────────────
    with st.sidebar:
        labels = [
            f"{int(row.index_id)} — {row.index_long_name}"
            for row in indices_df.itertuples()
        ]
        default_idx = next(
            (i for i, lbl in enumerate(labels) if "NIFTY 50" in lbl and "NIFTY 500" not in lbl),
            0,
        )
        selected_label = st.selectbox("Primary Index", labels, index=default_idx)
        selected_row = indices_df.iloc[labels.index(selected_label)]
        index_id = int(selected_row["index_id"])
        index_name = str(selected_row["index_long_name"])

        preset = st.radio(
            "Timeframe",
            options=["1M", "3M", "6M", "1Y", "YTD", "Custom"],
            index=1,
            horizontal=True,
        )
        if preset == "Custom":
            picked = st.date_input(
                "Custom Date Range",
                value=(today - timedelta(days=90), today),
                max_value=today,
            )
            if isinstance(picked, tuple) and len(picked) == 2:
                start_date, end_date = picked
            else:
                start_date, end_date = today - timedelta(days=90), today
        else:
            start_date, end_date = _resolve_preset_dates(preset, today)

        peer_options = [lbl for lbl in labels if lbl != selected_label]
        compare_labels = st.multiselect(
            "Compare Peers (up to 4)",
            options=peer_options,
            max_selections=4,
            placeholder="Add indices to compare...",
        )

        st.divider()
        st.markdown("##### Data Sync")
        auto_fetch = st.toggle(
            "Auto-fetch missing days",
            value=False,
            help="Automatically query NSE India for missing trading days and cache them in CockroachDB.",
        )
        col_sync, col_clr = st.columns([3, 2])
        manual_sync = col_sync.button("🔄 Sync Data", use_container_width=True, type="primary")
        if col_clr.button("Clear Cache", use_container_width=True):
            st.cache_data.clear()
            for k in list(st.session_state.keys()):
                if str(k).startswith("backfill_done_"):
                    del st.session_state[k]
            st.rerun()

        st.divider()
        st.caption(f"Index ID: `{index_id}` · Source: `{selected_row.get('source') or 'N/A'}`")
        st.caption(f"IST Clock: `{now_ist.strftime('%d %b %Y · %H:%M IST')}`")

    # ── Load Cached Data & Detect Gaps ────────────────────────────────────────
    price_df = cached_prices(index_id, start_date, end_date)
    val_df = cached_valuations(index_id, start_date, end_date)

    existing_p = pd.to_datetime(price_df["trade_date"]).dt.date.tolist() if not price_df.empty else []
    existing_v = pd.to_datetime(val_df["trade_date"]).dt.date.tolist() if not val_df.empty else []
    missing_p = find_missing_trading_days(existing_p, start_date, end_date)
    missing_v = find_missing_trading_days(existing_v, start_date, end_date)

    # ── On-Demand Cache-Aside Backfill ────────────────────────────────────────
    should_sync = manual_sync or (auto_fetch and (missing_p or missing_v))
    if should_sync and (missing_p or missing_v):
        if missing_p:
            _run_backfill_with_ui(index_id, index_name, min(missing_p), max(missing_p), "price")
        if missing_v:
            _run_backfill_with_ui(index_id, index_name, min(missing_v), max(missing_v), "valuation")
        price_df = cached_prices(index_id, start_date, end_date)
        val_df = cached_valuations(index_id, start_date, end_date)
        existing_p = pd.to_datetime(price_df["trade_date"]).dt.date.tolist() if not price_df.empty else []
        existing_v = pd.to_datetime(val_df["trade_date"]).dt.date.tolist() if not val_df.empty else []
        missing_p = find_missing_trading_days(existing_p, start_date, end_date)
        missing_v = find_missing_trading_days(existing_v, start_date, end_date)

    # ── Hero Header ───────────────────────────────────────────────────────────
    total_missing = len(missing_p) + len(missing_v)
    cache_pill = (
        '<span class="pill pill-ok">● DB CACHE COMPLETE</span>'
        if total_missing == 0
        else f'<span class="pill pill-warn">◐ {len(missing_p)}P / {len(missing_v)}V DAYS MISSING</span>'
    )
    st.markdown(
        f"""
        <div class="hero-card">
            <div>
                <div class="section-kicker">NSE · Market Intelligence Terminal</div>
                <div class="hero-name">{index_name}</div>
                <div class="hero-meta">
                    Window: {start_date.strftime('%d %b %Y')} → {end_date.strftime('%d %b %Y')}
                    · {len(price_df)} price bars · {len(val_df)} valuation observations
                </div>
            </div>
            <div class="pill-row">
                <span class="pill">ID #{index_id}</span>
                {cache_pill}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_price, tab_val, tab_compare, tab_health = st.tabs(
        ["📈 Price & Momentum", "💎 Valuation Zone", "⚖️ Relative Compare", "🩺 Market & Pipeline"]
    )

    # ── Tab 1: Price & Momentum ───────────────────────────────────────────────
    with tab_price:
        if price_df.empty:
            st.info(
                f"No price data cached for **{index_name}** in `{start_date}` → `{end_date}`. "
                "Click **Sync Data** in the sidebar to extract it from NSE India."
            )
        else:
            p_df = price_df.copy()
            for col in ["open_price", "high_price", "low_price", "close_price", "shares_traded", "turnover_inr_cr"]:
                p_df[col] = pd.to_numeric(p_df[col], errors="coerce")
            p_df["sma_20"] = p_df["close_price"].rolling(20, min_periods=5).mean()
            p_df["sma_50"] = p_df["close_price"].rolling(50, min_periods=10).mean()

            metrics = compute_price_metrics(
                p_df["close_price"].tolist(),
                p_df["high_price"].tolist(),
                p_df["low_price"].tolist(),
                p_df["turnover_inr_cr"].tolist(),
            )
            d_chg = metrics["daily_change_pct"] or 0.0
            p_ret = metrics["period_return_pct"] or 0.0
            mdd = metrics["max_drawdown_pct"]

            cards = [
                _kpi_card(
                    "Latest Close",
                    _fmt_num(metrics["latest_close"]),
                    f"{d_chg:+.2f}% 1D",
                    "pos" if d_chg >= 0 else "neg",
                    "" if d_chg >= 0 else "danger",
                ),
                _kpi_card(
                    "Window Return",
                    f"{p_ret:+.2f}%",
                    f"{preset} performance",
                    "pos" if p_ret >= 0 else "neg",
                    "" if p_ret >= 0 else "danger",
                ),
                _kpi_card(
                    "Range (High / Low)",
                    _fmt_num(metrics["period_high"], 0),
                    f"Low: {_fmt_num(metrics['period_low'], 0)}",
                    "muted",
                    "neutral",
                ),
                _kpi_card(
                    "Max Drawdown",
                    f"{mdd:.2f}%" if mdd is not None else "—",
                    "Peak-to-trough",
                    "neg" if (mdd is not None and mdd < -5) else "muted",
                    "danger" if (mdd is not None and mdd < -10) else "warn",
                ),
                _kpi_card(
                    "Ann. Volatility",
                    _fmt_num(metrics["ann_volatility_pct"], 1, "%"),
                    f"Avg Turnover: ₹{_fmt_num(metrics['avg_turnover'], 1)} Cr",
                    "muted",
                    "neutral",
                ),
            ]
            st.markdown(f'<div class="kpi-grid">{"".join(cards)}</div>', unsafe_allow_html=True)

            # Dual-panel Candlestick + Moving Averages + Turnover
            fig = make_subplots(
                rows=2,
                cols=1,
                shared_xaxes=True,
                vertical_spacing=0.05,
                row_heights=[0.74, 0.26],
            )
            fig.add_trace(
                go.Candlestick(
                    x=p_df["trade_date"],
                    open=p_df["open_price"],
                    high=p_df["high_price"],
                    low=p_df["low_price"],
                    close=p_df["close_price"],
                    increasing_line_color=PALETTE["emerald"],
                    decreasing_line_color=PALETTE["red"],
                    increasing_fillcolor=PALETTE["emerald"],
                    decreasing_fillcolor=PALETTE["red"],
                    name="OHLC",
                ),
                row=1,
                col=1,
            )
            if p_df["sma_20"].notna().any():
                fig.add_trace(
                    go.Scatter(
                        x=p_df["trade_date"],
                        y=p_df["sma_20"],
                        mode="lines",
                        name="SMA 20",
                        line=dict(color=PALETTE["cyan"], width=1.6),
                    ),
                    row=1,
                    col=1,
                )
            if p_df["sma_50"].notna().any():
                fig.add_trace(
                    go.Scatter(
                        x=p_df["trade_date"],
                        y=p_df["sma_50"],
                        mode="lines",
                        name="SMA 50",
                        line=dict(color=PALETTE["amber"], width=1.6, dash="dot"),
                    ),
                    row=1,
                    col=1,
                )

            bar_colors = [
                "rgba(255,90,31,0.55)" if (c >= o) else "rgba(239,90,82,0.55)"
                for o, c in zip(p_df["open_price"].fillna(0), p_df["close_price"].fillna(0))
            ]
            fig.add_trace(
                go.Bar(
                    x=p_df["trade_date"],
                    y=p_df["turnover_inr_cr"],
                    marker_color=bar_colors,
                    name="Turnover (₹ Cr)",
                    showlegend=False,
                ),
                row=2,
                col=1,
            )

            layout = _base_layout(540, f"{index_name} — Price Action & Turnover")
            layout["xaxis_rangeslider_visible"] = False
            fig.update_layout(**layout)
            fig.update_yaxes(title_text="Index", row=1, col=1, gridcolor="rgba(226,226,230,0.075)")
            fig.update_yaxes(title_text="₹ Cr", row=2, col=1, gridcolor="rgba(226,226,230,0.075)")
            fig.update_xaxes(rangeslider_visible=False, row=1, col=1)
            st.plotly_chart(fig, use_container_width=True)

            col_dl, _ = st.columns([2, 6])
            col_dl.download_button(
                "⬇ Download Price CSV",
                data=p_df.to_csv(index=False).encode("utf-8"),
                file_name=f"megadox_price_{index_id}_{start_date}_{end_date}.csv",
                mime="text/csv",
                use_container_width=True,
            )
            with st.expander("View Raw Price Ledger"):
                st.dataframe(p_df.sort_values("trade_date", ascending=False), use_container_width=True, hide_index=True)

    # ── Tab 2: Valuation Zone ─────────────────────────────────────────────────
    with tab_val:
        if val_df.empty:
            st.info(
                f"No valuation data cached for **{index_name}** in `{start_date}` → `{end_date}`. "
                "Click **Sync Data** in the sidebar to fetch PE / PB / Dividend Yield from NSE India."
            )
        else:
            v_df = val_df.copy()
            for col in ["pe_ratio", "pb_ratio", "div_yield"]:
                v_df[col] = pd.to_numeric(v_df[col], errors="coerce")

            specs = [
                ("pe_ratio", "P/E Ratio", False, PALETTE["cyan"], ""),
                ("pb_ratio", "P/B Ratio", False, PALETTE["violet"], ""),
                ("div_yield", "Dividend Yield", True, PALETTE["emerald"], "%"),
            ]

            val_cards: list[str] = []
            summary_rows: list[dict[str, object]] = []
            stats_map: dict[str, dict[str, float | str | None]] = {}

            for col, label, higher_cheaper, _color, suffix in specs:
                st_dict = compute_valuation_percentiles(v_df[col].tolist(), higher_is_cheaper=higher_cheaper)
                stats_map[col] = st_dict
                pct_rank = st_dict["percentile_rank"]
                zone = str(st_dict["zone"])
                if zone in {"Undervalued", "Attractive"}:
                    sub_cls, acc = "pos", ""
                elif zone in {"Rich", "Stretch / Low Yield"}:
                    sub_cls, acc = "neg", "danger"
                else:
                    sub_cls, acc = "muted", "neutral"

                val_cards.append(
                    _kpi_card(
                        label,
                        _fmt_num(st_dict["latest"], 2, suffix),  # type: ignore[arg-type]
                        f"{zone} · P{pct_rank:.0f}" if pct_rank is not None else zone,
                        sub_cls,
                        acc,
                    )
                )
                summary_rows.append(
                    {
                        "Metric": label,
                        "Current": _fmt_num(st_dict["latest"], 2, suffix),  # type: ignore[arg-type]
                        "P25": _fmt_num(st_dict["p25"], 2, suffix),  # type: ignore[arg-type]
                        "Median": _fmt_num(st_dict["median"], 2, suffix),  # type: ignore[arg-type]
                        "P75": _fmt_num(st_dict["p75"], 2, suffix),  # type: ignore[arg-type]
                        "Percentile": f"{pct_rank:.1f}%" if pct_rank is not None else "—",
                        "Zone": zone,
                    }
                )

            st.markdown(f'<div class="kpi-grid">{"".join(val_cards)}</div>', unsafe_allow_html=True)

            for col, label, _higher_cheaper, color, suffix in specs:
                series = v_df[col].dropna()
                if series.empty:
                    continue
                st_dict = stats_map[col]
                vfig = go.Figure()
                p25, med, p75 = st_dict["p25"], st_dict["median"], st_dict["p75"]
                if len(series) >= 5 and p25 is not None and p75 is not None:
                    vfig.add_hrect(
                        y0=float(p25),
                        y1=float(p75),
                        fillcolor="rgba(148,163,184,0.10)",
                        line_width=0,
                        annotation_text="Fair Value Band (P25–P75)",
                        annotation_position="top left",
                        annotation_font=dict(size=10, color="#94A3B8"),
                    )
                vfig.add_trace(
                    go.Scatter(
                        x=v_df["trade_date"],
                        y=v_df[col],
                        mode="lines",
                        name=label,
                        line=dict(color=color, width=2.1),
                    )
                )
                if len(series) >= 5 and med is not None:
                    vfig.add_hline(
                        y=float(med),
                        line_dash="dash",
                        line_color="rgba(248,250,252,0.5)",
                        annotation_text=f"Median {float(med):.2f}{suffix}",
                        annotation_position="bottom right",
                    )
                vfig.update_layout(**_base_layout(270, f"{index_name} — {label}"))
                st.plotly_chart(vfig, use_container_width=True)

            st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

    # ── Tab 3: Relative Compare ───────────────────────────────────────────────
    with tab_compare:
        if not compare_labels:
            st.info(
                "Select up to **4 peer indices** under **Compare Peers** in the sidebar "
                "to plot normalized (base = 100) relative performance."
            )
        else:
            compare_fig = go.Figure()
            cmp_rows: list[dict[str, object]] = []

            to_plot: list[tuple[int, str, pd.DataFrame]] = [(index_id, index_name, price_df)]
            for lbl in compare_labels:
                row = indices_df.iloc[labels.index(lbl)]
                cid = int(row["index_id"])
                cname = str(row["index_long_name"])
                cdf = cached_prices(cid, start_date, end_date)
                to_plot.append((cid, cname, cdf))

            for idx, (_cid, cname, cdf) in enumerate(to_plot):
                if cdf.empty:
                    cmp_rows.append({"Index": cname, "Bars": 0, "Return": "—", "Max DD": "—", "Ann. Vol": "—"})
                    continue
                closes = pd.to_numeric(cdf["close_price"], errors="coerce").tolist()
                rebased = normalize_to_base_100(closes)
                m = compute_price_metrics(closes)
                compare_fig.add_trace(
                    go.Scatter(
                        x=cdf["trade_date"],
                        y=rebased,
                        mode="lines",
                        name=cname,
                        line=dict(color=COMPARE_COLORS[idx % len(COMPARE_COLORS)], width=2.4 if idx == 0 else 1.8),
                    )
                )
                cmp_rows.append(
                    {
                        "Index": cname,
                        "Bars": len(cdf),
                        "Return": f"{(m['period_return_pct'] or 0.0):+.2f}%",
                        "Max DD": f"{m['max_drawdown_pct']:.2f}%" if m["max_drawdown_pct"] is not None else "—",
                        "Ann. Vol": _fmt_num(m["ann_volatility_pct"], 1, "%"),
                    }
                )

            compare_fig.add_hline(y=100.0, line_dash="dash", line_color="rgba(148,163,184,0.4)")
            compare_fig.update_layout(**_base_layout(430, "Relative Performance (Rebased to 100)"))
            st.plotly_chart(compare_fig, use_container_width=True)
            st.dataframe(pd.DataFrame(cmp_rows), use_container_width=True, hide_index=True)

    # ── Tab 4: Market & Pipeline Health ───────────────────────────────────────
    with tab_health:
        health = cached_health()
        h_cards = [
            _kpi_card(
                str(item["table"]),
                f"{int(item['row_count']):,}",
                f"Latest: {item['latest_date'] or 'N/A'}",
                "pos" if int(item["row_count"]) > 0 else "neg",
                "" if int(item["row_count"]) > 0 else "danger",
            )
            for item in health
        ]
        st.markdown(f'<div class="kpi-grid">{"".join(h_cards)}</div>', unsafe_allow_html=True)

        vix_df = cached_vix(start_date, end_date)
        ad_df = cached_adv_dec(start_date, end_date)

        left, right = st.columns(2)
        with left:
            if vix_df.empty:
                st.info("No India VIX observations cached in this date window.")
            else:
                vix_vals = pd.to_numeric(vix_df["close_price"], errors="coerce")
                vix_fig = go.Figure()
                vix_fig.add_hrect(y0=0, y1=15, fillcolor="rgba(255,90,31,0.055)", line_width=0)
                vix_fig.add_hrect(y0=15, y1=20, fillcolor="rgba(255,122,50,0.055)", line_width=0)
                vix_fig.add_hrect(y0=20, y1=max(float(vix_vals.max() or 25) + 4, 25), fillcolor="rgba(239,90,82,0.05)", line_width=0)
                vix_fig.add_trace(
                    go.Scatter(
                        x=vix_df["trade_date"],
                        y=vix_vals,
                        mode="lines+markers",
                        name="India VIX",
                        line=dict(color=PALETTE["amber"], width=2.1),
                        fill="tozeroy",
                        fillcolor="rgba(255,122,50,0.07)",
                    )
                )
                vix_fig.update_layout(**_base_layout(310, "India VIX — Volatility Regime"))
                st.plotly_chart(vix_fig, use_container_width=True)

        with right:
            if ad_df.empty:
                st.info("No Advance/Decline observations cached in this date window.")
            else:
                ratios = pd.to_numeric(ad_df["advance_decline_ratio"], errors="coerce").fillna(0)
                ad_colors = [PALETTE["emerald"] if r >= 1.0 else PALETTE["red"] for r in ratios]
                ad_fig = go.Figure()
                ad_fig.add_trace(
                    go.Bar(
                        x=ad_df["trade_date"],
                        y=ratios,
                        marker_color=ad_colors,
                        name="A/D Ratio",
                    )
                )
                ad_fig.add_hline(y=1.0, line_dash="dash", line_color="rgba(248,250,252,0.55)")
                ad_fig.update_layout(**_base_layout(310, "Market Breadth — Advance / Decline Ratio"))
                st.plotly_chart(ad_fig, use_container_width=True)

        with st.expander("Tracked Indices Metadata Snapshot"):
            st.dataframe(indices_df, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
