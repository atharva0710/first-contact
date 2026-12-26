"""Save each paid or limited response on disk the moment it arrives.

If a run crashes, running it again reuses everything that already finished. The same request always
gets the same file name, so changing a prompt, model or search automatically asks again.
Failed calls and API keys are never saved.
"""

import hashlib
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).parent.parent / "data" / "cache"
DAY = 24 * 60 * 60

FRESH = False  # True asks again even if a saved response exists, then saves the new one
counts: Counter = Counter()  # for example {"tavily reused": 5, "tavily new": 1}


def cached(kind: str, request: dict, call: Callable[[], Any], max_age: float) -> Any:
    """Return the saved response for this request, or make the call and save it."""
    name = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    path = ROOT / kind / f"{name}.json"
    if not FRESH:
        try:
            saved = json.loads(path.read_text())
            if time.time() - saved["saved_at"] < max_age:
                counts[f"{kind} reused"] += 1
                return saved["response"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # missing or damaged: ask again

    response = call()
    counts[f"{kind} new"] += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write to one side, then swap in, so a crash can't leave half a file.
    partial = path.with_name(f"{name}.{os.getpid()}.partial")
    partial.write_text(json.dumps({"saved_at": time.time(), "request": request, "response": response}))
    partial.replace(path)
    return response
