# Putting the app online

The need: one interviewer opens a link and runs it live, at some point in the next month.
Prices and pages were read on 26 December 2026. Since 27 December 2026 the app is
live on Streamlit Community Cloud at <https://first-contact.streamlit.app/>, behind a password.

## What the app needs

- **Exactly one always-on process.** A run works in a background thread and a lock in memory stops a second
  one. Two copies would each have their own lock. A restart stops the current run (it can be continued).
- **Websockets**, which Streamlit uses to talk to the browser.
- **Three secrets:** `TAVILY_API_KEY`, `GEMINI_API_KEY`, `APP_PASSWORD`.
- **Listening on the network.** `.streamlit/config.toml` says `localhost`. A host must override it with
  `--server.address 0.0.0.0`, and then the app refuses to start without a password.
- **No `TEST_TODAY`.** It would freeze the date and reuse old answers.
- **Time:** the app itself starts in seconds. A run takes a few minutes (one saved run took about 3.5,
  mostly the AI steps). A host that sleeps when idle adds its wake-up time, up to about a minute on Render free.

## Keeping the run history

The history is one SQLite file, `data/runs.db`. Saved search and AI answers are in `data/cache`. Both must be
on a **persistent disk**, set with `RUNS_DB` and `CACHE_DIR`. Without one, a restart, redeploy or wake from
sleep wipes the disk: every past run is gone, and repeating a prospect spends new credits and requests.

Back up (safe while the app is running):

```
python -c "import os, sqlite3; a = sqlite3.connect(os.getenv('RUNS_DB', 'data/runs.db')); b = sqlite3.connect('runs-backup.db'); a.backup(b)"
```

Copy `runs-backup.db` off the host. To restore, stop the app and put it back at the `RUNS_DB` path.

## Hosts

| Host | Cost now | Persistent disk | Sleeps when idle | Secrets | Main catch |
| --- | --- | --- | --- | --- | --- |
| [Render](https://render.com/pricing), smallest paid | $7 a month + $0.25 per GB | [yes](https://render.com/docs/disks), daily snapshots kept 7 days | no | [dashboard variables](https://render.com/docs/configure-environment-variables) | costs money; short outage on each deploy |
| [Render free](https://render.com/docs/free) | $0 | no | after 15 minutes, about 1 minute to wake | same | history lost at every sleep |
| [Railway Hobby](https://docs.railway.com/reference/pricing/plans) | $5 a month including $5 of use, extra billed | yes, $0.15 per GB | only if [you turn it on](https://docs.railway.com/reference/app-sleeping) | service variables | a full month of 512 MB may go slightly over $5 |
| [Fly.io](https://docs.fly.io/about/pricing) | 512 MB $3.69 + $0.15 per GB; page says a Free plan with a card includes $5 a month | yes | can be set to (not checked) | command line | needs a Dockerfile and config file we don't have |
| [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app) | $0 | no (community forum answers; [example](https://discuss.streamlit.io/t/can-streamlit-community-cloud-recover-a-lost-local-sqlite-file-after-a-reboot-redeploy/121770)) | after 12 hours, visitor clicks to wake | [pasted in settings](https://docs.streamlit.io/develop/concepts/connections/secrets-management) | history can vanish; needs its own branch, see below |
| [Vercel, free plan](https://vercel.com/docs/functions/limitations) (checked 27 December 2026) | $0 | [no](https://vercel.com/docs/functions/runtimes/container) | after 5 minutes without traffic | dashboard variables | a connection is cut after 5 minutes, and saved runs took up to 7; it may start several copies, and we need exactly one. Its always-on option, [Daemons](https://vercel.com/docs/daemons), cannot receive visitors |
| Your computer + [Cloudflare quick tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) | $0 | yes, your own | your computer must stay awake | your `.env` | new random address each time, no uptime promise, "testing only" |

Not checked: whether websockets work through a quick tunnel (the page doesn't say), whether Community Cloud
accepts our `localhost` setting (its branch, below, does not use it), and whether 512 MB is enough for this app (expected, not measured).
[Hugging Face Spaces](https://huggingface.co/docs/hub/spaces-overview) was left out: running code there now
needs the $9 a month plan, and its disk is wiped by default.

A tunnel also needs care: the app is still on `localhost`, so it **would not ask for a password unless
`APP_PASSWORD` is set**. Set it first.

## Recommendation

**Render, smallest paid service with a 1 GB disk: about $7.25 for the month.** It stays awake, keeps the
history and needs no new files. Delete the service after the interview. If it must be free, use Streamlit
Community Cloud and accept that history can disappear, or a tunnel during an agreed time slot.

### Steps

1. Run the tests. Push the code to a **private** GitHub repository (your decision; check that `.env` and
   `data/` are not in it).
2. In Render: New, Web Service, connect the repository and branch.
3. Build command: `pip install -r requirements.txt`
4. Start command: `streamlit run app.py --server.address 0.0.0.0 --server.port $PORT --server.headless true`
5. Instance: the $7, 512 MB one. Keep one instance.
6. Variables: `TAVILY_API_KEY`, `GEMINI_API_KEY`, `APP_PASSWORD` (long and random),
   `PYTHON_VERSION=3.11.7` ([why](https://render.com/docs/python-version)), `RUNS_DB=/var/data/runs.db`,
   `CACHE_DIR=/var/data/cache`.
7. Add a disk: 1 GB, mounted at `/var/data`. Deploy.
8. Optional, to bring your history: back it up as above and [copy it to the disk](https://render.com/docs/disks)
   with `scp -s`, then restart.

## Free choice: Streamlit Community Cloud

Checked on 27 December 2026. The branch `cloud` is the same app with these differences:

- `.streamlit/config.toml`: `address = "0.0.0.0"`. With `localhost` the app may skip the password; with this it
  **refuses to start until a password is set**.
- `requirements.txt`: the exact Streamlit version we tested, so a new release can't change the app.
- `saved_runs.db`: a copy of the 10 runs saved up to 27 December 2026, with email addresses and phone numbers removed.
  The app starts from it when the online history is missing.

Steps:

1. Push the branch `cloud` to a **private** GitHub repository.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub and allow access to private repositories.
   Streamlit's permission covers all your private repositories, not only this one
   ([why](https://docs.streamlit.io/deploy/streamlit-community-cloud/status)).
3. **Create app**, then **Yup, I have an app**. Choose the repository, branch `cloud`, file `app.py`.
4. **Advanced settings**: Python **3.11**. In **Secrets**, paste these lines with your own values, and keep the quotes:

   ```
   TAVILY_API_KEY = "..."
   GEMINI_API_KEY = "..."
   APP_PASSWORD = "a long random password"
   ```

5. Save and deploy.
6. The app is private at first. In **Settings, Sharing**, make it public so the interviewer needs only the link and
   the password. Anyone can then see the password page.

What to expect: it sleeps after 12 hours without visitors, and a visitor wakes it with one click. After a restart the
history may go back to the 10 saved runs, and runs made online are lost. Delete it from the menu beside the app at share.streamlit.io.

### Check after deploying

- The link asks for the password, and a wrong one is refused.
- An old run opens (if you copied history).
- Run one prospect from start to finish (up to 7 Tavily credits and 3 careful requests).
- Restart the service: the run is still there.
- The logs show no keys. No `TEST_TODAY` variable is set.
- On the day, don't test beforehand: the daily limits are shared with your own computer (same keys), and
  Gemini's reset at midnight Pacific.

## Personal data in the history

The history holds real people's names, employers and roles, text from public pages about them (which may
include contact details), the facts and drafts, and the rep's edits and notes. The cache holds the same page
text and is never cleared by itself. Page text also goes to Tavily and Gemini; on Gemini's
[free tier](https://aistudio.google.com/docs/pricing) Google may use it to improve its products. So: use a
password, share it only with the interviewer, don't enter anything private, and delete the disk (or `data/`)
when you are done. The app has no button to delete one person.

## Changing keys

1. Create a new key in the Tavily dashboard or Google AI Studio.
2. Replace it in the host's variables (and your local `.env`) and redeploy.
3. Delete the old key.

For `APP_PASSWORD`, change the variable and restart; the restart also signs everyone out. Do this straight
away if a key or the password was shown to anyone who shouldn't have it, and after the interview.
