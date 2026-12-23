"""Shared evidence choices for the Java and custom role matchers."""
import re


# Users select names, never regular expressions. Keep related spellings together.
_BACKENDS = {
    "Python": r"\bpython(?:\s*\d+(?:\.\d+)?)?\b",
    "Go": r"\b(?:go|golang)\b",
    "PHP": r"\bphp\b",
    "Ruby": r"\bruby\b",
    "Rust": r"\brust\b",
    "C#": r"(?:\bc#|\bcsharp\b)",
    ".NET": r"(?:\.net\b|\bdotnet\b)",
    "Scala": r"\bscala\b",
    "C++": r"\bc\+\+",
    "Perl": r"\bperl\b",
    "Django": r"\bdjango\b",
    "Laravel": r"\blaravel\b",
    "Rails": r"\brails\b",
}
SUPPORTED_BACKENDS = tuple(_BACKENDS)
BACKEND = "(?:" + "|".join(_BACKENDS.values()) + ")"
_PATTERNS = {name.casefold(): re.compile(pattern) for name, pattern in _BACKENDS.items()}


def validate_technology(filters):
    if filters.get("skill_evidence", "requirements") not in (
            "requirements", "requirements_and_tags", "full_listing"):
        raise ValueError("[filters] skill_evidence must be requirements, requirements_and_tags or full_listing.")
    if filters.get("custom_skill_match", "any") not in ("any", "all"):
        raise ValueError("[filters] custom_skill_match must be any or all.")
    for key in ("java_preferred_with", "java_mixed_with"):
        values = filters.get(key, [])
        if not isinstance(values, list) or any(
                not isinstance(v, str) or v.strip().casefold() not in _PATTERNS for v in values):
            raise ValueError(f"[filters] {key} must be a list drawn from {', '.join(SUPPORTED_BACKENDS)}.")


def allowed_backends(filters, key):
    return {item.strip().casefold() for item in filters.get(key, ["Python"])}


def backends(text):
    return {name for name, pattern in _PATTERNS.items() if pattern.search(text)}


# A bonus list may contain several items before the skill we're looking for.
# Use headings even when a listing arrives as a single flattened paragraph.
_SECTION = re.compile(
    r"\b(?P<extra>nice[ -]to[ -]haves?|good[ -]to[ -]haves?|optional(?: skills?)?|"
    r"bonus(?: skills?| points)?|desirable(?: skills?)?|added advantages?|"
    r"secondary skills?|key skills?(?! required)|about (?:us|the company))"
    r"(?: (?:skills?|qualifications|requirements))?\b"
    r"|\b(?P<preferred>preferred qualifications)\b"
    r"|\b(?P<core>(?:minimum |basic |required )?qualifications|(?:job |technical )?requirements|"
    r"responsibilities|mandatory skills?|required skills?|must[ -](?:to[ -])?haves?|"
    r"what (?:you(?:'ll| will) (?:do|need)|we(?:'re| are) looking for))\b"
)
_OPTIONAL = (
    r"(?:\s+|\s*[(\[:\-]\s*)(?:(?:skills?|experience|knowledge|exposure)\s+)?"
    r"(?:(?:is|are|would be|will be)\s+)?(?:only\s+)?(?:optional|an? (?:plus|bonus|added advantage)|"
    r"(?:a )?(?:nice|good)[ -]to[ -]have|desirable)\b"
)


def sections(text, skill_pattern):
    """Return core text and explicitly preferred qualifications separately."""
    text = re.sub(skill_pattern + _OPTIONAL, " ", text)
    markers = list(_SECTION.finditer(text))
    chunks = [text[:markers[0].start()] if markers else text]
    preferred = []
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        if marker["core"]:
            chunks.append(text[marker.start():end])
        elif marker["preferred"]:
            preferred.append(text[marker.end():end])
    return " . ".join(chunk.strip() for chunk in chunks if chunk.strip()), " . ".join(preferred)
