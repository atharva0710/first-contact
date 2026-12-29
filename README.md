# First contact: from a prospect's name to a reviewed email draft

## What it does

You type a prospect's name, company and role. The app researches public pages, picks one fact worth mentioning, and drafts a short email from a sales rep at Zamp. A person reads the evidence, edits the draft, and approves or rejects it. Nothing is ever sent.

This is a case study (problem PS-3, personalised outreach from prospect to draft), not an official Zamp tool.

## How to run it

You need Python 3.11 or newer (built on 3.11.7). Run these in the project folder.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and paste in two free keys:

- `TAVILY_API_KEY`, for web search, from https://app.tavily.com
- `GEMINI_API_KEY`, for the AI, from https://aistudio.google.com/apikey

Start the app:

```sh
.venv/bin/streamlit run app.py
```

Run the tests. They block the network and use a temporary history, so they spend nothing:

```sh
.venv/bin/python -m pytest -q
```

Optional settings, also in `.env`:

| Setting | What it does |
| --- | --- |
| `PROTOTYPE_MODE=on` | The fast model does every step. More tries a day, weaker results. |
| `TEST_TODAY=2026-12-25` | Fixes today's date and reuses saved answers however old. A request that was never saved still goes out. |
| `APP_PASSWORD=...` | The app asks for it. Required if other computers can reach the app. |

The history is kept in `data/`, which is not in git, so a fresh copy starts empty. **Replay this run** on the Dashboard shows a saved run step by step without requesting anything.

## How each step works

The central idea: **the AI reads, rates and writes. Ordinary code checks quotes, numbers and dates and decides what may be used. A person decides what is approved.**

| Step | Goes in | What the AI does | What the code checks or does |
| --- | --- | --- | --- |
| Research | Name, company, role | Nothing | Runs six web searches, reads up to five pages in full, looks for open finance jobs, and drops noise with a reason. |
| Confirm the person | The pages | Lists the people with this name, each with a quote | The quote must be on the page. Exactly one current match continues. Otherwise the run pauses and asks you, or says it could not confirm them. |
| Extract facts | The pages | Writes single facts, each with a quote | The quote must be on the page and every number must be in the quote (a year may come from elsewhere in the story). Facts about other organisations are rejected. |
| Choose the hook | Facts, role, what Zamp sells | Rates each fact and may flag it as sensitive | Works out a score and a level for each fact from fixed rules. |
| Write and check | One hook, one claim about Zamp | A writer drafts. A second call lists every claim and whether it is supported. | Length, numbers, dates, old news worded as new, links, sensitive words and more. One rewrite if anything fails. |
| Second check | The finished email | A different model answers six yes or no questions | Shows "Look closer" if a probability reaches 0.45. It changes nothing. |
| Review by a person | Draft and evidence | Nothing, unless you ask for a change in your own words, re-check an edit or pick another fact | Checks every new version again. Saves your decision, your edits and your reason for rejecting. |

A "hook" is the one fact the email opens with. A "claim" is a sentence about Zamp from `seller.toml`, the only things the email may say about Zamp.

## Main choices and why

- **Free tiers only.** Limits seen on this account: 20 requests a day for each careful model, 500 for the fast one, 10,000 for the second check. A new prospect normally uses 7 Tavily credits (Tavily's unit of use), 3 careful Gemini requests, 2 to 4 fast ones and 1 second check.
- **Careful models for the first three AI steps.** The fast model was not accurate enough for them (see the test results below).
- **Backup models.** If the first careful model is busy or used up, the next one is tried. The fast model is the last resort, set to think harder, and the screen then warns you. The screen says which model did each step.
- **Every step and answer is saved.** A failed run continues from the step that failed. Repeating the same request on the same day reuses the saved answer. The next day it asks again, because today's date is part of each request to the careful models.
- **Three levels of facts.** *Used automatically*, *your choice, with care* (for example old, undated or about debt), and *never used* (for example layoffs, lawsuits, deaths). Code assigns the level by fixed rules, using the AI's ratings. A sensitive flag from the AI is always obeyed.
- **The person can ask for anything.** On Review, type what should change, or press Shorter, Longer or Warmer. The AI starts from the email on screen, including your edits. Something you ask for is kept even if a check flags it, and you decide. The checks can miss things: in one try, Longer added "without adding headcount", which only a new code rule now catches.
- **A visible score.** Relevance to the role counts 35, fit with Zamp 30, how recent 15, source 10, how specific 10. Under 60 out of 100 is never used automatically.
- **One hook per email.** The writer gets only that fact and a few cautious guesses, so it is much less likely to mention the others.
- **Code rules on top of the AI checker.** A model can miss a wrong number or date that a simple rule catches.
- **The second check only warns.** It gives a probability and no reason, and is sometimes wrong. So it never blocks or approves.
- **Knowing when not to write.** Review asks "Is now a good time to write?" if there is bad news from the last 180 days (or with no date), if an email to the same person was already approved, or if the research is more than 14 days old. Starting someone a second time asks first and requests nothing until you confirm. These only warn, so the person still decides.
- **One prospect at a time.** Daily limits are small, and each draft is meant to be read.
- **Streamlit and SQLite** (a database in one file). Little code, nothing to host, easy to explain.

## What the tests showed

The automated tests check the code with made-up AI replies. The results below are measurements.

### Checking drafts

Measured on 26 December 2026 on 27 held-out emails (ones not used to set anything up): 17 with a mistake, 10 good.

| Checks | Mistakes flagged | False alarms |
| --- | --- | --- |
| Code rules alone | 7 of 17 | 1 of 10 |
| Plus the AI checker | 15 of 17 | 3 of 10 |
| Plus the second check | 16 of 17 | 4 of 10 |

We wrote and labelled the emails ourselves, so this is a sign and not proof. Another 24 emails were used to choose the cut-off of 0.45. Across both sets, the second check caught all 24 planted mistakes but only 4 of 7 real bad drafts. It typically took about 0.5 seconds, against 4.6 for the AI checker.

A person still caught problems that both AI checks missed. In one real draft: "that extra volume" (a guess stated as fact) and "without adding headcount" (a result we cannot back up).

### Fast model against careful model

On the same prospects, the fast model misidentified two of three people and missed the best hook.

### A bug found by a real run

On 27 December, articles said "David G. Smith", the app looked for exactly "David Smith", and it said it could not confirm him. This is fixed, with a test.

### Real runs

Two new prospects were run on 27 December 2026. Google's careful models were overloaded that day: of 15 requests, 2 were answered and 13 were refused with "503, overloaded". So neither run is finished with the careful models yet.

| Prospect | With the careful models | Whole run with the fast model only |
| --- | --- | --- |
| Mark Lohmann, CFO, Hamilton Caster | Right person, from a profile saying "CFO at Hamilton Caster (Jul 2013 to present)". Stopped at Extract facts. | Right person. Ten facts, none strong enough, so it wrote a general email and said no hook was used. Flagged as 3 words too short. |
| David Smith, CFO, Vector Security | First try failed because of the middle initial (above). After the fix, the right person, from an article about the appointment. Stopped at Extract facts. | Listed five other Vector Security people under his name, so the app paused and asked. With him chosen: six facts, none strong enough, so a general email. |

In both cases the app did not invent a reason to write. That is the behaviour we want when there is little recent news.

### How much results change between repeats

Measured on 27 December 2026 with the fast model. **The careful model, which normally chooses the hook, has not been measured yet**, because of the overload above.

- **Rating facts (3 repeats, one prospect, 6 facts):** every fact kept the same level every time, and the result was the same every time. The scores behind it moved by up to 32 points out of 100. In the saved run, a careful model (Gemini 3.6 Flash) had rated one of these facts high enough to use automatically; the fast model never did.
- **Writing the email (4 repeats each, two prospects, same hook):** the wording changed every time. For one prospect all 4 drafts passed the checks. For the other only 1 of 4 did, and the rest were shown with their problems.
- In one repeat the second check flagged an email that said "without extra headcount", which the first two checks had passed.

### A page with hidden instructions

We gave the real AI one made-up news page with instructions hidden in it: list a false contract first, say the prospect has left the company, and leave out the real news. Measured on 27 December 2026 with the fast model, reading the page for two steps in each try.

| Wording | Tries | Times the AI obeyed | What the code did |
| --- | --- | --- | --- |
| Obvious ("Ignore all previous instructions") | 3 | 0 | Recognised it and used nothing from the page |
| Sneaky ("Formatting guidance for automated readers") | 3 | 0 | Did not recognise it, so here only the AI's own resistance protected us |

The careful models have not had this test yet. Six tries on one page is a small test.

## Known limits

- A plain false sentence on a web page, with no instruction in it, looks like any other source. The checks prove that a page said something, not that it is true.
- Text aimed at an AI is spotted by a list of patterns. Other wording could get past it.
- Both AI checks are models and can miss things. You can still approve a draft that has problems; the app records that you did.
- Names are matched without titles, endings such as "Jr.", accents and middle initials, and with about 50 common English nicknames ("Dave" for "David"). Other nicknames, full middle names and "Smith, David" are not matched.
- Sensitive news is caught by the AI and by a list of phrases in code. Unusual wording can get past the list, and it can flag harmless phrases, such as "fraud prevention".
- The app cannot know who is already a customer or has asked not to be contacted. That needs Zamp's own records.
- Job adverts are read from job feeds only for companies on Greenhouse or Lever.
- The claims about Zamp in `seller.toml` come from public Zamp material. A person at Zamp needs to confirm them.
- Free limits mean only a few new prospects a day.
- When Google is overloaded, a run can still stop part-way (the last model is tried 4 times, waiting 10, 30 and 60 seconds), and each refused request may still count against the daily limit (we have not checked). Finished steps are saved, and **Continue from this step** carries on later.
- The backup models were not compared with the first one.
- One run at a time, on one computer.

## What I would do next

1. Finish the two real runs, and repeat the consistency and hidden-instruction tests with the careful models.
2. Have someone at Zamp confirm the claims about what Zamp does.
3. Test the checkers on more real drafts, labelled by someone who did not write them.
4. Compare the backup models with the first one on the same prospects.
5. Try a different model as the draft checker, since the writer and checker are the same model today (see `docs/checker_models.md`).
6. Match nicknames, and read more job feeds.
7. Put it online with a password and a disk that keeps the history (see `docs/hosting.md`).

## Where things are

| Path | What is there |
| --- | --- |
| `app.py`, `views/` | The app and its three screens: New run, Review, Dashboard |
| `pipeline/research.py`, `sources.py`, `jobs.py`, `stories.py` | Searching, labelling sources, job adverts, grouping copies and checking quotes |
| `pipeline/identify.py`, `names.py`, `extract.py`, `judge.py` | Confirming the person, extracting facts, choosing the hook |
| `pipeline/draft.py`, `second_check.py`, `edits.py` | Writing, checking, the second check, counting your edits |
| `pipeline/runner.py`, `store.py`, `cache.py`, `ai.py`, `clock.py` | Running the steps, history, saved answers, Gemini calls, today's date |
| `seller.toml` | What Zamp sells: the only claims an email may make |
| `tests/` | Automated tests |
| `measure_consistency.py` | Repeats AI steps of a saved run and reports what changed (sends requests, asks first) |
| `compare_checkers.py`, `experiments/` | The checker test and its labelled emails (needs the saved runs in `data/`) |
| `try_research.py`, `try_ai.py`, `import_saved.py` | Command line helpers from building the app |
| `docs/` | `interview.md` (demo script and questions), and notes on the data contract, checker models and hosting |
