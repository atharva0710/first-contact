"""Check whether a job advert is still open, because search results never say.

"unknown" is a normal answer: many careers sites block automated visits, and we
don't try to get around that. A draft must not claim a company "is hiring"
unless the status is "open".
"""

import re
from datetime import date, timedelta
from urllib.parse import urlsplit

import requests

RECENT = timedelta(days=60)


def _date_field(html: str, field: str) -> date | None:
    """Read a date from the structured data that job sites publish for search engines."""
    match = re.search(rf'"{field}"\s*:\s*"(\d{{4}}-\d{{2}}-\d{{2}})', html)
    try:
        return date.fromisoformat(match.group(1)) if match else None
    except ValueError:
        return None


def check_job(url: str, today: date | None = None) -> dict:
    today = today or date.today()

    def result(status: str, reason: str, posted: date | None = None) -> dict:
        return {"status": status, "reason": reason, "posted": posted.isoformat() if posted else None}

    try:
        response = requests.get(url, timeout=15)
    except requests.RequestException as error:
        return result("unknown", f"page could not be opened ({type(error).__name__})")
    if response.status_code in (404, 410):
        return result("closed", "the advert has been removed")
    if not response.ok:
        return result("unknown", f"the site refused the check ({response.status_code})")

    # Closed adverts often redirect up to the general vacancies page.
    before, after = urlsplit(url), urlsplit(response.url)
    parent = after.path.rstrip("/") + "/"
    if before.netloc == after.netloc and before.path.rstrip("/").startswith(parent):
        return result("closed", "the link now goes to the general jobs page")

    posted = _date_field(response.text, "datePosted")
    expires = _date_field(response.text, "validThrough")
    if expires and expires < today:
        return result("closed", f"the advert expired on {expires}", posted)
    if posted and today - posted <= RECENT:
        return result("open", f"posted on {posted}", posted)
    if posted:
        return result("unknown", f"posted on {posted}, too long ago to assume it is open", posted)
    return result("unknown", "the page gives no posting date")
