import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from pipeline import cache, clock


def test_today_is_the_real_date_unless_test_today_is_set(monkeypatch):
    assert not clock.is_fixed() and clock.today() == date.today()
    monkeypatch.setenv("TEST_TODAY", "2026-12-25")
    assert clock.is_fixed() and clock.today() == date(2026, 12, 25)


def test_a_badly_written_date_is_explained(monkeypatch):
    monkeypatch.setenv("TEST_TODAY", "25/12/2026")
    with pytest.raises(ValueError, match="TEST_TODAY.*YYYY-MM-DD"):
        clock.today()
    # The cache must report it too, not treat it as a damaged file and ask again.
    with pytest.raises(ValueError, match="TEST_TODAY"):
        cache.cached("t", {}, lambda: 1, max_age=1)


def test_cache_dir_moves_the_saved_answers(tmp_path):
    shown = subprocess.run(
        [sys.executable, "-c", "from pipeline import cache; print(cache.ROOT)"],
        env={**os.environ, "CACHE_DIR": str(tmp_path)},
        cwd=Path(__file__).parent.parent, capture_output=True, text=True, check=True,
    )
    assert shown.stdout.strip() == str(tmp_path)
