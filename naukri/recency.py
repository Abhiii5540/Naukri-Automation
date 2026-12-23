"""Use each listing's posting time, independent of the recruitment event date."""
import re
from datetime import datetime, timedelta, timezone


_IST = timezone(timedelta(hours=5, minutes=30))
_DEFAULT_HOURS = 72
_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_RELATIVE = re.compile(
    r"(?:(\d{1,6})\s*|an? )(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d)(?:\s*ago)?"
)
_COARSE = re.compile(
    r"(?:(\d{1,6})\s*\+?\s*|an? )(hours?|hrs?|h|days?|d|weeks?|wks?|w|months?|mos?|years?|yrs?)"
    r"(?:\s+ago)?"
)
_MIN_HOURS = {"h": 1, "d": 24, "w": 7 * 24, "m": 28 * 24, "y": 365 * 24}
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


def _minimum_hours(label: str) -> int | None:
    """Coarse labels give a lower bound. They cannot prove a listing is fresh."""
    coarse = _COARSE.fullmatch(_normalize(label))
    if not coarse:
        return None
    count = int(coarse[1] or "1")
    return count * _MIN_HOURS[coarse[2][0]] if count else None


def posting_age_hours(card_label: str, detail_label: str, as_of: datetime) -> float | None:
    """Rank by the older available age, using lower bounds for coarse labels."""
    ages = []
    for label in (card_label, detail_label):
        seconds = posting_age(label, as_of)
        hours = seconds / 3600 if seconds is not None else _minimum_hours(label)
        if hours is not None:
            ages.append(hours)
    return max(ages, default=None)


def age_band(label: str, as_of: datetime, filters: dict) -> str:
    """A zero maximum keeps older listings eligible. Missing dates still need review."""
    if "max_age_days" not in filters:
        return "fresh"
    age = posting_age(label, as_of)
    days = filters["max_age_days"]
    if age is None:
        minimum = _minimum_hours(label)
        if minimum is not None:
            if days == 0:
                return "fallback"
            if minimum > days * 24:
                return "expired"
        return "unknown"
    if days != 0 and age > days * 86400:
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
