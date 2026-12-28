import pytest

from pipeline import jobs
from pipeline import research as r

PRIYA = r.Prospect("Priya Shah", "Northwind Foods", "VP Finance")


class FakeResponse:
    def __init__(self, status, results=()):
        self.status_code, self.ok, self.text = status, status == 200, "message"
        self._results = list(results)

    def json(self):
        return {"results": self._results}


@pytest.fixture(autouse=True)
def no_adverts(monkeypatch):
    """The job feeds are tested in test_jobs.py."""
    monkeypatch.setattr(jobs, "finance_jobs", lambda *_: [])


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


@pytest.fixture
def no_full_text(monkeypatch):
    """For tests about searching: reading full pages returns nothing."""
    monkeypatch.setattr(r, "extract_pages", lambda *_: [])


def test_same_page_is_merged_and_keeps_both_snippets(monkeypatch, no_full_text):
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


def test_finance_systems_replaces_the_job_advert_search():
    searches = r.build_searches(PRIYA)
    assert len(searches) == 6 and "finance_jobs" not in searches
    assert "ERP" in searches["finance_systems"]["query"]
    assert "finance system" not in searches["challenges"]["query"]


def test_challenges_search_covers_the_company_over_the_past_year():
    params = r.build_searches(PRIYA)["challenges"]
    assert '"Northwind Foods"' in params["query"] and "Priya" not in params["query"]
    assert params["topic"] == "news" and params["time_range"] == "year"


def test_company_pages_that_do_not_name_the_person_are_kept(monkeypatch, no_full_text):
    found = {"url": "https://a.com/x", "title": "Northwind Foods buys a rival", "content": "News"}
    monkeypatch.setattr(r, "search", lambda params, _: [found] if params.get("topic") == "news" else [])
    found = r.research(PRIYA, "key")
    assert len(found.pages) == 1 and found.dropped == []


def test_dropped_pages_keep_their_reason(monkeypatch):
    found = {"url": "https://a.com/x", "title": "Northwind Foods stock slips", "content": "News"}
    monkeypatch.setattr(r, "search", lambda params, _: [found] if params.get("topic") == "news" else [])
    result = r.research(PRIYA, "key")
    assert result.pages == [] and "share price" in result.dropped[0]["dropped"]


def test_one_failed_search_keeps_the_rest_and_is_reported(monkeypatch, no_full_text):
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


URL = "https://news.com/a"
EXTRACT = "Northwind Foods is moving to a new finance system."
FULL = (
    "Home | Products | Careers\n"
    "Northwind Foods said on Monday that it will replace its finance system across all sites.\n"
    "The company expects the work to take eighteen months and to involve its finance team.\n"
    "A spokesperson said the current tools could no longer keep up with the growth of the business.\n"
)


def one_page(monkeypatch, url=URL):
    item = {"url": url, "title": "Northwind Foods replaces its finance system", "content": EXTRACT}
    monkeypatch.setattr(r, "search", lambda *_: [item])


def test_the_full_text_is_added_and_the_extract_is_kept(monkeypatch, replies):
    queue, calls = replies
    one_page(monkeypatch)
    queue += [FakeResponse(200, [{"url": URL, "raw_content": FULL}])]
    found = r.research(PRIYA, "key")
    [kept] = found.pages
    assert kept["read_in_full"] and found.failed == {}
    assert "eighteen months" in kept["text"] and "Careers" not in kept["text"]
    assert kept["text"].endswith(f"[...]\n{EXTRACT}")
    assert calls == [{"urls": [URL], "extract_depth": "basic", "format": "text", "timeout": 30}]
    r.research(PRIYA, "key")  # saved: no second request
    assert len(calls) == 1


def test_a_failed_extraction_keeps_the_extracts_and_says_why(monkeypatch, replies):
    queue, _ = replies
    one_page(monkeypatch)
    queue += [FakeResponse(432)]
    found = r.research(PRIYA, "key")
    assert found.pages[0]["text"] == EXTRACT and not found.pages[0]["read_in_full"]
    assert "432" in found.failed["full_text"]


def test_no_readable_page_is_reported_and_not_saved(monkeypatch, replies):
    queue, calls = replies
    one_page(monkeypatch)
    queue += [FakeResponse(200), FakeResponse(200)]
    assert "could not read" in r.research(PRIYA, "key").failed["full_text"]
    r.research(PRIYA, "key")
    assert len(calls) == 2


def test_one_unreadable_page_is_not_a_failure(monkeypatch, replies):
    queue, _ = replies
    items = [
        {"url": f"https://news.com/{n}", "title": f"Northwind Foods opens site number {n}", "content": EXTRACT}
        for n in ("one", "two")
    ]
    monkeypatch.setattr(r, "search", lambda *_: items)
    queue += [FakeResponse(200, [{"url": "https://news.com/two", "raw_content": FULL}])]
    found = r.research(PRIYA, "key")
    assert [x["read_in_full"] for x in found.pages] == [False, True] and found.failed == {}


def test_profile_and_video_pages_are_not_sent_for_reading(monkeypatch, replies):
    _, calls = replies
    one_page(monkeypatch, "https://linkedin.com/in/priya")
    r.research(PRIYA, "key")
    one_page(monkeypatch, "https://www.youtube.com/watch?v=1")
    r.research(PRIYA, "key")
    assert calls == []


def candidate(number, title, **extra):
    return {**page(title, url=f"https://news.com/{number}"), "source_type": "other", "published": None, **extra}


def test_the_most_useful_pages_are_chosen_with_one_copy_of_each_story():
    pages = [candidate(n, f"Northwind Foods opens depot number {n}") for n in range(8)]
    named = candidate("p", "A talk about finance", text="Priya Shah of Northwind Foods")
    wire = candidate("w", "Northwind Foods buys a bakery in Spain", source_type="press_release")
    copy = candidate("c", "Northwind Foods buys a bakery in Spain")
    chosen = r.choose_pages(pages + [copy, wire, named], PRIYA)
    assert chosen[:2] == [named, wire]
    assert len(chosen) == r.FULL_PAGES and copy not in chosen


def test_long_pages_are_cut_and_other_stories_are_left_out():
    line = "Northwind Foods reported higher sales for the year.\n"
    assert len(r.clean_page(line * 500)) == r.MAX_PAGE_CHARS
    cleaned = r.clean_page(line * 20 + "Related stories\nAnother company said it is closing three plants.")
    assert "closing" not in cleaned
    assert r.clean_page("[Menu](https://a.com)\n![logo](x.png)") == ""


def test_an_old_saved_run_still_opens_and_gets_source_types():
    advert = {
        "url": "https://careers.northwindfoods.com/1", "title": "AP Clerk at Northwind Foods",
        "text": "Northwind Foods", "published": None, "found_by": ["finance_jobs"], "job": {"status": "open"},
    }
    saved = {"pages": [advert, {**advert, "url": "https://careers.northwindfoods.com/2"}], "dropped": [], "failed": {}}
    assert r.Research(**saved).pages
    found = r.refilter(saved, PRIYA)
    assert [(x["source_type"], x["read_in_full"]) for x in found.pages] == [("company", False)] * 2


def test_learning_another_name_relabels_the_pages():
    item = {**page("Northwind Foods grows", url="https://nwf.com/x"), "source_type": "other", "published": None}
    found = r.Research(pages=[item])
    r.recover(found, PRIYA, [{"name": "NWF", "could_mean_other": False}])
    assert found.pages[0]["source_type"] == "company"


def test_an_old_company_page_gives_way_to_recent_news():
    old = candidate("o", "Northwind Foods finance open day", source_type="company", published="2023-03-01")
    new = candidate("n", "Northwind Foods opens a new depot", source_type="news", published=r.clock.today().isoformat())
    assert r.choose_pages([old, new], PRIYA) == [new, old]


def test_removed_lines_leave_a_gap_and_speakers_are_kept():
    page = (
        "We expect the new system to go live in June.\nMenu\nLogin\nSam Lee, Contoso\n"
        "We are closing three of our plants this year."
    )
    assert r.clean_page(page) == (
        "We expect the new system to go live in June.\n[...]\nSam Lee, Contoso\n"
        "We are closing three of our plants this year."
    )


ADVERT = {
    "url": "https://boards.greenhouse.io/northwindfoods/jobs/1", "title": "AP Clerk - job advert at Northwind Foods",
    "text": "Northwind Foods job advert: AP Clerk.", "published": None, "found_by": ["job_board"],
    "source_type": "job_board", "read_in_full": False, "job": {"status": "open", "reason": "r", "posted": None},
}


def test_adverts_are_added_but_never_sent_to_be_read(monkeypatch, replies):
    _, calls = replies
    one_page(monkeypatch, ADVERT["url"] + "/")  # the search found the same advert
    monkeypatch.setattr(jobs, "finance_jobs", lambda *_: [dict(ADVERT)])
    found = r.research(PRIYA, "key")
    assert found.pages == [ADVERT] and calls == [] and found.failed == {}


def test_a_failed_job_feed_does_not_stop_the_research(monkeypatch, no_full_text):
    def fail(*_):
        raise r.ResearchError("Could not read a job board.")

    one_page(monkeypatch)
    monkeypatch.setattr(jobs, "finance_jobs", fail)
    found = r.research(PRIYA, "key")
    assert len(found.pages) == 1 and found.failed["job_board"] == "Could not read a job board."


def test_two_adverts_with_one_title_survive_refilter_and_recover():
    adverts = [dict(ADVERT), {**ADVERT, "url": ADVERT["url"][:-1] + "2"}]
    found = r.refilter({"pages": adverts, "dropped": []}, PRIYA)
    r.recover(found, PRIYA, [])
    assert [(x["source_type"], x["job"]["status"]) for x in found.pages] == [("job_board", "open")] * 2


def test_the_short_web_address_is_recognised_from_the_page_title(monkeypatch, no_full_text):
    who = r.Prospect("Sergey Pashyan", "Charcuterie Artisans", "CFO")
    url = "https://charcuterie.com/italian-style-charcuterie-maker-acquires-la-quercia"
    title = "Italian-Style Charcuterie Maker Acquires La Quercia - Charcuterie Artisans"
    monkeypatch.setattr(r, "search", lambda *_: [{"url": url, "title": title, "content": "News"}])
    found = r.research(who, "key")
    assert found.pages[0]["source_type"] == "company"
    r.recover(found, who, [])
    assert found.pages[0]["source_type"] == "company"
    old = {k: v for k, v in found.pages[0].items() if k != "source_type"}
    assert r.refilter({"pages": [old], "dropped": []}, who).pages[0]["source_type"] == "company"


@pytest.mark.parametrize("typed", ["Calven Swinea", "Dr. Calven Swinea, CPA"])
def test_searches_leave_out_titles_and_are_unchanged_for_an_ordinary_name(typed):
    searches = r.build_searches(r.Prospect(typed, "Lakeland Fire + Safety", "CFO"))
    assert searches["identity"]["query"] == '"Calven Swinea" Lakeland Fire + Safety CFO'
    assert searches["interviews"]["query"] == '"Calven Swinea" "Lakeland Fire + Safety" interview podcast finance'
