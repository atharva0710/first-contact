import pytest

from pipeline import ai, cache


@pytest.fixture(autouse=True)
def separate_cache(tmp_path, monkeypatch):
    """Tests never read or write the real cache."""
    monkeypatch.setattr(cache, "ROOT", tmp_path)
    monkeypatch.setattr(cache, "FRESH", False)
    monkeypatch.setattr(ai, "_used_up", {})
    monkeypatch.setattr(ai, "_busy_until", {})
    cache.counts.clear()
