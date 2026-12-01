from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import isfinite
from typing import Any

import pandas as pd


EASTERN_TIME = "America/New_York"


def parse_market_timestamp(value: object) -> pd.Timestamp | None:
    """Parse one provider timestamp and normalize it to timezone-aware UTC.

    Tradier fields can contain epoch seconds/milliseconds or ISO-8601 strings with
    mixed precision and offsets. Parsing values independently avoids pandas applying
    one inferred format to an entire mixed-format Series.
    """
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not isfinite(float(value)) or float(value) == 0:
                return None
            unit = "ms" if abs(float(value)) > 10_000_000_000 else "s"
            parsed = pd.to_datetime(value, unit=unit, utc=True, errors="raise")
        else:
            parsed = pd.to_datetime(value, utc=True, errors="raise")
        return pd.Timestamp(parsed).tz_convert("UTC")
    except (TypeError, ValueError, OverflowError, pd.errors.OutOfBoundsDatetime):
        return None


def utc_iso(value: object) -> str | None:
    parsed = parse_market_timestamp(value)
    return parsed.isoformat() if parsed is not None else None


def eastern_display(value: object) -> str:
    parsed = parse_market_timestamp(value)
    return parsed.tz_convert(EASTERN_TIME).strftime("%Y-%m-%d %I:%M:%S %p %Z") if parsed is not None else "Unavailable"


def latest_market_timestamp(*values: object) -> pd.Timestamp | None:
    parsed = [item for item in (parse_market_timestamp(value) for value in values) if item is not None]
    return max(parsed) if parsed else None


def timestamp_freshness(value: object, now: datetime | None = None) -> str:
    observed = parse_market_timestamp(value)
    if observed is None:
        return "Unavailable"
    current = pd.Timestamp(now or datetime.now(timezone.utc))
    if current.tzinfo is None:
        current = current.tz_localize("UTC")
    else:
        current = current.tz_convert("UTC")
    age_minutes = (current.to_pydatetime() - observed.to_pydatetime()).total_seconds() / 60
    if age_minutes < -5:
        return "Inconsistent future timestamp"
    eastern_now = current.tz_convert(EASTERN_TIME)
    observed_day = observed.tz_convert(EASTERN_TIME).normalize().tz_localize(None)
    current_day = eastern_now.normalize().tz_localize(None)
    if len(pd.bdate_range(observed_day, current_day)) - 1 > 1:
        return "Stale"
    in_session = eastern_now.weekday() < 5 and (9, 30) <= (eastern_now.hour, eastern_now.minute) <= (16, 15)
    if in_session and age_minutes > 30:
        return "Stale"
    return "Current" if age_minutes <= 15 else "Delayed / latest available"


def finite_number(value: object, *, minimum: float | None = None, maximum: float | None = None) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(number) or (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
        return None
    return number


@dataclass(frozen=True)
class ChainValidation:
    frame: pd.DataFrame
    rejected_rows: int
    warnings: tuple[str, ...]


def validate_option_chain(rows: list[dict[str, Any]], symbol: str, requested_expiration: date) -> ChainValidation:
    """Normalize option contracts and reject rows unsafe for spread construction."""
    accepted: list[dict[str, Any]] = []
    warnings: set[str] = set()
    for raw in rows:
        option_type = str(raw.get("option_type") or "").lower()
        strike = finite_number(raw.get("strike"), minimum=0.000001)
        bid = finite_number(raw.get("bid"), minimum=0)
        ask = finite_number(raw.get("ask"), minimum=0)
        try:
            expiration = pd.Timestamp(raw.get("expiration_date") or requested_expiration).date()
        except (TypeError, ValueError):
            expiration = None
        if option_type not in {"put", "call"} or strike is None or bid is None or ask is None or ask < bid or expiration != requested_expiration:
            warnings.add("Malformed contracts were rejected before analysis.")
            continue

        greeks = raw.get("greeks") if isinstance(raw.get("greeks"), dict) else {}
        delta = finite_number(greeks.get("delta"), minimum=-1, maximum=1)
        gamma = finite_number(greeks.get("gamma"), minimum=0)
        theta = finite_number(greeks.get("theta"))
        vega = finite_number(greeks.get("vega"), minimum=0)
        rho = finite_number(greeks.get("rho"))
        mid_iv = finite_number(greeks.get("mid_iv"), minimum=0)
        quote_at = latest_market_timestamp(raw.get("bid_date"), raw.get("ask_date"), raw.get("trade_date"))
        greeks_at = parse_market_timestamp(greeks.get("updated_at"))
        if delta is None:
            warnings.add("Some contracts have missing or invalid delta and cannot form ranked spreads.")
        if quote_at is None:
            warnings.add("Some contracts have no verifiable quote timestamp.")

        accepted.append({
            "symbol": symbol.upper(), "expiration": requested_expiration, "option_type": option_type,
            "strike": strike, "bid": bid, "ask": ask, "delta": delta,
            "open_interest": int(finite_number(raw.get("open_interest"), minimum=0) or 0),
            "volume": int(finite_number(raw.get("volume"), minimum=0) or 0),
            "gamma": gamma, "theta": theta, "vega": vega, "rho": rho, "mid_iv": mid_iv,
            "quote_timestamp": quote_at.isoformat() if quote_at is not None else None,
            "greeks_timestamp": greeks_at.isoformat() if greeks_at is not None else None,
        })
    return ChainValidation(pd.DataFrame(accepted), len(rows) - len(accepted), tuple(sorted(warnings)))
