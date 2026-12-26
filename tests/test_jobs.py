from datetime import date

import pytest

from pipeline import jobs

URL = "https://careers.nw.com/jobs/123-ap-clerk"
TODAY = date(2026, 12, 25)


class Page:
    def __init__(self, text="", status=200, url=URL):
        self.text, self.status_code, self.ok, self.url = text, status, status < 400, url


@pytest.mark.parametrize(
    "page, status",
    [
        (Page('"datePosted": "2026-12-01"'), "open"),
        (Page('"datePosted":"2026-12-01","validThrough":"2026-12-10T10:00"'), "closed"),
        (Page('"datePosted": "2026-03-01"'), "unknown"),
        (Page('"datePosted": "2026-99-99"'), "unknown"),
        (Page("no dates here"), "unknown"),
        (Page(status=404), "closed"),
        (Page(status=403), "unknown"),
        (Page(url="https://careers.nw.com/jobs?lang=en"), "closed"),
        (Page('"datePosted": "2026-12-01"', url=URL + "/"), "open"),
        (Page(url="https://login.nw.com/"), "unknown"),
    ],
)
def test_check_job(monkeypatch, page, status):
    monkeypatch.setattr(jobs.requests, "get", lambda *a, **k: page)
    assert jobs.check_job(URL, TODAY)["status"] == status


def test_unreachable_page_is_unknown(monkeypatch):
    def fail(*a, **k):
        raise jobs.requests.ConnectionError()

    monkeypatch.setattr(jobs.requests, "get", fail)
    assert jobs.check_job(URL, TODAY)["status"] == "unknown"
