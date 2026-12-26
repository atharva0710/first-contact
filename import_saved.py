"""Add the runs made from the command line to the app's history. Running it again refreshes them,
but leaves alone any run you have made a decision on or written a new draft for.

They are real results of this pipeline. The app marks them as imported, because no step times were kept.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from pipeline import store
from pipeline.research import Prospect, Research, recover, refilter

ROOT = Path(__file__).parent


def main() -> None:
    for path in sorted((ROOT / "data" / "facts").glob("*.json")):
        saved = json.loads(path.read_text())
        research = json.loads((ROOT / "data" / "research" / path.name).read_text())
        made = datetime.strptime(path.stem[-15:], "%Y%m%d-%H%M%S").astimezone().isoformat()
        status = saved["draft"]["status"] if "draft" in saved else "needs_you"
        try:
            run_id = store.create(**saved["prospect"], status=status, created_at=made, imported_from=path.name)
        except sqlite3.IntegrityError:
            run = next(run for run in store.every_run() if run["imported_from"] == path.name)
            redrafted = run["steps"].get("draft", {}).get("output", {}).get("earlier")
            if run["decided_at"] or run["choice"] or redrafted:
                print(f"Left as it is: {run['name']} (you have worked on it)")
                continue
            run_id = run["id"]
        prospect = Prospect(**saved["prospect"])
        found = vars(refilter(research, prospect))
        steps = {"research": json.loads(json.dumps(found)), "identify": saved["identity"]}
        if "facts" in saved:
            recovered = recover(Research(**found), prospect, saved["identity"]["other_names"])
            steps["extract"] = {"facts": saved["facts"], "rejected": saved["rejected"], "recovered": [page["title"] for page in recovered]}
            steps["judge"], steps["draft"] = saved["judged"], saved["draft"]
        for step, output in steps.items():
            store.save_step(run_id, step, output)
        print(f"Imported: {saved['prospect']['name']} ({status})")


if __name__ == "__main__":
    main()
