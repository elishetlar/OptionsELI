from datetime import date

from optionseli.events import events_through_expiration, fetch_bls_events, official_fomc_events, trading_days_until


class Response:
    text = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261211T083000
SUMMARY:Consumer Price Index for November 2026
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261215T083000
SUMMARY:Minor unrelated release
END:VEVENT
END:VCALENDAR"""

    def raise_for_status(self):
        return None


class Session:
    def get(self, *args, **kwargs):
        return Response()


def test_official_bls_calendar_parsing_preserves_eastern_release_time():
    events = fetch_bls_events(session=Session())
    assert len(events) == 1
    assert events[0].name == "CPI"
    assert events[0].occurs_at.isoformat() == "2026-12-11T13:30:00+00:00"


def test_event_expiration_gate_and_trading_days():
    events = official_fomc_events()
    crossing = events_through_expiration(events, date(2026, 12, 11), date(2026, 12, 1))
    assert len(crossing) == 1
    assert trading_days_until(crossing[0], date(2026, 12, 1)) == 6
