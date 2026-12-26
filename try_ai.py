"""Run every AI step, from identify to a checked draft, on saved research. Uses Gemini but no Tavily credits.

python try_ai.py data/research/<file>.json
"""

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from pipeline import cache
from pipeline.ai import AIError
from pipeline.draft import write
from pipeline.extract import extract
from pipeline.identify import identify
from pipeline.judge import cautions, judge, level
from pipeline.research import Prospect, recover, refilter

ROOT = Path(__file__).parent


def show(result: dict) -> None:
    picture = result["picture"]
    for title, part in (("What is happening (sourced)", "happening"),
                        ("Pressure on finance (our inference)", "pressure"),
                        ("Why this person may care (our inference)", "why_this_person")):
        print(f"\n{title}")
        for sentence in picture[part]:
            print(f"  - {sentence['text']} {sentence['based_on']}")
    for sentence in picture["removed"]:
        print(f"  REMOVED ({sentence['removed']}): {sentence['text']}")
    print(f"\nBEST HOOK: {result['best_hook'] or 'none strong enough'}")
    for fact in result["facts"]:
        print(f"\n[{level(fact).upper()} {fact['score']}] {fact['id']}. {fact['statement']}")
        print(f"    {fact['ratings']} {fact['reason']}")
        for caution in cautions(fact):
            print(f"    Caution: {caution}")
        if level(fact) == "hook":
            print(f"    Claim: {fact['claim']}")


def show_draft(draft: dict) -> None:
    for number, attempt in enumerate(draft["attempts"], start=1):
        print(f"\nDRAFT {number}: {len(attempt['problems'])} problem(s)")
        for problem in attempt["problems"]:
            print(f"  - {problem}")
        for claim in attempt["claims"]:
            print(f"    [{claim['kind']}, {'ok' if claim['supported'] else 'NOT SUPPORTED'}] {claim['excerpt']}")
        if attempt["problems"]:
            print(f"  Text: {attempt['subject']} / {attempt['body']}")
    print(f"\nSTATUS: {draft['status'].upper()}\nSource: {draft['source']}")
    print(f"\nSubject: {draft['subject']}\n\n{draft['email']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Turn saved research into a checked draft.")
    parser.add_argument("research_file", type=Path)
    parser.add_argument("--fresh", action="store_true", help="ignore saved responses and ask again")
    options = parser.parse_args()
    cache.FRESH, path = options.fresh, options.research_file
    saved = json.loads(path.read_text())
    prospect = Prospect(**saved["prospect"])
    load_dotenv(ROOT / ".env")

    found = refilter(saved, prospect)
    record = {"prospect": saved["prospect"]}
    try:
        who = record["identity"] = identify(prospect, found.pages)
        print(f"IDENTIFY: {who['status'].upper()}. {who['message']}")
        for person in who["people"]:
            print(f"  [{person['relation']}] {person['description']}\n    \"{person['quote']}\"\n    {person['url']}")
        for name in who["other_names"]:
            print(f"  Also called: {name['name']}{' (could mean something else)' if name['could_mean_other'] else ''}")

        if who["status"] == "confirmed":
            for page in recover(found, prospect, who["other_names"]):
                print(f"  Recovered page: {page['title'][:100]}")
            facts, rejected = extract(prospect, found.pages)
            record.update(facts=facts, rejected=rejected)
            print(f"\nFACTS: {len(facts)} kept, {len(rejected)} rejected, from {len(found.pages)} pages")
            current = next(x for x in who["people"] if x["relation"] == "current")
            role = current["current_role"] or prospect.role
            result = record["judged"] = judge(prospect, role, facts)
            show(result)
            draft = record["draft"] = write(prospect, role, result)
            show_draft(draft)
        else:
            print("\nStopping here: the rep has to decide what to do next.")
    except AIError as error:
        sys.exit(f"AI step failed: {error}")

    print(f"\nResponses: {dict(cache.counts)}")
    out = ROOT / "data" / "facts" / path.name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
