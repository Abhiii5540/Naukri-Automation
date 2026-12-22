"""Use each listing's posting time, independent of the recruitment event date."""
import re
from datetime import datetime, timedelta, timezone


_IST = timezone(timedelta(hours=5, minutes=30))
_DEFAULT_HOURS = 72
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


def _normalize(label: str) -> str:
    if not isinstance(label, str) or not label or len(label) > 120:
        return ""
    text = " ".join(label.casefold().split())
    return re.sub(r"^(?:job )?(?:posted|published)\b(?: (?:on|at))?\s*(?::\s*|- )?", "", text)


def posting_age(label: str, as_of: datetime) -> float | None:
    """Seconds according to the displayed day/hour or timestamp. Unknown is never fresh."""
    text = _normalize(label)
    try:
        local = as_of.astimezone(_IST) if as_of.tzinfo else as_of.replace(tzinfo=_IST)
        age = _age_seconds(text, local)
    except (ValueError, OverflowError):
        return None
    return age if age is not None and age >= 0 else None


def freshness(label: str, as_of: datetime, preferred_age_hours: int = _DEFAULT_HOURS) -> int:
    """Higher ranks mean newer postings in the preferred window."""
    age = posting_age(label, as_of)
    window = preferred_age_hours * 3600
    return window + 1 - int(age) if age is not None and age <= window else 0


def age_band(label: str, as_of: datetime, filters: dict) -> str:
    """Use rounded day labels as displayed. Week and '+' labels are only lower bounds."""
    if "max_age_days" not in filters:
        return "fresh"
    age = posting_age(label, as_of)
    limit = filters["max_age_days"] * 86400
    if age is None:
        coarse = re.fullmatch(
            r"(?:(\d{1,6})\+?|an?)\s*(hours?|hrs?|h|days?|d|weeks?|wks?|w|months?|mos?|years?|yrs?)"
            r"(?:\s+ago)?", _normalize(label))
        if coarse:
            scale = {"h": 3600, "d": 86400, "w": 604800, "m": 28 * 86400, "y": 365 * 86400}
            minimum = int(coarse[1] or "1") * scale[coarse[2][0]]
            if minimum > limit:
                return "expired"
        return "unknown"
    if age > limit:
        return "expired"
    # The hard cutoff above always wins, including when a shorter limit is set
    # without a preferred window. Older configurations have no age cutoff.
    preferred = filters.get("preferred_age_hours", _DEFAULT_HOURS) * 3600
    return "fresh" if age <= preferred else "fallback"


def posting_band(card_label: str, detail_label: str, as_of: datetime, filters: dict) -> str:
    """Use the older confirmed tier. A more precise day label can resolve a coarse card."""
    card = age_band(card_label, as_of, filters)
    detail = age_band(detail_label or card_label, as_of, filters)
    if "expired" in (card, detail):
        return "expired"
    if detail == "unknown":
        return "unknown"
    if card == "fallback":
        return "fallback"
    return detail
