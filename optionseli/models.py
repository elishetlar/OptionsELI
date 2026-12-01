from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class DataMeta:
    source: str
    retrieved_at: str
    is_synthetic: bool = False
    is_delayed: bool = False
    note: str = ""
    observed_at: str = ""
    quote_at: str = ""
    chain_observed_at: str = ""
    greeks_at: str = ""


@dataclass(frozen=True)
class SpreadCandidate:
    symbol: str
    strategy: str
    expiration: date
    short_strike: float
    long_strike: float
    width: float
    short_bid: float
    short_ask: float
    long_bid: float
    long_ask: float
    short_delta: float | None
    open_interest: int
    midpoint_credit: float
    conservative_credit: float
    max_profit: float
    max_loss: float
    breakeven: float
    return_on_risk: float
    score: float = 0.0
    score_details: dict[str, float] = field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    risks: tuple[str, ...] = ()
    invalidation: str = ""
    bid_ask_width: float = 0.0
    transaction_cost: float = 0.0
    technical_distance: float | None = None
    technical_distance_atr: float | None = None
    technical_level: str = ""
    estimated_otm_probability: float | None = None
    underlying_price: float | None = None
    short_distance: float | None = None
    short_distance_percent: float | None = None
    short_distance_atr: float | None = None
    option_volume: int = 0
    implied_volatility: float | None = None
    quote_timestamp: str = ""
    greeks_timestamp: str = ""
    freshness: str = "Unavailable"
    conservative_max_profit: float = 0.0
    conservative_max_loss: float = 0.0
