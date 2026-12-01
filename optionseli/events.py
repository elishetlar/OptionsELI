from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

BLS_ICS_URL = "https://www.bls.gov/schedule/news_release/bls.ics"
FOMC_SOURCE_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Catalyst:
    name: str
    occurs_at: datetime
    category: str
    importance: str
    source: str
    verified: bool = True

    @property
    def occurs_on(self) -> date:
        return self.occurs_at.astimezone(EASTERN).date()


def trading_days_until(event: Catalyst, as_of: date | None = None) -> int:
    start = np.datetime64(as_of or datetime.now(EASTERN).date())
    end = np.datetime64(event.occurs_on)
    return int(np.busday_count(start, end))


def _unfold_ics(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _parse_ics_time(value: str) -> datetime | None:
    try:
        parsed = pd.to_datetime(value, errors="raise")
        timestamp = pd.Timestamp(parsed)
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize(EASTERN)
        return timestamp.tz_convert("UTC").to_pydatetime()
    except (TypeError, ValueError):
        return None


def fetch_bls_events(timeout: int = 10, session: requests.Session | None = None) -> list[Catalyst]:
    """Read high-impact releases from the official public BLS iCalendar feed."""
    response = (session or requests.Session()).get(BLS_ICS_URL, timeout=timeout, headers={"User-Agent": "OptionsELI research dashboard"})
    response.raise_for_status()
    events: list[Catalyst] = []
    current: dict[str, str] = {}
    wanted = {
        "consumer price index": "CPI",
        "producer price index": "PPI",
        "employment situation": "Employment report",
    }
    for line in _unfold_ics(response.text):
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            summary = current.get("SUMMARY", "")
            label = next((label for phrase, label in wanted.items() if phrase in summary.lower()), None)
            raw_time = current.get("DTSTART")
            if label and raw_time:
                parsed = _parse_ics_time(raw_time)
                if parsed is not None:
                    events.append(Catalyst(label, parsed, "Economic", "High", BLS_ICS_URL))
            current = {}
        elif ":" in line and current is not None:
            key, value = line.split(":", 1)
            current[key.split(";", 1)[0]] = value
    return sorted(events, key=lambda event: event.occurs_at)


def official_fomc_events() -> list[Catalyst]:
    """Verified decision/meeting dates from the Federal Reserve's published calendar."""
    decision_dates = (
        date(2026, 12, 9), date(2027, 1, 27), date(2027, 3, 17), date(2027, 4, 28),
        date(2027, 6, 9), date(2027, 7, 28), date(2027, 9, 15), date(2027, 10, 27),
        date(2027, 11, 17),
    )
    return [
        Catalyst("FOMC meeting / scheduled announcement", datetime.combine(day, time(14, 0), EASTERN), "Economic", "High", FOMC_SOURCE_URL)
        for day in decision_dates
    ]


def upcoming_economic_events(now: datetime | None = None, include_bls: bool = True) -> tuple[list[Catalyst], tuple[str, ...]]:
    current = now or datetime.now(EASTERN)
    warnings: list[str] = []
    events = official_fomc_events()
    if include_bls:
        try:
            events.extend(fetch_bls_events())
        except requests.RequestException:
            warnings.append("Official BLS calendar is temporarily unavailable; CPI, PPI and employment dates are omitted.")
    unique = {(event.name, event.occurs_at): event for event in events}
    return sorted((event for event in unique.values() if event.occurs_at >= current), key=lambda event: event.occurs_at), tuple(warnings)


def events_through_expiration(events: list[Catalyst], expiration: date, as_of: date | None = None) -> list[Catalyst]:
    start = as_of or datetime.now(EASTERN).date()
    return [event for event in events if start <= event.occurs_on <= expiration and event.importance == "High"]
