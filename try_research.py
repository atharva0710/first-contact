"""Check research quality on one prospect before building the rest.

python try_research.py --name "Jane Doe" --company "Acme" --role "CFO"
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from pipeline import cache
from pipeline.names import mentions, short_company
from pipeline.research import Prospect, ResearchError, research

ROOT = Path(__file__).parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Search for one prospect and show what was found.")
    for field in ("name", "company", "role"):
        parser.add_argument(f"--{field}", required=True)
    parser.add_argument("--fresh", action="store_true", help="ignore saved responses and ask again")
    options = vars(parser.parse_args())
    cache.FRESH = options.pop("fresh")
    prospect = Prospect(**options)

    load_dotenv(ROOT / ".env")
    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not api_key:
        sys.exit("TAVILY_API_KEY is empty. Paste your key into the .env file and save it.")

    try:
        found = research(prospect, api_key)
    except ResearchError as error:
        sys.exit(f"Research failed: {error}")
    pages, dropped = found.pages, found.dropped

    for page in pages:
        everything = f"{page['title']} {page['text']}"
        names = {"person": prospect.name, "company": short_company(prospect.company)}
        page["mentions"] = [label for label, name in names.items() if mentions(name, everything)]
        print(f"\n{page['title']}")
        print(f"  {page['url']}")
        print(f"  Date: {page['published'] or 'unknown'} | Search: {', '.join(page['found_by'])}")
        if "job" in page:
            print(f"  Job advert: {page['job']['status'].upper()}, {page['job']['reason']}")
        print(f"  Mentions: {' and '.join(page['mentions']) or 'NEITHER person nor company'}")
        print(f"  {' '.join(page['text'].split())[:300]}")

    print(f"\nDropped {len(dropped)} pages:")
    for page in dropped:
        print(f"  {page['title'][:80]} ({page['dropped']})")

    for name, problem in found.failed.items():
        print(f"\nWARNING: the {name} search failed, so results are incomplete. {problem}")

    print(f"\n{len(pages)} pages kept")
    print(f"  mention the person:  {sum('person' in p['mentions'] for p in pages)}")
    print(f"  mention the company: {sum('company' in p['mentions'] for p in pages)}")
    print(f"  have a date:         {sum(bool(p['published']) for p in pages)}")

    slug = re.sub(r"[^a-z0-9]+", "-", f"{prospect.name} {prospect.company}".lower()).strip("-")
    path = ROOT / "data" / "research" / f"{slug}-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"prospect": vars(prospect), **vars(found)}
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False))
    print(f"\nResponses: {dict(cache.counts)}")
    print(f"Saved to {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
