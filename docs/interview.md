# Interview pack

## 1. Before you start

- [ ] Same morning: run the live prospect (section 2) once, with **Ignore saved responses** unticked. It costs about 7 Tavily credits and 3 careful Gemini requests (20 a day per model).
- [ ] Do it the same day. Searches are reused for a day. Most AI requests include today's date, so tomorrow they are asked again.
- [ ] Check that each step of that run says **Gemini Helium** or Flash-Lite, with no "as backup". A step that used a backup may be asked again during the demo.
- [ ] Start the app from the project folder: `.venv/bin/streamlit run app.py`
- [ ] **New run** shows no "Test mode" box and no "Prototype mode is on" box.
- [ ] Open the app twice (two browser tabs): one on **New run**, one on **Dashboard**.
- [ ] On **Dashboard**, open each demo run once: Calven, Sergey (the Approved row), Rick, Ethan, Gina.
- [ ] Have these files open in the editor: `pipeline/runner.py`, `pipeline/judge.py`, `pipeline/draft.py`.
- [ ] Close `.env`, email, chat and anything private. Never show `.env`.
- [ ] Have my 5-minute demo video ready as a last resort. (The case study guide asks for one. Record it with the script in section 3.)

Say this early: "I ran this prospect this morning to protect the free daily limits. So the app reuses saved answers, and it says so on the screen."

## 2. Which prospects to use

**Live: Calven Swinea, Lakeland Fire + Safety, CFO.** Two saved runs both identified them and found real finance news: an ERP project in one, two acquisitions in the other. So there is something to talk about.

The risk: in 4 repeat drafts, only 1 passed all checks. The live draft may show problems. That is a good moment: "This is what the reviewer is for."

Also know this: both older Calven drafts say "Ready to review", but they were written before some of today's code rules. One says "right now" and the other says "recent" and "a few". Old drafts are not re-checked unless I edit one and press **Check my edits**. Do not approve either without reading it.

**Backup: Sergey Pashyan, Charcuterie Artisans (run 7).** Complete, and approved after edits. Its **Write and check** step shows two drafts, and the page shows what was added and removed. It also had two earlier drafts, but the app only lists those while a run is waiting for review, so they are not on screen now.

**Edge cases to show**

| Case | Run | What it shows |
| --- | --- | --- |
| Person has moved job | Ethan Tandowsky, Adyen | Paused: they left Adyen for ElevenLabs. Do not press **Research them at ElevenLabs** (it sends requests and closes this run). |
| Sensitive news | Gina Mastantuono, ServiceNow | **Review** asks "Is now a good time to write?" and shows a severance fact. The same fact is under **Never used**. |
| Writing to someone twice | Sergey Pashyan (run 6) | **Review** says an email to them was already approved, in run 7. |
| Draft with a problem | Rick Sykora, Precision Production (run 4) | Review shows **Fix before using**: the subject line is not supported. |

David Smith, Vector Security (run 9, "Needs your decision") is the other pause. It is the run from before the middle-initial fix, so use it only to tell that story.

**Not good live choices:** Mark Lohmann and David Smith. There is little recent news, so they get a general email.

## 3. The 5-minute demo

### 0:00 to 0:30. Start the run

**New run**. Fill **Name**, **Company**, **Role**. Press **Start research**. Calven already has saved runs, so the app asks first: press **Research them again**. ("It noticed I have researched them before, so I don't write to someone twice by accident.")

"A sales rep has a long list and no time to research each person. A generic email gets deleted. This takes a name, company and role, researches public pages, and drafts one email. A person approves it. Nothing is ever sent."

### 0:30 to 1:30. Watch the steps

Point at each step. Open **Choose the hook** when it is ready.

"Five steps. Search. Check it is the right person. Pull out facts, each with a quote. Pick one fact to open with, which I call the hook. Write and check."

"The main idea: the AI reads, rates and writes. Ordinary code checks quotes, numbers and dates and decides what may be used. A person decides what is approved."

With this morning's saved answers, this takes seconds. If they ask to see it fully live, tick **Ignore saved responses** (7 credits, 3 careful requests, two to eight minutes).

If it is still working, open **Review** and use the saved Calven run for the next part.

### 1:30 to 3:15. Review

Press **Review the draft**.

- If I opened **Review** from the top menu, check the name at the top. It opens the newest waiting draft, so pick Calven in the list on the right.
- Top of the screen: "Problems come first. Anything I must know before approving is above the email." Read what is there.
- **Why this hook**: "Here is the reason, the exact quote, the source link, the score and the date." Click the link if the internet is good.
- **Claims in the email**: "A second AI call lists each claim. Failed ones show in full. Passed ones are folded away."
- **Other facts you could use**: "If I disagree with the choice, **Use this hook** writes a new draft." Do not press it now.
- In **Email**, add `We cut close time by 40%.` Click outside the box. Press **Check my edits**. "I am inventing a number on purpose. Plain code catches any number that is not in the source." (Sends 1 fast and 1 Decisions request.)
- Delete the sentence. Press **Approve**, or a reason such as **Sounds generic**. "One click, and my decision, edits and reason are saved."

### 3:15 to 4:30. Dashboard and edge cases

Open **Dashboard**. "Every run, its status, score and hook, and what I decided."

- Press **Ethan Tandowsky**. "They have left the company. The app stops and asks. It does not guess."
- **Back to all runs**, press **Gina Mastantuono**, open **Choose the hook**. "Layoffs, lawsuits and deaths are never used. Severance is here so the rep knows, but it cannot go in the email. Review also asks whether now is a good time to write at all. Knowing when not to write matters too."
- If there is time, press **Rick Sykora**, or say: "If the checks fail, the draft is shown with its problems."

### 4:30 to 5:00. Close

"On 27 test emails, all the checks together flagged 16 of 17 mistakes, with 4 false alarms on 10 good ones. I wrote and labelled those emails, so it is a sign, not proof. Next I would have Zamp confirm what the email says about Zamp, test on drafts someone else labels, and measure reply rates. I have not measured replies yet."

## 4. If something goes wrong

**Switch when a step shows no progress for about 60 seconds.**

**How to show a saved run**

1. **Dashboard**, press the name (for Sergey, the **Approved** row).
2. Open each step to show its saved results. This works even while another run is still working.
3. For the animation, scroll down and press **Replay this run**. It shows one step about every 1.5 seconds, sends nothing, and says "This is a replay of a saved run ... Nothing is being requested now."

This works even if the live run is stuck. The live run carries on in the background. To go back to it, press its name on **Dashboard**.

| What I see | What I do | What I say |
| --- | --- | --- |
| Gemini overloaded or slow. The app can wait 2 minutes before trying a backup model. | Show the saved run. Later, press **Continue from this step** if it stopped. | "Free models get busy. On 27 December, 13 of 15 careful requests were refused. Finished steps are saved." |
| "Today's free Gemini limit is used up" | Show the saved run. Do not keep retrying. | "Limits reset at midnight Pacific time. A paid plan or another day finishes it from here." |
| Wrong person, or "Could not confirm" | Read the choices. Press **This is the person** only if it is clear. Otherwise leave it paused. | "Pausing is a valid result. A wrong person is worse than no email." |
| "No hook was used" | Show the general email and **Facts you could use**. | "It found no strong reason to write, so it did not invent one." |
| No internet | Show the saved run. It is stored on this computer. | "Research needs the web. The history does not." |
| App will not start | Check I am in the project folder and use the start command. Read the last error line. If not fixed in a minute, play the video. | "Let me show the recording while I look." |
| "Another run is in progress" | Wait, and talk through a saved run. | "One run at a time, because the free limits are small." |
| Interviewer names a surprise prospect | Say the cost, then **Start research** if I have quota. It takes two to eight minutes. | "Sure. This one is not rehearsed, so it may pause or find little. That is useful to see." |

**Last resort:** `PROTOTYPE_MODE=on` in the environment or `.env`, then restart. The fast model does every step. It is weaker: it misidentified two of three people in my test. The app shows a warning, and I should say so too.

## 5. Each step in simple words

| Step | Say this | What can go wrong | Code to open |
| --- | --- | --- | --- |
| Research | "Six web searches, up to five pages read in full, and a look for open finance jobs. Noise is dropped, with a reason. No AI here." | A search fails, or there is little news. | `pipeline/research.py`, `research`, `drop_reason` |
| Confirm the person | "The AI lists people with that name, each with a quote. Code continues only if exactly one is there now. Otherwise it asks me." | Nicknames are missed. Profiles can be out of date. | `pipeline/identify.py`, `identify`, `decide` |
| Extract facts | "Single facts, each with a quote. The quote must be on the page, and numbers must be in the quote." | A page says something false. The AI misses a fact. | `pipeline/extract.py`, `extract`, `check` |
| Choose the hook | "The AI rates each fact. Code turns ratings into a score out of 100 and one of three levels." | Ratings move between repeats. | `pipeline/judge.py`, `judge`, `judge_fact`, `why_never` |
| Write and check | "The writer sees one fact and one claim about Zamp. Code rules and an AI checker test it. One rewrite if it fails." | A guess sounds like a fact. Writer and checker are the same model. | `pipeline/draft.py`, `write`, `check`, `rule_problems` |
| Second check | "A different model answers six yes or no questions. It only warns." | It misses things, raises false alarms, and gives no reason. | `pipeline/second_check.py`, `look_closer` |
| Person's review | "I read it beside the evidence, edit it or tell the AI what to change, then approve or reject. Nothing is sent." | The person approves a flawed draft. The app records that. | `views/review.py`, `decide` |

The steps are run and saved by `work` in `pipeline/runner.py`.

## 6. Likely questions

**1. Why this problem?**
"A generic email gets deleted, and good research takes time a rep does not have. The hard part is not writing. It is finding a true, relevant reason to write, and knowing when there is none."

**2. What does the AI do, and what does the code do?**
"The AI reads pages, rates facts and writes. Code checks quotes, numbers and dates, sets the level of each fact and runs the fixed rules. The AI can flag a fact as sensitive, and code always obeys that. A person approves."

**3. How do you stop made-up facts?**
"Every fact needs a quote that is really on the page. Numbers must be in the quote. The writer gets only one fact. Then code rules and two AI checks look at the draft. This lowers the risk. It does not remove it."

**4. What if a web page lies or contains instructions?**
"A plain false sentence looks like any other source. The checks prove a page said it, not that it is true, so I show the source. For hidden instructions, I made one fake page and tried an obvious and a sneaky wording, 3 times each, on the fast model. It obeyed 0 times. Code recognised the obvious one but not the sneaky one. Six tries is a small test, and the careful models have not had it."

**5. Why not send automatically?**
"A wrong email to a real person costs trust, and you cannot take it back. The checks still miss things. So the app has no send feature."

**6. How do you know the drafts are good?**
"I tested the checkers on 27 held-out emails, 17 with a mistake and 10 good. Code rules alone flagged 7 of the 17, with 1 false alarm. Adding the AI checker made it 15, with 3 false alarms. Adding the second check made it 16, with 4. I wrote and labelled them myself, so it is a sign and not proof. It tests catching mistakes, not whether a buyer would reply."

**7. Tell us about a real failure you fixed.**
"Articles said David G. Smith. The app looked for exactly David Smith and said it could not confirm them. A real run found this. Now middle initials, titles, accents and common nicknames don't matter, and there are tests for it in `tests/test_names.py`."

**8. Did the checks miss something a person caught?**
"Yes, on Sergey's draft. It said 'that extra volume', which is a guess stated as fact, and 'without adding headcount', a result we cannot back up. The second check found no worry. I edited it before approving. That is why a person stays in."

**9. Why free models? What changes with a paid one?**
"It is a case study, so I used free tiers. That means few new prospects a day and busy servers. Paid limits would fix the first and should help the second, though I have not tested it. I would compare models on the same prospects, and check the data terms, before switching."

**10. Do results change between repeats?**
"Yes. With the fast model, 3 ratings of 6 facts gave every fact the same level each time, but scores moved by up to 32 points. Drafts changed wording every time. For one prospect 4 of 4 passed, for another 1 of 4. I have not measured the careful model, which normally picks the hook."

**11. Why one prospect at a time? How would it scale?**
"Daily limits are small and each draft is meant to be read. To scale, I would add a queue, paid limits, a shared database and several workers, and keep the review step. None of that is built."

**12. What does a prospect cost, and what are the limits?**
"Today it costs no money. A new one normally uses 7 Tavily credits, 3 careful Gemini requests, 2 to 4 fast ones and 1 second check. The limits seen on my account are 20 a day for each careful model, 500 for the fast one and 10,000 for the second check. A run usually takes two to eight minutes."

**13. What about privacy? What data do you use?**
"Public web pages and job feeds. Sites that sell contact details are excluded. The app never opens LinkedIn pages itself, but the search service can return short extracts from public LinkedIn profiles, and those can be used. Email addresses are removed before the AI reads the text. The history is kept on this computer, but page text does go to Tavily and Gemini, and on the free tier Google may use it to improve its products. A real product would need a proper privacy review."

**14. How did you use AI to build it?**
"An AI coding assistant wrote much of the code under my direction. I can walk through how each step works and why." `[your own words]` (what I decided, what I checked, what I changed or rejected)

**15. What would you do next at Zamp, and what would you measure?**
"First, confirm the claims about Zamp with someone there. Then have reps try it on real lists. I would measure reply rate against their normal emails, how much they edit, why they reject, wrong-person cases and time per draft. Reply rate is not measured today."

## 7. Numbers to remember

- 7 Tavily credits, 3 careful requests, 2 to 4 fast, 1 second check per new prospect.
- Code rules alone: 7 of 17 flagged, 1 of 10 false alarms. All checks: 16 of 17, 4 of 10.
- Second check cut-off: 0.45.
- Score below 60 out of 100 is never used automatically.
- Weights: role 35, Zamp fit 30, recency 15, source 10, specific 10.
- Hidden instructions: obeyed 0 of 6 (fast model).

## 8. Do not say

- "It is accurate because all the tests pass." The tests use made-up AI replies. They test the code.
- "The checks guarantee the email is true."
- "Sales reps have tested it." No real reps have.
- "It improves reply rates." Not measured.
- "Zamp confirmed these claims." The claims in `seller.toml` come from public Zamp material and still need confirming.
- "It cannot be tricked by a web page."
- "It never touches LinkedIn data." Search extracts can include it.
- "Both new real runs finished with the careful models." They did not on 27 December.
- "It is an official Zamp tool."
