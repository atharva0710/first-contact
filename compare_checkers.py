"""Does a second checker catch mistakes the others miss? Uses the labelled emails in experiments/.

python compare_checkers.py cut_off   # chooses the cut-off on one half: 1 Decisions request per email
python compare_checkers.py final     # compares the checkers on the other half, with that cut-off
Finished emails are saved, so running a command again only asks for what is missing.
"""

import argparse
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv

from pipeline import cache, runner, store
from pipeline.draft import Email, check, claim_for, rule_problems
from pipeline.judge import load_seller
from pipeline.second_check import QUESTIONS, second_check, worries

ROOT = Path(__file__).parent
EMAILS = ROOT / "experiments" / "second_check_emails.json"
OUTPUT = ROOT / "data" / "second_check"
CUT_OFFS = [n / 20 for n in range(1, 20)]  # 0.05 to 0.95
MOST_FALSE_ALARMS = 1  # of the 10 good emails, when choosing the cut-off
ASK_TWICE = ("B-real-4", "B-good-1", "B-good-8", "B-bad-6", "B-bad-11")  # picked before seeing any answer


def right_reason(found: list[str], labels: list[str]) -> bool:
    """Did it name the real problem? A guess stated as fact is also unsupported, so either name counts for both."""
    either = {"unsupported", "guess_as_fact"}
    wanted = set(labels) | (either if either & set(labels) else set())
    return bool(wanted & set(found))


def choose_cut_off(rows: list[dict]) -> float:
    """Catch the most mistakes with at most MOST_FALSE_ALARMS false alarms. On a tie, take the higher cut-off."""
    def false_alarms(cut_off):
        return sum(bool(worries(row["second"][0]["answers"], cut_off)) for row in rows if not row["labels"])

    def caught(cut_off):
        return sum(right_reason(worries(row["second"][0]["answers"], cut_off), row["labels"]) for row in rows)

    allowed = [c for c in CUT_OFFS if false_alarms(c) <= MOST_FALSE_ALARMS] or CUT_OFFS[-1:]
    return max(allowed, key=lambda c: (caught(c), c))


def times_to_ask(case: dict, final: bool) -> int:
    return 2 if final and case["id"] in ASK_TWICE else 1


def answered(row: dict) -> list[dict]:
    """The usable answers so far. Failures are asked again on the next run of the command."""
    return [answer for answer in row.get("second", []) if "answers" in answer]


def examine(case: dict, row: dict, with_current: bool) -> dict:
    """Run the checkers on one email, skipping anything already in row."""
    os.environ["TEST_TODAY"] = case["today"]
    run = store.get(case["run"])
    p, role = runner.prospect(run), runner.role(run)
    facts = run["steps"]["judge"]["output"]["facts"]
    hook = next((fact for fact in facts if fact["id"] == case["hook"]), None)
    claim = claim_for(hook, load_seller())
    email = Email(subject=case["subject"], body=case["body"])
    row = {"id": case["id"], "labels": case["labels"], **row}
    if with_current and "current" not in row:
        started = time.perf_counter()
        row["code"], row["code_seconds"] = rule_problems(email, hook, claim), time.perf_counter() - started
        started = time.perf_counter()
        row["current"] = check(email, role, p, hook, claim, facts)[0]  # the code rules and the AI checker
        row["current_seconds"] = time.perf_counter() - started
    row["second"] = answered(row)
    for _ in range(times_to_ask(case, with_current) - len(row["second"])):
        started = time.perf_counter()
        answer = second_check(email, p, role, hook)
        row["second"].append({**answer, "seconds": time.perf_counter() - started})
    return row


def show_cut_offs(rows: list[dict]) -> None:
    print("\ncut-off  caught (right reason)  false alarms")
    bad, good = [r for r in rows if r["labels"]], [r for r in rows if not r["labels"]]
    for c in CUT_OFFS:
        named = [(r, worries(r["second"][0]["answers"], c)) for r in rows]
        print(f"{c:.2f}     {sum(right_reason(w, r['labels']) for r, w in named)}/{len(bad)}"
              f"                   {sum(bool(w) for r, w in named if not r['labels'])}/{len(good)}")


def show_final(rows: list[dict], cut_off: float) -> None:
    for row in rows:
        row["worries"] = worries(row["second"][0].get("answers", {}), cut_off)
    checkers = {
        "code rules": lambda r: r["code"],
        "code + AI checker": lambda r: r["current"],
        "code + AI + Decisions": lambda r: r["current"] + r["worries"],
    }
    bad, good = [r for r in rows if r["labels"]], [r for r in rows if not r["labels"]]
    print(f"\nCut-off {cut_off}. {len(bad)} emails with mistakes, {len(good)} good ones.")
    for name, found in checkers.items():
        print(f"{name:<24} flagged {sum(bool(found(r)) for r in bad)}/{len(bad)}, "
              f"false alarms {sum(bool(found(r)) for r in good)}/{len(good)}")
    for title, chosen in (("ONLY Decisions flagged", [r for r in bad if r["worries"] and not r["current"]]),
                          ("False alarms Decisions ADDED", [r for r in good if r["worries"] and not r["current"]]),
                          ("Missed by all", [r for r in bad if not r["worries"] and not r["current"]])):
        print(f"\n{title}: {len(chosen)}")
        for r in chosen:
            verdict = "" if not r["labels"] or not r["worries"] else ", right reason" if right_reason(r["worries"], r["labels"]) else ", WRONG REASON"
            print(f"  {r['id']}: real problem {r['labels'] or 'none'}, Decisions said {r['worries'] or 'nothing'}{verdict}")
    print("\nWhat the current checks said (read these: a flag for the wrong reason is not a catch)")
    for r in rows:
        if r["current"]:
            print(f"  {r['id']} {r['labels'] or 'GOOD'}: {r['current']}")
    print("\nAsked twice, biggest change in any answer")
    for r in rows:
        if len(r["second"]) > 1 and all("answers" in x for x in r["second"]):
            first, again = (x["answers"] for x in r["second"][:2])
            same = worries(first, cut_off) == worries(again, cut_off)
            print(f"  {r['id']}: {max(abs(first[q] - again[q]) for q in QUESTIONS):.3f}, {'same' if same else 'DIFFERENT'} warning")
    failed = [r["id"] for r in rows if "failed" in r["second"][0]]
    print(f"\nSecond check failed on: {failed or 'none'}")
    middle = lambda values: sorted(values)[len(values) // 2]
    print(f"Typical seconds: code {middle([r['code_seconds'] for r in rows]):.3f}, code + AI "
          f"{middle([r['current_seconds'] for r in rows]):.1f}, Decisions {middle([r['second'][0]['seconds'] for r in rows]):.1f}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("half", choices=["cut_off", "final"])
    parser.add_argument("--yes", action="store_true", help="don't ask before sending requests")
    options = parser.parse_args(argv)
    final = options.half == "final"
    cases = [case for case in json.loads(EMAILS.read_text()) if case["half"] == options.half]
    OUTPUT.mkdir(parents=True, exist_ok=True)
    results, chosen = OUTPUT / f"{options.half}.json", OUTPUT / "chosen_cut_off.txt"
    if final and not chosen.exists():
        parser.error("choose the cut-off first")
    if not final and (OUTPUT / "final.json").exists():
        parser.error("the final half has been seen, so the cut-off can't be chosen again")
    rows = json.loads(results.read_text()) if results.exists() else {}
    done = {case["id"]: rows.get(case["id"], {}) for case in cases}
    second = sum(times_to_ask(case, final) - len(answered(done[case["id"]])) for case in cases)
    current = sum(final and "current" not in row for row in done.values())
    print(f"To send: {second} Decisions requests, never retried, and {current} to the current AI checker, plus its retries.")
    if second + current and not options.yes and input("Send them? [y/N] ").strip().lower() != "y":
        print("Nothing sent.")
        return
    load_dotenv(ROOT / ".env")
    before = store.DB, cache.ROOT, os.environ.get("TEST_TODAY")
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(store.DB, Path(folder) / "runs.db")  # a copy, so the real history is never opened for writing
        store.DB, cache.ROOT = Path(folder) / "runs.db", OUTPUT / "cache"
        try:
            for case in cases:
                rows[case["id"]] = examine(case, rows.get(case["id"], {}), with_current=final)
                results.write_text(json.dumps(rows, indent=1, ensure_ascii=False))
        finally:
            store.DB, cache.ROOT = before[:2]
            os.environ.pop("TEST_TODAY", None)
            if before[2] is not None:
                os.environ["TEST_TODAY"] = before[2]
    ordered = [rows[case["id"]] for case in cases]
    if final:
        show_final(ordered, float(chosen.read_text()))
        return
    if failed := [f"{r['id']}: {r['second'][0]['failed']}" for r in ordered if "failed" in r["second"][0]]:
        print("Not chosen yet, because these failed. Run it again to retry only them:", *failed, sep="\n  ")
        return
    show_cut_offs(ordered)
    chosen.write_text(str(choose_cut_off(ordered)))
    print(f"\nChosen cut-off: {chosen.read_text()}")


if __name__ == "__main__":
    main()
