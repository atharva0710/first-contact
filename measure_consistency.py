"""Repeat the AI steps of one saved run and report how much the answers change.

python measure_consistency.py 1 --times 3            repeats the judge step (1 careful request each)
python measure_consistency.py 1 --times 3 --extract  repeats extract and judge (2 careful requests each)

Every repeat has its own folder of saved answers under data/consistency/, so the app's saved answers
are not touched. If it stops (a crash or a daily limit), run the same command again: finished repeats
are read from disk. Delete the folder to start over.
"""

import argparse
import copy
import os
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).parent
if __name__ == "__main__":
    load_dotenv(ROOT / ".env")  # before the imports below, which read RUNS_DB and CACHE_DIR

from pipeline import ai, cache, clock, runner, store
from pipeline.ai import AIError
from pipeline.judge import level
from pipeline.names import simplify

OUTPUT = ROOT / "data" / "consistency"


def same_id(a: dict, b: dict) -> bool:
    """When only judge is repeated, the facts are the saved ones, so their ids match."""
    return a["id"] == b["id"]


def same_evidence(a: dict, b: dict) -> bool:
    """When extract is repeated: same page, and half of the shorter quote's words are in the other."""
    first, second = set(simplify(a["quote"]).split()), set(simplify(b["quote"]).split())
    return a["url"] == b["url"] and 2 * len(first & second) >= min(len(first), len(second)) > 0


def compare(results: list[dict], same=same_id) -> dict:
    """Line up the facts of several judge results and count what changed."""
    facts, hooks = [], []
    for number, result in enumerate(results):
        hook = None  # which row was the hook this time
        for fact in result["facts"]:
            row = next((i for i, x in enumerate(facts) if x["uses"][number] is None and same(x["fact"], fact)), None)
            if row is None:
                row = len(facts)
                facts.append({"fact": fact, "uses": [None] * len(results), "scores": []})
            facts[row]["uses"][number] = level(fact)
            facts[row]["scores"].append(fact["score"])
            if fact["id"] == result["best_hook"]:
                hook = row
        hooks.append(hook)
    everywhere = [x for x in facts if None not in x["uses"]]
    top, times = Counter(hooks).most_common(1)[0]
    return {
        "repeats": len(results),
        "facts": facts,
        "found_in_all": len(everywhere),
        "never_changed": sum(len(set(x["uses"])) == 1 for x in everywhere),
        "flipped": [x for x in everywhere if len(set(x["uses"])) > 1],
        "top_hook": None if top is None else facts[top]["fact"]["statement"],
        "same_hook": times,
    }


def report(found: dict) -> str:
    n = found["repeats"]
    hook = f'Same hook in {found["same_hook"]} of {n}: "{found["top_hook"]}"'
    if found["top_hook"] is None:
        hook = f"No hook at all in {found['same_hook']} of {n}."
    lines = [hook, f"Facts found in all {n} repeats: {found['found_in_all']} of {len(found['facts'])}."]
    if found["found_in_all"]:
        share = round(100 * found["never_changed"] / found["found_in_all"])
        lines.append(f"Of those, {found['never_changed']} ({share}%) always had the same use.")
    for x in found["flipped"]:
        changes = ", ".join(f"{use} {count} time(s)" for use, count in Counter(x["uses"]).items())
        lines.append(f"Changed: {x['fact']['statement'][:90]} ({changes})")
    lines += ["", "H hook, C choose with care, A avoid, - not found", f"{'Uses':<{max(n, 6)}}  {'Score':<7}  Fact"]
    for x in found["facts"]:
        uses = "".join(use[0].upper() if use else "-" for use in x["uses"])
        low, high = min(x["scores"]), max(x["scores"])
        score = str(low) if low == high else f"{low}-{high}"
        lines.append(f"{uses:<{max(n, 6)}}  {score:<7}  {x['fact']['statement'][:80]}")
    return "\n".join(lines)


def repeat(run: dict, with_extract: bool) -> dict:
    """One repeat, using the same code as the app. Returns the judge output."""
    run = copy.deepcopy(run)  # the extract step adds pages to the research it is given
    if with_extract:
        run["steps"]["extract"] = {"output": runner.do_step("extract", run)}
    return runner.do_step("judge", run)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Repeat a saved run's AI steps and compare the answers.")
    parser.add_argument("run", type=int, help="the run's number in the history")
    parser.add_argument("--times", type=int, default=3, help="how many repeats (default 3)")
    parser.add_argument("--extract", action="store_true", help="repeat extract as well as judge")
    parser.add_argument("--model", default=ai.CAREFUL_MODELS[0], help="the one model to use (default %(default)s)")
    parser.add_argument("--yes", action="store_true", help="don't ask before sending requests")
    options = parser.parse_args(argv)
    if options.times < 2:
        parser.error("--times must be at least 2, or there is nothing to compare")
    run = store.get(options.run)
    needed = ("research", "identify") if options.extract else ("identify", "extract")
    if run is None or any(step not in run["steps"] for step in needed):
        parser.error(f"run {options.run} does not exist, or has not got as far as this needs")

    folder = OUTPUT / str(options.run) / options.model / ("extract" if options.extract else "judge")
    date_file = folder / "date.txt"
    # Every repeat must score against the same date, also when you carry on another day.
    day = os.getenv("TEST_TODAY", "").strip() or (date_file.read_text() if date_file.exists() else "")
    day = day or clock.today().isoformat()
    requests_each = 2 if options.extract else 1
    saved = len(list(folder.glob("*/gemini/*.json")))
    print(
        f"Run {options.run}: {run['name']}, {run['company']}. Model {options.model}, scoring date {day}.\n"
        f"Up to {options.times * requests_each} careful requests ({requests_each} per repeat), plus any retries. "
        f"Answers already saved and reused if unchanged: {saved}."
    )
    if not options.yes and input("Send them? [y/N] ").strip().lower() != "y":
        print("Nothing sent.")
        return

    folder.mkdir(parents=True, exist_ok=True)
    date_file.write_text(day)
    before = cache.ROOT, ai.CAREFUL_MODELS, os.environ.get("TEST_TODAY")
    os.environ["TEST_TODAY"] = day  # also means saved answers never expire
    ai.CAREFUL_MODELS = (options.model,)  # one model only, never a backup
    os.environ["PROTOTYPE_MODE"] = "off"  # it would replace the model being measured
    results = []
    try:
        for number in range(1, options.times + 1):
            cache.ROOT = folder / str(number)
            results.append(repeat(run, options.extract))
            print(f"Repeat {number} done.")
    except AIError as error:
        print(f"Stopped after {len(results)} of {options.times} repeats: {error}")
        print("Run the same command later to carry on.")
    finally:
        cache.ROOT, ai.CAREFUL_MODELS = before[:2]
        if before[2] is None:
            del os.environ["TEST_TODAY"]
        else:
            os.environ["TEST_TODAY"] = before[2]
    if len(results) < 2:
        print("Not enough repeats to compare yet.")
        return
    print("\n" + report(compare(results, same_evidence if options.extract else same_id)))


if __name__ == "__main__":
    main()
