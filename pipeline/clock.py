"""Today's date, in one place. Set TEST_TODAY=2026-12-25 to repeat a run using its saved AI answers."""

import os
from datetime import date


def today() -> date:
    fixed = os.getenv("TEST_TODAY", "").strip()
    return date.fromisoformat(fixed) if fixed else date.today()
