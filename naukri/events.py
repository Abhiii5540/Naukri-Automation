"""Calendar checks for recruitment events, independent of posting age and ranking."""
from __future__ import annotations

from datetime import date
import re

from .models import Decision, Job

_MONTH = {name: number for number, name in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
_MONTH.update({name[:3]: number for name, number in _MONTH.items()})
_MONTH["sept"] = 9
_NAMES = "|".join(_MONTH)
# A job can involve handling walk-in customers. Only recognise recruiting events.
_EVENT = re.compile(
    r"\b(?:walk[ -]*ins?(?![ -]+(?:customers?|clients?|sales|traffic|patients?|visitors?|enquiries|support)\b)"
    r"|(?:recruitment|hiring|interview|job|placement)[ -]+drive"
    r"|(?:interview|hiring drive) date|date of (?:the )?interview|interview (?:on\s|scheduled for\b))\b"
)
# Match the last endpoint of a short range like "15th–18th Dec".
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
_TO = r"\s*(?:-|to|through|until|till|and|&|,)\s*"
_WHEN = re.compile(
    rf"(?<!\w)(?:"
    rf"(?P<iso>20\d\d-\d{{1,2}}-\d{{1,2}})"
    rf"|(?P<num>\d{{1,2}}[./-]\d{{1,2}}[./-](?:20\d\d|\d\d))"
    rf"|(?:(?:{_DAY}){_TO})?(?P<day>{_DAY})[ ./-]*(?P<month>{_NAMES})"
    rf"|(?P<first>{_NAMES})[ ./-]+(?:(?:{_DAY}){_TO})?(?P<last>{_DAY})"
    rf")(?!\w)(?:[ .,/'’\-]+(?P<year>20\d\d)|['’/-](?P<short>\d\d))?(?!\w)"
)
_NOT_EVENT = re.compile(r"\b(?:posted|updated|published|last active|joined|established|founded)\b")
_UNCERTAIN = Decision("review", "Recruitment event date is unclear. Verify the walk-in or interview schedule.")


def _parse(found, today):
    if found["iso"]:
        return date(*map(int, found["iso"].split("-")))
    if found["num"]:
        d, m, y = map(int, re.split(r"[-./]", found["num"]))
        if d <= 12 and d != m:
            raise ValueError("Ambiguous numeric day and month")
        return date(2000+y if y < 100 else y, m, d)
    day = int(re.match(r"\d+", found["day"] or found["last"])[0])
    month = _MONTH[found["month"] or found["first"]]
    year = today.year
    if found["year"] or found["short"]:
        year = int(found["year"] or ("20" + found["short"]))
    elif today.month == 1 and month == 12:
        year -= 1
    elif today.month == 12 and month == 1:
        year += 1
    return date(year, month, day)


def _clean(text):
    return " ".join(re.sub(r"[‐‑‒–—−_]", "-", text.casefold()).split())


def event_decision(job: Job, today: date, card: Job | None = None) -> Decision | None:
    """Use the run's IST date. Never infer an event from a posting timestamp or URL."""
    title = _clean(job.title)
    schedule = _clean(job.event)
    dates = []
    event = bool(_EVENT.search(title) or schedule)
    descriptions = {job.description, card.description if card else ""}
    contexts = [title] if _EVENT.search(title) else []
    if schedule:
        contexts.append(schedule)
    for raw in descriptions:
        text = _clean(raw)
        for marker in _EVENT.finditer(text):
            # Restrict parsing to dates immediately around the event, not a whole JD.
            before = text[max(0, marker.start()-25):marker.start()]
            after = _NOT_EVENT.split(text[marker.end():marker.end()+96], 1)[0]
            # An unrelated "posted on" date before the marker cannot date an event.
            if not _WHEN.search(after) and not _NOT_EVENT.search(before):
                after = before + " " + after
            if marker[0].startswith("interview on") and not _WHEN.search(after):
                continue
            contexts.append(after)
            event = True
    if not event:
        return None
    for context in contexts:
        found = list(_WHEN.finditer(context))
        try:
            if found:
                dates.append(max(_parse(match, today) for match in found))
        except ValueError:
            return _UNCERTAIN
    if not dates:
        return _UNCERTAIN
    if max(dates) < today:
        return Decision("skip", f"Expired recruitment event. Last advertised date was {max(dates).isoformat()} IST.")
    if min(dates) < today:
        return _UNCERTAIN
    return None
