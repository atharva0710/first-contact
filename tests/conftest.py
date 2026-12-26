import pytest
import requests

from pipeline import ai, cache, store


@pytest.fixture(autouse=True)
def separate_from_real_data(tmp_path, monkeypatch):
    """Tests never touch the real cache, run history, keys or network."""
    monkeypatch.setattr(cache, "ROOT", tmp_path)
    monkeypatch.setattr(cache, "FRESH", False)
    monkeypatch.setattr(store, "DB", tmp_path / "runs.db")
    monkeypatch.setattr(ai, "_used_up", {})
    monkeypatch.setattr(ai, "_busy_until", {})
    for name in ("TEST_TODAY", "APP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PROTOTYPE_MODE", "")  # set but empty, so opening the app can't load it from .env

    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to use the real network.")

    monkeypatch.setattr(requests.Session, "request", blocked)
    cache.counts.clear()
