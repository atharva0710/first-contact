"""Pieces shared by the three screens."""

import re
import time
from collections.abc import Callable
from datetime import datetime

import streamlit as st

from pipeline import clock, runner, sources, store, timing
from pipeline.ai import CAREFUL_MODELS, FAST_MODELS, WHY_SKIPPED
from pipeline.judge import cautions, date_basis, level, written_date

STATUS = {  # label, colour, icon
    "running": ("Running", "blue", "progress_activity"),
    "needs_you": ("Needs your decision", "orange", "help"),
    "ready": ("Ready to review", "green", "mark_email_read"),
    "low_confidence": ("Low confidence", "orange", "info"),
    "needs_attention": ("Has problems", "red", "report"),
    "approved": ("Approved", "green", "check_circle"),
    "rejected": ("Rejected", "gray", "cancel"),
    "failed": ("Failed", "red", "error"),
    "interrupted": ("Interrupted", "orange", "pause_circle"),
}
LEVELS = {
    "hook": ("Used automatically", "green", "Strong enough for the email to use on its own"),
    "choose": ("Your choice, with care", "orange", "Used only if you pick it, so read the caution first"),
    "avoid": ("Never used", "red", "Shown only so you know about it"),
}
OTHER_HOOKS = 3  # how many other facts Review shows before "All facts"
BAD_NEWS_SHOWN = 3
RATINGS = {"source": "Strength of source"}  # other ratings are labelled with their own name


def esc(text) -> str:
    """Show text from the web exactly as written, never as formatting, links or formulas."""
    return re.sub(r"([\\`*_{}\[\]()#+\-!|<>$~:])", r"\\\1", " ".join(str(text).split()))


def link(url: str | None, label: str) -> str:
    if not re.match(r"https?://", url or ""):
        return esc(label)
    safe = url.replace("(", "%28").replace(")", "%29").replace(" ", "%20").replace("<", "%3C").replace(">", "%3E")
    return f"[{esc(label)}]({safe})"


def site(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).split("/")[0]


def when(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%-d %b %Y, %H:%M")


def day(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%-d %b %Y")
    except (TypeError, ValueError):
        return iso or "no date"


def source_label(item: dict, company: str) -> str:
    """What kind of source a fact or page comes from. Old runs didn't save it, so work it out."""
    return sources.LABELS[item.get("source_type") or sources.source_type(item["url"], company)]


def fact_date(fact: dict) -> str:
    """When it happened, or plainly that we don't know."""
    basis = date_basis(fact)
    if basis == "event":
        text = f"Happened {written_date(fact['event_date'])}"
    elif basis == "published":
        year = fact.get("event_date") or ""
        known = f"Happened in {year}, exact date unknown" if year == str(clock.today().year) else "Event date unknown"
        text = f"{known}, article from {day(fact['published'])}"
    else:
        text = "No date"
    return f"{text}. {fact['date_note']}" if fact.get("date_note") else text


def status_of(run: dict) -> str:
    return "interrupted" if runner.was_interrupted(run) else run["status"]


def badge(run: dict) -> None:
    label, colour, icon = STATUS[status_of(run)]
    st.badge(label, color=colour, icon=f":material/{icon}:")


def model_name(model: str) -> str:
    return model.replace("-", " ").title()


def backups_in(saved: dict) -> list[str]:
    """The backup models that did this step. The fast model is a backup only if other models were passed over."""
    return [m for m in saved["models"] if m in CAREFUL_MODELS[1:]
            and (m not in FAST_MODELS or saved["output"].get("skipped_models"))]


def show_model_notes(run: dict) -> None:
    """Which steps the fast model or a backup model did, and why."""
    fast = [runner.STEPS[step] for step in ("identify", "extract", "judge")
            if any(m in FAST_MODELS for m in run["steps"].get(step, {}).get("models", []))]
    if fast:
        as_backup = any(m in FAST_MODELS for saved in run["steps"].values() for m in backups_in(saved))
        title = "The last backup was used." if as_backup else "Prototype run."
        st.warning(f"**{title}** {model_name(FAST_MODELS[0])} did these careful steps: {', '.join(fast)}. "
                   "It makes more mistakes there, so check every fact before you use this draft.", icon=":material/science:")
    lines, used = [], []
    for step, title in runner.STEPS.items():
        saved = run["steps"].get(step)
        backups = backups_in(saved) if saved else []
        if not backups:
            continue
        used += backups
        names = " and ".join(model_name(m) for m in backups)
        skipped = saved["output"].get("skipped_models", [])
        if skipped:
            why = ", and ".join(f"{model_name(x['model'])} {WHY_SKIPPED[x['why']]}" for x in skipped)
            lines.append(f"- {title}: {why}, so {names} did this step.")
        else:  # runs saved before the reason was kept
            lines.append(f"- {title}: {names} did this step. The reason was not recorded.")
    if lines:
        names = " and ".join(model_name(m) for m in dict.fromkeys(used))
        with st.expander(f"{names} did part of this run, so check the evidence closely", icon=":material/swap_horiz:"):
            st.markdown("We haven't compared the models' results.\n\n" + "\n".join(lines))


def show_second_check(result: dict | None) -> None:
    """A warning only. It says nothing when it found nothing, so nobody reads silence as approval."""
    if not result:  # runs saved before there was a second check
        return
    if result.get("failed"):
        st.caption(f"The second check did not run: {esc(result['failed'])}. The other checks did.")
    elif result["worried"]:
        st.warning("**Look closer.** A second check was worried about:\n" + "".join(f"\n- {esc(w)}" for w in result["worried"])
                   + "\n\nIt can't say why, and it is sometimes wrong. You decide.", icon=":material/search:")


def hook_in_use(run: dict) -> dict | None:
    """The fact the draft is really about. Before there is a draft, the judge's best hook."""
    judged = run["steps"].get("judge", {}).get("output")
    if not judged:
        return None
    draft = run["steps"].get("draft", {}).get("output", {})
    wanted = draft.get("hook", judged["best_hook"])
    return next((f for f in judged["facts"] if f["id"] == wanted), None)


def show_fit_warnings(judged: dict) -> None:
    for warning in judged.get("fit_warnings", []):
        st.warning(esc(warning["text"]), icon=":material/person_alert:")


def show_timing(run: dict, runs: list[dict]) -> None:
    """One warning box about whether to write now. Nothing is shown when nothing applies."""
    parts = []
    if news := timing.bad_news(run["steps"].get("judge", {}).get("output", {}).get("facts", [])):
        lines = ["- **Recent bad news.** The research found this, and the draft was written without using it. "
                 "Think about waiting or skipping them."]
        for fact in news[:BAD_NEWS_SHOWN]:
            lines.append(f"  - {esc(fact['statement'])}  \n    {esc(fact_date(fact).rstrip('.'))}. "
                         f"Source: {link(fact['url'], site(fact['url']))}")
        if len(news) > BAD_NEWS_SHOWN:
            lines.append(f"  - And {len(news) - BAD_NEWS_SHOWN} more.")
        parts.append("\n".join(lines))
    others = timing.same_prospect(runs, run["name"], run["company"], besides=run["id"])
    if approved := next((other for other in others if other["status"] == "approved"), None):
        date = f" on {day(approved['decided_at'])}" if approved["decided_at"] else ""
        parts.append(f"- **Already approved.** An email to them was approved{date}, in run {approved['id']}. "
                     "Writing again may look like a mistake.")
    if (age := timing.days_old(run)) > timing.STALE_DAYS:
        hook = hook_in_use(run)
        dated = f" Hook date: {esc(fact_date(hook).rstrip('.'))}." if hook else ""
        parts.append(f"- **Old research.** This research is {age} days old. News may have changed and they may have "
                     f"changed jobs, so start a new run before using it.{dated}")
    if parts:
        st.warning("**Is now a good time to write?**\n\n" + "\n".join(parts), icon=":material/schedule:")


# --- What each step found -------------------------------------------------------------------------

def step_summary(step: str, out: dict) -> str:
    if step == "research":
        text = f"{len(out['pages'])} pages kept, {len(out['dropped'])} dropped"
        if full := sum(bool(page.get("read_in_full")) for page in out["pages"]):
            text += f", {full} read in full"
        if roles := sum((page.get("job") or {}).get("status") == "open" for page in out["pages"]):
            text += f", {roles} open finance role{'s' if roles > 1 else ''}"
        if searches := [name for name in out["failed"] if name not in ("full_text", "job_board")]:
            text += f", {len(searches)} of 6 searches failed"
        if "job_board" in out["failed"]:
            text += ", job board could not be read"
        return text + (", full pages could not be read" if "full_text" in out["failed"] else "")
    if step == "identify":
        return out["message"]
    if step == "extract":
        return f"{len(out['facts'])} facts with checked quotes, {len(out['rejected'])} rejected"
    if step == "judge":
        hook = next((f for f in out["facts"] if f["id"] == out["best_hook"]), None)
        text = f"Best hook scored {hook['score']}" if hook else "No fact could be used automatically"
        return text + (", with a fit warning" if out.get("fit_warnings") else "")
    tries = len(out["attempts"])
    if out["problems"]:
        left = len(out["problems"])
        return f"{left} problem{'s' if left > 1 else ''} left after {tries} drafts"
    return "Passed every check" + (" after one rewrite" if tries > 1 else "")


def with_known_names(out: dict, run: dict) -> dict:
    """Label the pages again with the company's other names, which were learned after the research."""
    names = run["steps"].get("identify", {}).get("output", {}).get("other_names", [])
    return {**out, **{part: [{**page, "source_type": sources.source_type(page["url"], run["company"], names,
                                                                        title=page.get("title", ""))}
                             for page in out[part]] for part in ("pages", "dropped")}}


def show_research(out: dict, company: str) -> None:
    for name, problem in out["failed"].items():
        if name == "full_text":
            st.warning(f"Reading whole pages failed, so only extracts were used. {esc(problem)}")
        elif name == "job_board":
            st.warning(f"The job board could not be read, so open roles may be missing. {esc(problem)}")
        else:
            st.warning(f"The {name.replace('_', ' ')} search failed, so results are incomplete. {esc(problem)}")
    adverts = [p for p in out["pages"] if p.get("job")]
    if adverts:
        st.markdown("**Job adverts, checked one by one**")
        for page in adverts:
            job = page["job"]
            st.markdown(f"- {job['status'].capitalize()}: {link(page['url'], page['title'])} :gray[({source_label(page, company)})], {esc(job['reason'])}")
    kept, dropped = st.columns(2)
    with kept:
        st.markdown("**Kept**")
        for page in out["pages"]:
            full = ", read in full" if page.get("read_in_full") else ""
            st.markdown(f"- {link(page['url'], page['title'][:90])}  \n  :gray[{source_label(page, company)}{full}]")
    with dropped:
        st.markdown("**Dropped, and why**")
        for page in out["dropped"]:
            st.markdown(f"- {link(page['url'], page['title'][:90])}  \n  :gray[{source_label(page, company)}]. {esc(page['dropped'])}")


def show_identify(out: dict, company: str) -> None:
    for x in out["people"]:
        st.markdown(f"{esc(x['description'])}  \n> {esc(x['quote'])}\n\n{link(x['url'], site(x['url']))}, {source_label(x, company)}")
    if out["other_names"]:
        st.markdown("**Also known as:** " + ", ".join(esc(n["name"]) for n in out["other_names"]))


def show_extract(out: dict, company: str) -> None:
    if out["recovered"]:
        st.markdown("**Pages brought back** after learning the company's other names")
        for title in out["recovered"]:
            st.markdown(f"- {esc(title)}")
    for fact in out["facts"]:
        st.markdown(f"- {esc(fact['statement'])} {link(fact['url'], site(fact['url']))} :gray[({source_label(fact, company)})]")
    if out["rejected"]:
        st.markdown("**Rejected by our checks**")
        for fact in out["rejected"]:
            st.markdown(f"- {esc(fact['statement'])}  \n  {esc(fact['rejected'])}")


def show_other_hooks(facts: list[dict], in_use: int | None, use_hook: Callable, busy: bool = False) -> None:
    """The next best facts the rep could use instead, one line each. Facts are already sorted best first."""
    others = [f for f in facts if level(f) != "avoid" and f["id"] != in_use][:OTHER_HOOKS]
    if not others:
        st.caption("There is no other fact the email could use.")
    for fact in others:
        words, action = st.columns([5, 1], vertical_alignment="center")
        with words:
            st.markdown(esc(fact["statement"]))
            if level(fact) == "choose" and cautions(fact):
                st.caption(":material/warning: " + esc(". ".join(c.rstrip(".") for c in cautions(fact))))
        action.button("Use this hook", key=f"other{fact['id']}", on_click=use_hook, args=(fact["id"],),
                      disabled=busy, width="stretch")


def show_judge(out: dict, company: str, in_use: int | None = None, use_hook: Callable | None = None,
               busy: bool = False) -> None:
    """The judged facts. in_use marks the draft's hook; use_hook adds a button to switch to another."""
    for column, use in zip(st.columns(3), LEVELS):
        label, colour, meaning = LEVELS[use]
        facts = [f for f in out["facts"] if level(f) == use]
        with column:
            st.badge(f"{label}, {len(facts)}", color=colour)
            st.caption(meaning)
            for fact in facts:
                if fact["id"] == in_use:
                    st.badge("Used in this draft", color="blue", icon=":material/mail:")
                with st.expander(f"**{fact['score']}** {esc(fact['statement'])}"):
                    st.markdown(esc(fact["reason"]))
                    if use == "avoid" and cautions(fact):
                        st.markdown("Why it is never used: " + esc(" ".join(cautions(fact))))
                    for name, rating in fact["ratings"].items():
                        label = RATINGS.get(name, name.replace("_", " ").capitalize())
                        st.progress(rating / 5, f"{label}, {rating} of 5")
                    st.markdown(f"> {esc(fact['quote'])}\n\n{link(fact['url'], site(fact['url']))}, "
                                f"{source_label(fact, company)}  \n{esc(fact_date(fact))}")
                if use == "choose":
                    for caution in cautions(fact):
                        st.markdown(f":orange[:material/warning:] {esc(caution)}")
                if use_hook and use != "avoid" and fact["id"] != in_use:
                    st.button("Use this hook", key=f"hook{fact['id']}", on_click=use_hook, args=(fact["id"],),
                              disabled=busy)


def show_picture(picture: dict) -> None:
    known, guessed = st.columns(2)
    with known:
        st.markdown("**What the sources say**")
        for s in picture.get("happening", []):
            st.markdown(f"- {esc(s['text'])}")
    with guessed:
        st.markdown("**What we're guessing**")
        for s in picture.get("pressure", []) + picture.get("why_this_person", []):
            st.markdown(f"- {esc(s['text'])}")
    for s in picture.get("removed", []):
        st.caption(f"Removed, {esc(s['removed'])}: {esc(s['text'])}")


def show_draft(out: dict, company: str) -> None:
    for number, attempt in enumerate(out["attempts"], start=1):
        st.markdown(f"**Draft {number}: {esc(attempt['subject'])}**")
        st.markdown("\n\n".join(esc(p) for p in attempt["body"].split("\n\n")))
        for problem in attempt["problems"]:
            st.markdown(f"- :red[Problem:] {esc(problem)}")
        if not attempt["problems"]:
            st.markdown(":green[No problems found.]")


SHOW = {"research": show_research, "identify": show_identify, "extract": show_extract, "draft": show_draft}


def show_steps(run: dict, reveal: int | None = None) -> None:
    """The five steps with their results. reveal limits how many are shown, for a replay."""
    if reveal is None:
        show_model_notes(run)
    next_step = next((step for step in runner.STEPS if step not in run["steps"]), None)
    working = runner.active() if runner.active().get("run_id") == run["id"] else {}
    for index, (step, title) in enumerate(runner.STEPS.items()):
        saved = run["steps"].get(step)
        replaying = reveal is not None and index >= reveal
        if saved and not replaying:
            out = saved["output"]
            paused = step == "identify" and out["status"] != "confirmed"
            details = [f"{saved['seconds']:.0f}s"] if saved["seconds"] and not saved["reused"] else []
            details += [model_name(m) + (" as backup" if m in backups_in(saved) else "") for m in saved["models"]]
            took = f" ({', '.join(details)})" if details else ""
            icon = ":material/help:" if paused else ":material/check:"
            with st.expander(f"**{title}**{took}: {esc(step_summary(step, out))}", icon=icon):
                if saved["reused"]:
                    st.caption("Used saved responses, so no new requests were made.")
                if step == "judge":
                    show_fit_warnings(out)
                    drafted = run["steps"].get("draft", {}).get("output", {}) if reveal is None else {}
                    show_judge(out, run["company"], drafted.get("hook"))
                    show_picture(out["picture"])
                else:
                    if step == "research":
                        out = with_known_names(out, run)
                    SHOW[step](out, run["company"])
        elif (replaying and index == reveal) or working.get("step") == step:
            seconds = "" if replaying else f", {time.time() - working['since']:.0f}s"
            st.status(f"**{title}**: working{seconds}", state="running")
        elif run["status"] == "failed" and step == next_step:
            st.markdown(f":red[:material/error: {title}: stopped here]")
        else:
            st.markdown(f":gray[:material/radio_button_unchecked: {title}]")


# --- Decisions that pause a run -------------------------------------------------------------------

def carry_on(run_id: int) -> None:
    if not runner.resume(run_id):
        st.session_state.notice = "Another run is in progress. Try again when it finishes."
        return
    st.session_state.run_id = run_id
    st.session_state.pop("replay", None)


def choose(run_id: int, choice: dict) -> None:
    store.update(run_id, choice=choice)
    carry_on(run_id)


def follow_to_new_job(run: dict, x: dict) -> None:
    new_id = runner.start(run["name"], x["current_company"], x["current_role"] or run["role"])
    if new_id is None:
        st.session_state.notice = "Another run is in progress. Try again when it finishes."
        return
    store.update(run["id"], status="rejected", decided_at=store.now(), note=f"Followed to {x['current_company']}")
    st.session_state.run_id = new_id


def show_next_action(run: dict) -> None:
    """What the rep can do when a run has paused or stopped."""
    status, key = status_of(run), f"run{run['id']}"
    if status == "failed":
        st.error(f"Stopped: {esc(run['error'])}")
        st.button("Continue from this step", key=f"{key}retry", type="primary", on_click=carry_on, args=(run["id"],))
    elif status == "interrupted":
        st.warning("The app closed during this run. Finished steps are saved.")
        st.button("Continue run", key=f"{key}cont", type="primary", on_click=carry_on, args=(run["id"],))
    elif status == "needs_you":
        identity = run["steps"]["identify"]["output"]
        with st.container(border=True):
            st.subheader(esc(identity["message"]))
            if identity["status"] == "changed_job":
                x = next(x for x in identity["people"] if x["relation"] == "former")
                st.markdown(f"> {esc(x['quote'])}\n\n{link(x['url'], site(x['url']))}, {source_label(x, run['company'])}")
                if x["current_company"]:
                    st.button(f"Research them at {x['current_company']}", key=f"{key}move", type="primary",
                              on_click=follow_to_new_job, args=(run, x))
            else:
                for index, x in enumerate(identity["people"]):
                    st.markdown(f"{esc(x['description'])} {link(x['url'], site(x['url']))}, {source_label(x, run['company'])}")
                    st.button("This is the person", key=f"{key}p{index}", on_click=choose, args=(run["id"], {"person": index}))
                st.markdown("You can also continue without facts about the person, using company news only.")
                st.button("Use company facts only", key=f"{key}company", on_click=choose,
                          args=(run["id"], {"company_only": True}))


def show_notice() -> None:
    if notice := st.session_state.pop("notice", None):
        st.toast(notice)
