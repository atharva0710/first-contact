import pytest

from pipeline import research as r

PRIYA = r.Prospect("Priya Shah", "Northwind Foods", "VP Finance")


class FakeResponse:
    def __init__(self, status, results=()):
        self.status_code, self.ok, self.text = status, status == 200, "message"
        self._results = list(results)

    def json(self):
        return {"results": self._results}


@pytest.fixture
def replies(monkeypatch):
    """Queue of responses for requests.post. Sleeping is skipped."""
    queue, calls = [], []

    def post(url, **kwargs):
        calls.append(kwargs["json"])
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(r.requests, "post", post)
    monkeypatch.setattr(r.time, "sleep", lambda _: None)
    return queue, calls


def test_same_page_is_merged_and_keeps_both_snippets(monkeypatch):
    def fake_search(params, _key):
        if params["query"].endswith("announces"):
            return [{"url": "https://a.com/x/", "title": "Northwind Foods grows", "content": "one", "published_date": None}]
        if "funding" in params["query"]:
            return [{"url": "https://a.com/x#top", "title": "Northwind Foods grows", "content": "two", "published_date": "2026"}]
        return []

    monkeypatch.setattr(r, "search", fake_search)
    [page] = r.research(PRIYA, "key").pages
    assert "one" in page["text"] and "two" in page["text"]
    assert page["published"] == "2026"
    assert page["found_by"] == ["company_news", "growth"]


def test_no_results_is_not_an_error(monkeypatch):
    monkeypatch.setattr(r, "search", lambda *_: [])
    assert r.research(PRIYA, "key") == r.Research()


def test_temporary_failures_are_retried(replies):
    queue, calls = replies
    queue += [r.requests.ConnectionError(), FakeResponse(429), FakeResponse(200, [{"url": "u"}])]
    assert r.search({"query": "q"}, "key") == [{"url": "u"}]
    assert len(calls) == 3


def test_gives_up_after_three_attempts(replies):
    queue, _ = replies
    queue += [FakeResponse(503)] * 3
    with pytest.raises(r.ResearchError, match="Gave up after 3"):
        r.search({"query": "q"}, "key")


@pytest.mark.parametrize("status", [400, 401, 432])
def test_permanent_failures_are_not_retried(replies, status):
    queue, calls = replies
    queue += [FakeResponse(status)]
    with pytest.raises(r.ResearchError):
        r.search({"query": "q"}, "key")
    assert len(calls) == 1


def page(title, text="About Northwind Foods", found_by=("growth",), url="https://news.com/a"):
    return {"title": title, "text": text, "found_by": list(found_by), "url": url}


@pytest.mark.parametrize(
    "candidate, reason",
    [
        (page("Northwind Foods opens in Spain"), None),
        (page("Northwind Foods stock slips"), "share price"),
        (page("Northwind Foods Announces Q4 Results, Stock Down 10% Despite Guidance Beat"), None),
        (page("Northwind Foods shares drop 12% due to lower margin target"), None),
        (page("Northwind Foods stock falls after acquisition"), None),
        (page("Northwind Foods Stock: CEO Invests $3M Amid 32% Decline"), "share price"),
        (page("Northwind Foods Stock Gets Fair Value Trim After Lower Margin Guidance"), "analyst"),
        (page("Fund Acquires New Holdings in Northwind Foods"), "analyst"),
        (page("Northwind Foods Stock Price, Analysis & Forecast: 5 Year Targets"), "analyst"),
        (page("Northwind Foods stock price falls on weak forecast"), None),
        (page("Northwind Foods cuts costs", found_by=["challenges"]), None),
        (page("Food makers face rising costs", found_by=["challenges"]), "headline"),
        (page("Startups raise millions"), "headline"),
        (page("Something else", text="unrelated"), "neither"),
        (page("Why shares matter", text="Priya Shah of Northwind Foods"), None),
        (page("Meet the CFO", found_by=["interviews"]), None),
    ],
)
def test_drop_reason(candidate, reason):
    actual = r.drop_reason(candidate, PRIYA, set())
    assert actual is None if reason is None else reason in actual


def test_regional_copies_are_dropped_but_separate_adverts_are_kept():
    seen = set()
    us, uk = "https://www.nw.com/bio", "https://uk.nw.com/bio"
    assert r.drop_reason(page("Bio", found_by=["identity"], url=us), PRIYA, seen) is None
    assert "copy" in r.drop_reason(page("Bio", found_by=["identity"], url=uk), PRIYA, seen)
    for url in (us, uk):
        assert r.drop_reason(page("AP Clerk", found_by=["finance_jobs"], url=url), PRIYA, seen) is None


def test_challenges_search_covers_the_company_over_the_past_year():
    params = r.build_searches(PRIYA)["challenges"]
    assert '"Northwind Foods"' in params["query"] and "Priya" not in params["query"]
    assert params["topic"] == "news" and params["time_range"] == "year"


def test_company_pages_that_do_not_name_the_person_are_kept(monkeypatch):
    found = {"url": "https://a.com/x", "title": "Northwind Foods buys a rival", "content": "News"}
    monkeypatch.setattr(r, "search", lambda params, _: [found] if params.get("topic") == "news" else [])
    found = r.research(PRIYA, "key")
    assert len(found.pages) == 1 and found.dropped == []


def test_dropped_pages_keep_their_reason(monkeypatch):
    found = {"url": "https://a.com/x", "title": "Northwind Foods stock slips", "content": "News"}
    monkeypatch.setattr(r, "search", lambda params, _: [found] if params.get("topic") == "news" else [])
    result = r.research(PRIYA, "key")
    assert result.pages == [] and "share price" in result.dropped[0]["dropped"]


def test_one_failed_search_keeps_the_rest_and_is_reported(monkeypatch):
    def fake_search(params, _key):
        if "interview" in params["query"]:
            raise r.ResearchError("Tavily returned 500")
        return [{"url": "https://a.com/x", "title": "Northwind Foods grows", "content": "News"}]

    monkeypatch.setattr(r, "search", fake_search)
    found = r.research(PRIYA, "key")
    assert len(found.pages) == 1
    assert found.failed == {"interviews": "Tavily returned 500"}


def test_all_searches_failing_stops_the_run(monkeypatch):
    def fake_search(*_):
        raise r.ResearchError("Tavily rejected the API key.")

    monkeypatch.setattr(r, "search", fake_search)
    with pytest.raises(r.ResearchError, match="rejected"):
        r.research(PRIYA, "key")


def test_legal_endings_are_ignored_when_searching_and_filtering():
    formal = r.Prospect("Priya Shah", "Northwind Foods, Inc.", "VP Finance")
    assert all("Inc" not in search["query"] for search in r.build_searches(formal).values())
    assert r.drop_reason(page("Northwind Foods opens in Spain"), formal, set()) is None


def test_saved_research_is_filtered_by_todays_rules():
    from pipeline.research import Prospect, refilter
    contact = {"title": "Priya Shah Email & Phone Number", "url": "https://rocketreach.co/priya", "text": "Priya Shah at Northwind", "found_by": ["identity"], "published": None}
    news = {"title": "Northwind names Priya Shah CFO", "url": "https://news.com/a", "text": "Northwind names Priya Shah as CFO", "found_by": ["identity"], "published": None}
    found = refilter({"pages": [contact, news], "dropped": []}, Prospect("Priya Shah", "Northwind", "CFO"))
    assert [page["title"] for page in found.pages] == [news["title"]] and len(found.dropped) == 1
