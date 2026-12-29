# Which model should check the drafts?

Today the writer and the checker are both `gemini-3.5-flash-lite`, so a mistake the writer is blind to,
the checker may be blind to as well. Only the AI check is discussed here; the code rules stay.
**Nothing has been switched.** Official pages were read on 26 December 2026.

## Added: a second check that only warns

After the AI checker, `gemini-decision-2` answers six yes/no questions about the finished email
(`pipeline/second_check.py`). Review then shows "Look closer", or says that the check did not run. It uses one
request per finished draft and one per "Check my edits", and is never retried. Our limits are 200 a minute and 10,000 a day.

Tested on 26 December with `compare_checkers.py`: 24 emails chose the cut-off (0.45), and 27 others gave this result.

| Checks | Mistakes flagged | False alarms |
| --- | --- | --- |
| Code rules | 7 of 17 | 1 of 10 |
| + AI checker | 15 of 17 | 3 of 10 |
| + second check | 16 of 17 | 4 of 10 |

It is a small test, and we wrote and labelled the emails ourselves, so it is a sign and not proof. The second check
caught all 24 planted mistakes in both halves, but only 4 of 7 real bad drafts. Changing the questions means
choosing the cut-off again.

## What one prospect uses

- 3 "careful" requests (identify, extract, judge)
- 1 to 2 writes and 1 to 2 checks
- 1 more check each time the rep re-checks an edit
- 1 to 2 more writes and checks for each "Use this hook"

## Free limits on our account

| Model | Requests a day | Used for |
| --- | --- | --- |
| Gemini Helium | 20 | careful steps, first choice |
| Gemini 3.8 Flash | 20 | careful steps, first backup |
| Gemini 3.6 Flash | 20 | careful steps, second backup |
| Gemini Hydrogen | 20 | not used |
| Gemini 3.5 Flash-Lite | 500 | writing and checking, last backup for careful steps, and every step in prototype mode |
| Gemini 3.1 Flash-Lite | 500 | not used |

These are the account's own figures, given by its owner. Google does
[not publish](https://aistudio.google.com/docs/rate-limits) them, and they can change. Each model has its own
limit, which resets at midnight Pacific. On 25 December we also hit 5 requests a minute on Helium.
On the [free tier](https://aistudio.google.com/docs/pricing), Google may use what we send to improve its products.

So the careful models allow about 6 new prospects a day each, or 20 with all three (60 requests, 3 each).
Writing and checking share 500, which is enough for over 100 prospects, so Flash-Lite is not what limits us.

## Options

| Checker | Checks a day | Prospects a day | Main catch |
| --- | --- | --- | --- |
| Keep `gemini-3.5-flash-lite` | 500, shared with the writer | 6 on the main model, about 20 using all three careful models | same model as the writer |
| `gemini-helium` (main) | shares its 20 | 4 to 5 | costs the scarcest requests |
| `gemini-3.6-flash` or `3.8-flash` | 20 | still 6 on the main model; 10 to 20 get an independent check | uses up a backup; 12 to 15 in total, not 20 |
| Gemini Hydrogen | 20 | 6 on the main model, about 20 using all three; up to 20 get an independent check | uses up no backup, but we have never tried it |
| Gemini 3.1 Flash-Lite | 500 | 6 on the main model, about 20 using all three | uses up no backup, but it is an older model from the same family as the writer |
| Groq `gpt-oss-120b` | about 65 (our estimate) | the Gemini limit still decides | new key, new code, limits unclear |
| Cloudflare Workers AI | about 80 (our estimate) | the Gemini limit still decides | new account and code; reply shape not guaranteed |

Re-checks and "Use this hook" come out of the "checks a day" column. With 20 a day, 6 prospects with 2 checks
and one hook change each already need up to 24.

- **Groq:** its [rate limit page](https://console.groq.com/docs/rate-limits) now shows the paid Developer plan
  (10 a minute, 100 a day, 8,000 tokens a minute, 200,000 a day). Free limits are only shown in your account;
  other websites disagree about them. It supports a
  [strict reply shape](https://console.groq.com/docs/structured-outputs) and by default
  [does not keep requests](https://console.groq.com/docs/your-data). Estimate: about 3,000 tokens a check.
- **Cloudflare:** [10,000 free "neurons" a day](https://developers.cloudflare.com/workers-ai/platform/pricing/),
  reset 00:00 UTC, about 120 a check by our estimate.
  [JSON mode](https://developers.cloudflare.com/workers-ai/features/json-mode/) covers only some models and
  may fail to follow the shape. It
  [does not train on your content](https://developers.cloudflare.com/workers-ai/platform/data-usage/).

The estimates come from the size of our saved check requests (about 5,900 characters in, 1,300 out) plus a
guess for the model's thinking.

## Recommendation

Test Gemini Hydrogen as the checker, with 3.5 Flash-Lite as the fallback when its limit runs out. It needs no new
account, key or code for another provider. The app does not use it yet, so its 20 requests are spare, while
3.6 Flash, our earlier pick, would use up a backup. Its exact API name and quality still need checking.
It is still a Gemini model, so it is less independent than another company's would be.

**Test before switching** (planted mistakes):

1. Write 10 good emails and 10 with one planted mistake each: old news in the present tense, "a few", an
   invented result, a wrong amount in words, a hidden fact hinted at, a guess stated as fact, "you said"
   when they didn't.
2. Run `check()` on all 20 with each model. Count only the AI's findings (`review_problems`), because the
   code rules give the same answer whatever the model.
3. Compare bad emails caught (out of 10) and good emails wrongly flagged (out of 10).
4. Switch only if the new model catches at least 2 more and flags no more good ones.

The test takes 20 requests per model: a whole day of one careful model. With 20 emails the result is a rough
guide, not proof. To switch later, add a `CHECK_MODELS` list in `pipeline/ai.py` and use it in `check()`.
