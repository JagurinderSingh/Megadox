"""Pure analytics helpers for the Megadox dashboard.

Core math helpers use only the Python standard library so they can be imported
and unit-tested in minimal environments without optional dependencies.
"""

from __future__ import annotations

import math
from statistics import median
from typing import Sequence


def _clean_floats(values: Sequence[float | None]) -> list[float]:
    cleaned: list[float] = []
    for v in values:
        if v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            cleaned.append(f)
    return cleaned


def compute_max_drawdown_pct(closes: Sequence[float | None]) -> float | None:
    """Return worst peak-to-trough percentage drawdown (negative or 0.0)."""
    vals = _clean_floats(closes)
    if len(vals) < 2:
        return None
    peak = vals[0]
    worst = 0.0
    for price in vals[1:]:
        if price > peak:
            peak = price
        elif peak > 0:
            dd = (price - peak) / peak * 100.0
            if dd < worst:
                worst = dd
    return worst


def compute_annualized_volatility_pct(closes: Sequence[float | None]) -> float | None:
    """Return annualized volatility (%) from daily simple returns."""
    vals = _clean_floats(closes)
    if len(vals) < 3:
        return None
    returns: list[float] = []
    for prev, curr in zip(vals, vals[1:]):
        if prev > 0:
            returns.append((curr - prev) / prev)
    if len(returns) < 2:
        return None
    mean_ret = sum(returns) / len(returns)
    variance = sum((r - mean_ret) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(252) * 100.0


def compute_price_metrics(
    closes: Sequence[float | None],
    highs: Sequence[float | None] | None = None,
    lows: Sequence[float | None] | None = None,
    turnovers: Sequence[float | None] | None = None,
) -> dict[str, float | None]:
    """Compute summary price/risk metrics for a selected index window."""
    c_vals = _clean_floats(closes)
    if not c_vals:
        return {
            "latest_close": None,
            "daily_change_pct": None,
            "period_return_pct": None,
            "period_high": None,
            "period_low": None,
            "avg_turnover": None,
            "max_drawdown_pct": None,
            "ann_volatility_pct": None,
        }

    latest = c_vals[-1]
    prev = c_vals[-2] if len(c_vals) >= 2 else None
    first = c_vals[0]

    h_vals = _clean_floats(highs) if highs is not None else c_vals
    l_vals = _clean_floats(lows) if lows is not None else c_vals
    t_vals = _clean_floats(turnovers) if turnovers is not None else []

    return {
        "latest_close": latest,
        "daily_change_pct": ((latest - prev) / prev * 100.0) if prev and prev > 0 else 0.0,
        "period_return_pct": ((latest - first) / first * 100.0) if first > 0 and len(c_vals) >= 2 else 0.0,
        "period_high": max(h_vals) if h_vals else None,
        "period_low": min(l_vals) if l_vals else None,
        "avg_turnover": (sum(t_vals) / len(t_vals)) if t_vals else None,
        "max_drawdown_pct": compute_max_drawdown_pct(c_vals),
        "ann_volatility_pct": compute_annualized_volatility_pct(c_vals),
    }


def _percentile_linear(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("sorted_vals must not be empty")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    low = int(math.floor(pos))
    high = min(low + 1, len(sorted_vals) - 1)
    frac = pos - low
    return sorted_vals[low] + (sorted_vals[high] - sorted_vals[low]) * frac


def compute_valuation_percentiles(
    values: Sequence[float | None],
    higher_is_cheaper: bool = False,
) -> dict[str, float | str | None]:
    """Compute P25, median, P75, percentile rank, and valuation zone label."""
    vals = _clean_floats(values)
    if not vals:
        return {
            "latest": None,
            "p25": None,
            "median": None,
            "p75": None,
            "percentile_rank": None,
            "zone": "Insufficient Data",
        }

    latest = vals[-1]
    sorted_vals = sorted(vals)
    p25 = _percentile_linear(sorted_vals, 0.25)
    med = float(median(sorted_vals))
    p75 = _percentile_linear(sorted_vals, 0.75)

    below_or_eq = sum(1 for v in sorted_vals if v <= latest)
    pct_rank = (below_or_eq / len(sorted_vals)) * 100.0

    if len(vals) < 5:
        zone = "Limited History"
    elif higher_is_cheaper:
        zone = "Attractive" if pct_rank >= 75 else ("Stretch / Low Yield" if pct_rank <= 25 else "Fair Value")
    else:
        zone = "Undervalued" if pct_rank <= 25 else ("Rich" if pct_rank >= 75 else "Fair Value")

    return {
        "latest": latest,
        "p25": p25,
        "median": med,
        "p75": p75,
        "percentile_rank": pct_rank,
        "zone": zone,
    }


def normalize_to_base_100(values: Sequence[float | None]) -> list[float | None]:
    """Rebase a price series so its first valid positive value equals 100.0."""
    base: float | None = None
    out: list[float | None] = []
    for raw in values:
        if raw is None:
            out.append(None)
            continue
        try:
            f = float(raw)
        except (TypeError, ValueError):
            out.append(None)
            continue
        if not math.isfinite(f):
            out.append(None)
            continue
        if base is None:
            if f > 0:
                base = f
                out.append(100.0)
            else:
                out.append(None)
        else:
            out.append((f / base) * 100.0)
    return out
