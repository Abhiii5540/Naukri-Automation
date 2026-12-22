"""Match explicit work locations in the applicant's chosen order."""
from __future__ import annotations

import re
from functools import lru_cache


_ALIASES = {
    "bangalore": "bengaluru", "gurgaon": "gurugram", "new delhi": "delhi",
    "bombay": "mumbai", "calcutta": "kolkata", "madras": "chennai",
    "mysuru": "mysore", "mangaluru": "mangalore", "vizag": "visakhapatnam",
    "cochin": "kochi", "trivandrum": "thiruvananthapuram", "baroda": "vadodara",
    "pondicherry": "puducherry", "hubli": "hubballi", "belgaum": "belagavi",
}
_REMOTE = re.compile(
    r"(?:india )?(?:(?:fully|100%|permanent(?:ly)?|full time) )?"
    r"(?:remote(?: work)?|wfh|work from home|work from anywhere in india)"
    r"(?: (?:from |in )?(?:anywhere (?:in )?)?(?:pan ?)?india(?: only)?)?"
)
_MODE = r"(?:hybrid|on[ -]?site|work from office|wfo)"
_STATE = re.compile(
    r"(?:andhra pradesh|arunachal pradesh|assam|bihar|chhattisgarh|goa|gujarat|haryana|"
    r"himachal pradesh|jharkhand|karnataka|kerala|madhya pradesh|maharashtra|manipur|"
    r"meghalaya|mizoram|nagaland|odisha|punjab|rajasthan|sikkim|tamil nadu|telangana|"
    r"tripura|uttar pradesh|uttarakhand|west bengal|delhi)"
)
_HYBRID = re.compile(r"\b(?:hybrid|part(?:ly|ial(?:ly)?) remote|temporary|temporarily)\b")
_EXCLUSION = re.compile(r"\b(?:excluding|except|outside|not in|overseas|international|abroad)\b")
_DELHI_NCR = re.compile(r"\bdelhi\s*[/(-]?\s*ncr\b\)?")
# Commas inside a neighborhood annotation are not city separators.
_SEPARATORS = re.compile(r"(?:[,;/|&\n]|\b(?:or|and)\b)(?![^()]*\))")
_INVALID = re.compile(
    r"\b(?:anywhere|remote|wfh|hybrid|temporary|work from|office|excluding|except|outside|"
    r"and|or|not|only|other|none|overseas|abroad|international|india|agree|consent)\b"
)


def _clean(text: str) -> str:
    return " ".join(re.sub("[‐‑‒–—−]", "-", text.casefold()).split())


@lru_cache(maxsize=256)
def location_label(value: str) -> str:
    """Canonical name for one city or Remote. Permit new city names without a code edit."""
    name = _DELHI_NCR.sub("delhi ncr", _clean(value))
    if _REMOTE.fullmatch(" ".join(re.sub(r"[():-]", " ", name).split())):
        return "remote"
    if "/" in name:
        # A paired alias is one city. Mixed options cannot authorize a move.
        parts = {location_label(x) for x in name.split("/")}
        return parts.pop() if len(parts) == 1 else ""
    if (_INVALID.search(name) or not 2 <= len(name) <= 80 or not name[0].isalpha()
            or not all(c.isalpha() or c in " -.'" for c in name)):
        return ""
    return _ALIASES.get(name, name)


def valid_location(value: str) -> bool:
    return isinstance(value, str) and bool(location_label(value))


def state_label(value: str) -> bool:
    return bool(_STATE.fullmatch(_clean(value)))


def _options(text: str) -> set[str]:
    # Only parse the structured location field. Ignore cities mentioned in prose.
    raw = _DELHI_NCR.sub("delhi ncr", re.sub("[‐‑‒–—−]", "-", (text or "").casefold()))
    if _EXCLUSION.search(raw):
        return set()
    options = set()
    for part in _SEPARATORS.split(raw):
        label = re.sub(r"^hiring office located in ", "", _clean(part))
        if location_label(label) == "remote" and not _HYBRID.search(raw):
            options.add("remote")
        # Parentheses can contain neighborhoods or a restriction on remote work.
        # Strip them only for office matches. Remote (US) is never simply Remote.
        city = re.sub(r"\([^()]*\)", " ", label)
        city = re.sub(rf"^{_MODE}\b[ :-]*", "", city)
        city = re.sub(rf"(?:[ -]+(?:{_MODE}|all areas|india))+$", "", city.strip())
        city = re.sub(rf"^(.+?)[ -]+{_STATE.pattern}$", r"\1", city) if city != "new delhi" else city
        city = re.sub(r"^(bangalore|bengaluru) urban$", r"\1", city)
        name = location_label(city)
        if name and name != "remote":
            options.add(name)
    return options


def is_india_remote(text: str) -> bool:
    """Recognize an explicit remote option, subject to the country checks in matching."""
    return "remote" in _options(text)


def location_rank(text: str, preferred: list[str]) -> int | None:
    """Best explicitly offered preference index. None means no configured match."""
    options = _options(text)
    return next((i for i, name in enumerate(preferred)
                 if isinstance(name, str) and location_label(name) in options), None)
