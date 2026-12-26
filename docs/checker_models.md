# Which model should check the drafts?

Today the writer and the checker are both `gemini-3.5-flash-lite`, so a mistake the writer is blind to,
the checker may be blind to as well. Only the AI check is discussed here; the code rules stay.
**Nothing has been switched.** Official pages were read on 26 December 2026.

## What one prospect uses

- 3 "careful" requests (identify, extract, judge)
- 1 to 2 writes and 1 to 2 checks
- 1 more check each time the rep re-checks an edit
- 1 to 2 more writes and checks for each "Use this hook"

Seen on 25 December for `gemini-helium`: 5 requests a minute, 20 a day, reset at midnight Pacific.
Limits appeared separate per model. Google does [not publish](https://aistudio.google.com/docs/rate-limits)
free limits for these text models (they are shown in your AI Studio dashboard), so below, 20 a day for
`gemini-3.8-flash` and `gemini-3.6-flash` is an **assumption**, and the flash-lite limit is **unknown**.
All four have a [free tier](https://aistudio.google.com/docs/pricing), where Google may use what we send to
improve its products.

## Options

| Checker | Checks a day | Prospects a day | Main catch |
| --- | --- | --- | --- |
| Keep flash-lite | unknown, not hit so far | 6 on the main model, about 20 using all three careful models | same model as the writer |
| `gemini-helium` (main) | shares its 20 | 4 to 5 | costs the scarcest requests |
| `gemini-3.6-flash` or `3.8-flash` | 20 | still 6 on the main model; 10 to 20 get an independent check | uses up a backup; 12 to 15 in total, not 20 |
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

Test `gemini-3.6-flash` as the checker, with flash-lite as the fallback when its limit runs out. It needs no
new account, key or code for another provider, and it is the last backup in line, so it costs the least.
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
