"""Rank recent Naukri postings without excluding older or undated listings."""
import re
from datetime import datetime, timedelta, timezone


_IST = timezone(timedelta(hours=5, minutes=30))
_WINDOW = 72 * 3600
_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_RELATIVE = re.compile(
    r"(?:(\d{1,6})\s*|an? )(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d)(?:\s*ago)?"
)
_ISO = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[t ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
    r"(?: ?(?:z|utc|ist|[+-]\d{2}:?[0-5]\d))?)?"
)


def _age_seconds(text: str, now: datetime) -> float | None:
    if text in {"just now", "now"}:
        return 0
    relative = _RELATIVE.fullmatch(text)
    if relative:
        count = int(relative[1] or "1")
        return count * _SECONDS[relative[2][0]]

    # Use the start of the Indian calendar day when the time is unavailable.
    if text in {"today", "yesterday"}:
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        posted = midnight - timedelta(days=int(text == "yesterday"))
    elif _ISO.fullmatch(text):
        stamp = re.sub(r" ?(?:utc|z)$", "+00:00", text)
        stamp = re.sub(r" ?ist$", "+05:30", stamp)
        stamp = re.sub(r" (?=[+-]\d{2}:?\d{2}$)", "", stamp)
        posted = datetime.fromisoformat(stamp)
    elif re.fullmatch(r"\d{1,2} [a-z]{3,9} \d{4}", text):
        posted = datetime.strptime(text, "%d %b %Y" if len(text.split()[1]) == 3 else "%d %B %Y")
    else:
        return None
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=_IST)
    return (now - posted).total_seconds()


def freshness(label: str, as_of: datetime) -> int:
    """Higher ranks mean newer postings. A zero leaves the existing order intact."""
    if not isinstance(label, str) or not label or len(label) > 120:
        return 0
    text = " ".join(label.casefold().split())
    text = re.sub(r"^(?:job )?posted\b(?: (?:on|at))?\s*(?::\s*|- )?", "", text)
    try:
        local = as_of.astimezone(_IST) if as_of.tzinfo else as_of.replace(tzinfo=_IST)
        age = _age_seconds(text, local)
    except (ValueError, OverflowError):
        return 0
    return _WINDOW + 1 - int(age) if age is not None and 0 <= age <= _WINDOW else 0
