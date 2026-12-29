# Shared contract

`contract_levels.md` is newer and replaces the parts here about `use`, `limited_by` and `hook_id`.

The names and data fields that the parts of the pipeline agree on. Everything is a plain dict unless
stated. **Old saved runs lack every field marked (new)**, so read them with `.get()` and a sensible default.

## Dates: `pipeline/clock.py`

- `today() -> date` is the only way to get today's date. Replace every `date.today()`.
- `is_fixed() -> bool` (new) is True when `TEST_TODAY` is set.
- With `TEST_TODAY` set, `cached()` reuses saved answers however old they are.

## Sources: `pipeline/sources.py` (new)

- `SOURCE_TYPES = ("filing", "company", "press_release", "news", "profile", "other")`
- `STRENGTH: dict[str, int]` = filing 5, company 5, press_release 4, news 3, profile 1, other 1
- `LABELS: dict[str, str]` = short wording for the screen, such as "Company filing"
- `source_type(url: str, company: str, other_names: list[dict] | None = None) -> str`.
  Uses the URL only. No network. `other_names` is the identify step's list of
  `{"name", "could_mean_other", ...}`. When unsure, the answer is "other", never a stronger type.

## Pages (research step, `pages` and `dropped`)

`url, title, text, published, found_by`, optional `job` (old runs only), plus:
- `source_type` (new): one of SOURCE_TYPES
- `read_in_full` (new): True if `text` holds the page's full text (cut to a limit), not just extracts

Research output stays `{"pages", "dropped", "failed"}`. If reading full pages fails,
`failed["full_text"]` says why and the extracts are kept. The other keys of `failed` are search names.
- `research(p, api_key) -> Research` and `recover(found, p, other_names) -> list[dict]` keep their signatures.
  `recover` also re-labels `source_type` on every page of `found`, because it knows the company's other names.
- `refilter(saved, p) -> Research` fills in `source_type` on old pages.
- `finance_jobs` is replaced by a search called `finance_systems`. There are still six searches.
- `group_stories(pages)` puts the strongest source first within a story, so `find_quote` returns the best copy.
  Story fields do not change.

## Facts (extract step, `facts`)

Existing: `id, statement, category, about, event_date, quote, published, url, copies, job_status`, plus:
- `source_type` (new): from the page the quote was found on, `page.get("source_type", "other")`
- `event_date`: when it happened, or None if unknown. If another source gives an earlier, verified date
  for the same event, that date is used here.
- `date_note` (new): None, or one plain sentence when another source supplied or disagreed about the date.
- The statement, quote, url and number checks do not get weaker.

## Judged facts and the judge step

Existing: `use, score, ratings, reason, limited_by, claim`.
- `ratings` gains `source` (new), 0 to 5, from STRENGTH. The weights still add up to 100.
- `judge.date_basis(fact) -> str` (new): "event" (we know when it happened), "published" (we know only the
  article's date) or "none". Works on old facts. "published" lowers the recency rating.
- Judge output: `{"facts", "best_hook", "picture"}` plus
  `fit_warnings` (new): list of `{"kind": "role" | "competitor", "text": str}`. Empty when there is no concern.
  Warnings never change a fact's use, the draft or the status.

## Draft step

- `write(p, role, judged, hook_id: int | None = None) -> dict` (new last argument).
  None means `judged["best_hook"]`. A given id must be a fact whose use is "hook", otherwise `ValueError`.
- Output fields do not change: `status, subject, email, problems, claims, hook, source, attempts`.
  `hook` is the id of the fact really used. Screens must use it, not `best_hook`, to show the evidence.
- `write(..., change=None)`: what the rep asked for, `{"request", "subject", "email"}`, with the email as it stands on
  screen. The output's `request` is that text, or None. The greeting and sign-off on screen are kept.
- `check(email, role, p, hook, claim, facts, length=LENGTH)`: after a request, 25 to 200 words are allowed, not 50 to 130.

## Runner, store and screens

- `runner.redraft(run_id, hook_id, change=None) -> bool`: in the background, reruns only the draft step with
  that hook, or with that change. False if another run is working. Only for runs waiting for review.
- The new draft output has `earlier` (new): the previous draft outputs, oldest first, without their own `earlier`.
  If the redraft fails, the old draft and its status stay, and the rep sees why.
- A decided run's `edits` has `rewrites`: how many changes the rep asked for. Older runs don't have it.
- The draft output also has `second_check`: `{"worried": [words to show]}` or `{"failed": why}`. It is only a note: it
  never changes the problems, the status or the email. Old runs don't have it.
- `store` gains columns by migration (new): `reject_reason TEXT`, `edits TEXT` (JSON). Old databases must open.
- `pipeline/edits.py` (new): `compare(draft_subject, draft_email, final_subject, final_email) -> dict` with
  `{"changed": bool, "words_added": int, "words_removed": int, "added": [str], "removed": [str]}`.
  Filling in `[Your name]` does not count as an edit.

## AI: `pipeline/ai.py`

- `ask(instructions, content, shape, reads_pages=True, models=None)`: None means `careful_models()`:
  `CAREFUL_MODELS`, or `FAST_MODELS` when `PROTOTYPE_MODE` is on. Saved answers are kept per model.
  The fast model is also last in `CAREFUL_MODELS`. Standing in there, it is sent `thinking_level: high`.

## Settings (environment variables)

- `TEST_TODAY`: fixes the date.
- `PROTOTYPE_MODE`: `on` makes the fast model do every step. Anything else, or nothing, is off.
- `APP_PASSWORD`: when set, the app asks for it. Required if the app listens on anything but this computer.
- `RUNS_DB` (exists): where the run history file lives.
- `CACHE_DIR` (new): where saved responses live. Default `data/cache`.
