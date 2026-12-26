# Shared contract: three levels, job adverts, sources and dates

Adds to `docs/contract.md`. Where they differ, this file wins. Old saved runs lack every field marked (new),
so read those with `.get()`.

## Judged facts (written by judge.py, read by draft.py, runner.py and views/)

- `use`: `"hook"` (used automatically), `"choose"` (new: the rep may choose it, with a caution) or `"avoid"` (never used).
- `cautions` (new): list of short plain sentences for the rep saying why to be careful. Empty for `"hook"`.
  For `"avoid"` it says why it is never used. It replaces `limited_by`, which is no longer written.
- `claim`: the seller claim the fact leads to, or None ("no clear link to what Zamp sells").
- `judge.level(fact) -> str`: the fact's `use`, with the old value `"background"` read as `"choose"`.
- `judge.cautions(fact) -> list[str]`: `fact["cautions"]`, or the old `limited_by`.
  Every reader uses these two functions, never `fact["use"]` directly, so old runs work.
- `best_hook`: id of the highest-scoring `"hook"` fact, or None.
- Code decides the level from its own rules. The AI rates facts and may flag one as sensitive.
  Its `is_pressure` mark never lowers a fact alone. Together with category "results" it means falling profits.

| Level | When |
|---|---|
| avoid | sensitive topic: category "legal", the SENSITIVE words, or the AI says "avoid" |
| choose | any of: event more than a year old, or known only as a past year; event date unknown; score below 60; debt, cost pressure or falling profits; no seller claim; job advert not open; finance hiring with no open advert |
| hook | everything else |

"Event date unknown" means `date_basis(fact) != "event"`, except that an `event_date` of just the current year
("2026") counts as known. Unverified quotes and the wrong person or company are rejected in the extract step
and never reach the judge.

## Draft

- `write(p, role, judged, hook_id=None)`: hook_id may be any fact whose level is `"hook"` or `"choose"`.
  An `"avoid"` or unknown id raises ValueError. None means `best_hook`. Output fields do not change.

## Job adverts (written by jobs.py, on a page in the research step's `pages`)

- `jobs.finance_jobs(p: Prospect, pages: list[dict]) -> list[dict]` returns ready-made pages, at most 3, or [].
  It raises `ResearchError` only if a feed could not be reached. No board, or an unconfirmed board, is simply [].
- Each page: `url, title, text, published, found_by=["job_board"], source_type="job_board", read_in_full=False`
  and `job`, with the same shape old runs have: `{"status": "open", "reason": str, "posted": "YYYY-MM-DD" | None}`.
- `url` is the canonical board address (boards.greenhouse.io/... or jobs.lever.co/...), so its type can be told from the URL.
- A feed failure is saved as `failed["job_board"]`. It is not one of the six searches.
- On a fact taken from an advert, `job_status = page["job"]["status"]` and `event_date = page["job"]["posted"]`, set by code.
- The runner does not pass pages that have a `job` to `identify`.

## Sources

- `SOURCE_TYPES` gains `"job_board"` (new): STRENGTH 5, label "Company job board".
- `source_type(url, company, other_names=None, title="") -> str`: new last argument, the page's title. It helps
  recognise the company's own site when its address uses only the first word of the name. Pass it whenever you have a page.

## Facts from the extract step

- `about`: "company" includes the company's own leaders and owners, so its CEO retiring is a company fact.
- `event_date` and `date_note` keep their meaning.

## Models that did not answer (pipeline/ai.py, already done)

- `ai.models_skipped() -> [{"model": str, "why": "timed_out" | "overloaded" | "daily_limit"}]` since
  `start_recording_models()`. `ai.WHY_SKIPPED[why]` is the wording, such as "did not answer within 2 minutes".
- `runner.record_step` saves it in the step's output as `skipped_models` (new), only when it is not empty.
  Old runs lack it, so there the screen must say the reason was not recorded.
