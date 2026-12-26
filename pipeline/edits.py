"""What the rep changed in a draft before deciding, counted word by word."""

from difflib import SequenceMatcher

PLACEHOLDER = "[Your name]"


def compare(draft_subject: str, draft_email: str, final_subject: str, final_email: str) -> dict:
    """Return what was added and removed. Filling in [Your name] doesn't count."""
    draft_email, final_email = draft_email.rstrip(), final_email.rstrip()
    if draft_email.endswith(PLACEHOLDER):
        draft_email = draft_email.removesuffix(PLACEHOLDER)
        rest, _, last = final_email.rpartition("\n")
        # A short last line that wasn't in the draft, and has no number or full stop, is the name.
        is_name = (len(last.split()) <= 4 and not any(c.isdigit() or c in ".?!" for c in last)
                   and last.strip() not in draft_email.splitlines())
        if is_name or last.strip() == PLACEHOLDER:
            final_email = rest
    added, removed = [], []
    for before, after in ((draft_subject, final_subject), (draft_email, final_email)):
        old, new = before.split(), after.split()
        for tag, i1, i2, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
            if tag != "equal":
                removed += [" ".join(old[i1:i2])] if i2 > i1 else []
                added += [" ".join(new[j1:j2])] if j2 > j1 else []
    return {
        "changed": bool(added or removed),
        "words_added": sum(len(text.split()) for text in added),
        "words_removed": sum(len(text.split()) for text in removed),
        "added": added,
        "removed": removed,
    }
