"""Today's date, in one place. Set TEST_TODAY=2026-12-25 to repeat a run using its saved AI answers."""

import os
from datetime import date


def _fixed() -> date | None:
    """The date in TEST_TODAY, or None if it is not set."""
    value = os.getenv("TEST_TODAY", "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f'TEST_TODAY is "{value}", which is not a date. Write it as YYYY-MM-DD, or remove it.') from None


def is_fixed() -> bool:
    """True when TEST_TODAY fixes the date."""
    return _fixed() is not None


def today() -> date:
    return _fixed() or date.today()
