"""Optional Java-family requirements and preference order for built-in roles."""
import re

from .matching import (
    _DEVELOPER, _FULL_STACK, _JAVA, _JAVA_STACK, _NEGATED_STACK, _SOFTWARE_TITLE,
    _SPECIALIST, _STACK_LIST, _clean, _expanded_role,
)
from .models import Decision
from .technology import BACKEND, allowed_backends, backends, sections


_CONSULTANT = re.compile(r"\bconsultants?\b")
_FLEXCUBE = re.compile(r"\b(?:flex[ -]*cube|fcubs)\b")
_BANKING_REQUIREMENT = re.compile(
    r"(?:^|[.,;/])\s*banking\s*(?:[.,;/]|$)|"
    r"\b(?:(?:core|retail|corporate|digital|investment|commercial|oracle) banking|"
    r"banking (?:domain|systems?|products?|applications?|platforms?|solutions?|implementation|"
    r"experience|knowledge|expertise|consultants?)|(?:experience|expertise|knowledge) in banking|"
    r"domain\s*[:=-]\s*banking)\b"
)
_EXCLUDED_DOMAIN = re.compile(
    r"\b(?:non|no|without|excluding)[ -]+(?:prior )?(?:experience (?:in|with) )?"
    r"(?:oracle )?(?:flex[ -]*cube|fcubs|(?:core )?banking)\b"
)


def _banking_exception(title: str, requirements: str, filters: dict) -> bool:
    """A bank's name or a generic SQL skill is insufficient on its own."""
    if _SPECIALIST.search(title):
        return False
    title = _EXCLUDED_DOMAIN.sub(" ", title)
    requirements = _EXCLUDED_DOMAIN.sub(" ", requirements)
    consultant = _CONSULTANT.search(title)
    if filters.get("allow_flexcube") is True and _FLEXCUBE.search(title + " " + requirements):
        return bool(consultant or re.search(_DEVELOPER, title) or _FULL_STACK.search(title)
                    or _SOFTWARE_TITLE.search(title) or _FLEXCUBE.fullmatch(title.removeprefix("oracle ")))
    return bool(filters.get("allow_banking_consultants") is True and consultant
                and (re.search(r"\bbanking\b", title) or _BANKING_REQUIREMENT.search(requirements)))


def _normalize(text: str) -> str:
    # Normalize phrases before stripping negations such as "no Core Java or Spring MVC".
    text = _clean(text.replace("_", " "))
    text = re.sub(r"\bcore[ -]+(?=java\b)", "", text)
    text = re.sub(r"\bspring[ -]+mvc\b", "springmvc", text)
    return re.sub(r"\b(?:does not|do not|don't|doesn't) (?:use|require|accept) ", "no ", text)


_JAVA_PREFERRED = re.compile(
    rf"{_JAVA}(?: (?:development|programming))?(?: (?:skills?|experience|knowledge|expertise))?"
    r"\s*[(\[:\-]?\s*(?:(?:is|are) )?(?:(?:also|highly|strongly|the) )?preferred\b"
    r"|(?<!not )(?<!never )\bprefer(?:red|ably)?"
    r"(?: (?:programming )?(?:languages?|skills?|stack|technologies))?"
    rf"(?: (?:is|are|include|includes))?\s*[:=-]?\s*(?:experience (?:in|with) )?{_JAVA}"
)
_PAIR_SEPARATOR = r"\s*(?:[+&,]|\band\b|\bwith\b)\s*"
_BACKEND_LIST = rf"{BACKEND}(?:{_PAIR_SEPARATOR}{BACKEND})*"
_JAVA_PAIR = re.compile(
    rf"{_JAVA}{_PAIR_SEPARATOR}{_BACKEND_LIST}|{_BACKEND_LIST}{_PAIR_SEPARATOR}{_JAVA}"
)
_HEADING = re.compile(
    r"(?:^|(?<= \. ))((?:preferred|mandatory|required|primary)(?: (?:languages?|skills?))?"
    r"|must[ -]have)\s*[:=-]?\s*\. (?:[-•] )?"
)


def _core_text(description: str, filters: dict) -> str:
    text = " . ".join(_normalize(line) for line in description.splitlines() if line.strip())
    # Attach a standalone field label to its first line, without joining
    # unrelated statements such as "AWS preferred" and "Java exposure".
    text = _HEADING.sub(r"\1: ", text)
    core, preferred = sections(text, _STACK_LIST)
    if filters.get("skill_evidence") == "full_listing":
        core = text
    # Normalize the heading to the same evidence as inline "Java preferred".
    # Don't import unrelated skills from a preferred qualifications list.
    if re.search(_JAVA, _NEGATED_STACK.sub(" ", preferred)):
        core += " . java preferred"
    return core


_PREFERENCE = re.compile(
    r"\b(?:prefer(?:red|able|ably)?|optional|nice[ -]to[ -]have|good[ -]to[ -]have|"
    r"bonus|a plus|one of|any of|either)\b"
)
_OTHER_LANGUAGE = re.compile(
    rf"{BACKEND}|\b(?:javascript|typescript|node[. -]?js|kotlin|swift)\b"
)
_CHOICE = re.compile(
    rf"(?:\bor\b|/|\|)\s*{_JAVA_STACK.pattern}|{_JAVA_STACK.pattern}\s*(?:\bor\b|/|\|)"
)
_REQUIRED = re.compile(
    rf"\b(?:must[ -]have|requires?|required|mandatory|primary)(?: (?:skills?|language|stack))?"
    rf"\s*[:=-]?\s*{_JAVA_STACK.pattern}|{_JAVA_STACK.pattern} (?:is )?(?:mandatory|required|a must)\b"
)

# A choice is different from a second mandatory language. Require an actual
# choice of languages, not just an "or" elsewhere in a paragraph.
_LANGUAGE = rf"(?:{_JAVA_STACK.pattern}|{_OTHER_LANGUAGE.pattern})"
_LANGUAGE_LIST = re.compile(
    rf"{_LANGUAGE}(?:\s*(?:,\s*(?:or\s+)?|\bor\b|/|\|)\s*{_LANGUAGE})+"
)
_NOT_REQUIRED = re.compile(
    rf"\b(?:no|without|not)\s+(?:prior )?(?:knowledge of |experience (?:in|with) )?{BACKEND}"
    rf"|{BACKEND}\s+(?:skills? |experience )?(?:is |are )?not (?:mandatory|required|needed)\b"
)
_BACKEND_FOCUS = re.compile(
    r"\b(?:strong|advanced|expert|solid|extensive|deep|excellent|proficient|proficiency|expertise|"
    r"must (?:have|know|be)|mandatory|required|primary|hands[ -]on)"
    r"(?: (?:hands[ -]on|skills?|experience|proficiency|programming|expertise|knowledge|"
    r"language|development|coding|proficient|in|using|of|with|is|be|a|an|as)){0,6}"
    rf"\s*[:=-]?\s*{_BACKEND_LIST}|"
    rf"{_BACKEND_LIST}\s*[:=-]?\s*(?:(?:development|programming|coding|skills?|proficiency|experience|"
    r"expertise|knowledge|is|are|as)\s+){0,4}\(?(?:mandatory|required|a must|primary|only)\b"
)


def _remove_choices(text: str) -> tuple[str, bool]:
    """Mask only the actual alternatives, keeping independent requirements."""
    chunks, start = [], 0
    for match in _LANGUAGE_LIST.finditer(text):
        options = match.group()
        if (_JAVA_STACK.search(options) and _OTHER_LANGUAGE.search(options)
                and (re.search(r"\bor\b|[/|]", options)
                     or re.search(r"\b(?:one of|any of|either)\b", text[max(0, match.start()-55):match.start()]))):
            chunks.append(text[start:match.start()])
            start = match.end()
    return " language ".join([*chunks, text[start:]]), bool(chunks)


def strict_java_role(title: str, requirements: str, filters: dict | None = None, *,
                     tags: str = "") -> Decision | None:
    """Separate the employer's primary work from optional skills and search tags."""
    title = _normalize(title)
    filters = filters or {}
    core = _core_text(requirements, filters)
    if _banking_exception(title, core, filters):
        return None
    positive_title = _NEGATED_STACK.sub(" ", title)
    positive = _NEGATED_STACK.sub(" ", core)
    named = bool(_JAVA_STACK.search(positive_title))
    in_body = bool(_JAVA_STACK.search(positive))
    tagged = bool(_JAVA_STACK.search(_normalize(tags)))
    negated = any(_JAVA_STACK.search(m.group()) for m in _NEGATED_STACK.finditer(title + " . " + core))
    if negated and (named or in_body or tagged):
        return Decision("review", "Java stack requirements conflict with the listing.")
    if not (named or in_body):
        if not negated and _JAVA_STACK.search(_normalize(requirements)):
            return Decision("skip", "Java stack appears only in optional or secondary skills.")
        if tagged:
            return Decision("skip", "Java stack appears only in Key Skills, outside the role requirements.")
        return Decision("skip", "No qualifying Java stack or enabled banking exception.")

    # A language choice ("Java or Go") differs from a second mandatory
    # language. Keep independent requirements visible even after a choice.
    remaining, has_choice = _remove_choices(positive)
    title_rest, title_choice = _remove_choices(positive_title)
    remaining = _NOT_REQUIRED.sub(" ", remaining)
    prefers_java = _JAVA_PREFERRED.search(positive_title) or _JAVA_PREFERRED.search(positive)
    preferred = allowed_backends(filters, "java_preferred_with") if prefers_java else set()
    for match in _BACKEND_FOCUS.finditer(title_rest + " . " + remaining):
        if backends(match.group()) - preferred:
            return Decision("skip", "The role requires strong or primary skills in another backend language.")

    # An unclear mix may be accepted independently of a mandatory backend.
    # Only a direct Java pairing counts, never mere co-occurrence in prose.
    title_languages = backends(title_rest)
    mixed = set()
    if re.search(_JAVA, title_rest):
        mixed.update(title_languages)
    for pair in _JAVA_PAIR.finditer(remaining):
        mixed.update(backends(pair.group()))
    if not (_REQUIRED.search(positive_title) or _REQUIRED.search(positive)):
        if mixed - preferred - allowed_backends(filters, "java_mixed_with"):
            return Decision("review", "Mixed backend role. Verify which languages are mandatory.")
    if title_languages - preferred - mixed and not (has_choice or title_choice):
        if not named:
            return Decision("review", "Another language leads the title. Verify that Java is an accepted alternative.")
        if requirements.strip() and not in_body:
            return Decision("review", "Mixed backend title. Verify which languages are mandatory.")
    return _expanded_role(positive_title, positive)


def _alternative(clause: str) -> bool:
    # "Java or Python required" is a choice. "Java required, React or Node.js
    # preferred" still requires Java.
    if _OTHER_LANGUAGE.search(clause) and _CHOICE.search(clause):
        return True
    if _REQUIRED.search(clause):
        return False
    return bool(_PREFERENCE.search(clause) or _JAVA_PAIR.search(clause) or (
        _OTHER_LANGUAGE.search(clause) and re.search(r",\s*[^,;]+?\bor\b", clause)
    ))


def java_priority(title: str, requirements: str, filters: dict | None = None) -> int:
    """Order already eligible jobs without changing the comparison scores."""
    filters = filters or {}
    if filters.get("custom_titles"):
        return 2
    title = _normalize(title)
    requirements = _core_text(requirements, filters)
    if _banking_exception(title, requirements, filters):
        return 2
    title = _NEGATED_STACK.sub(" ", title)
    if re.search(_JAVA, title) and backends(title) and not _REQUIRED.search(title):
        return 1
    if _JAVA_STACK.search(title):
        return 1 if _alternative(title) else 2
    # A simple 'Java' tag should not overrule 'Java or Python' in the actual JD.
    # Split at sentence boundaries, not the dots in .NET, React.js or Node.js.
    best = 0
    for clause in re.split(r"[;!?]|\.\s", _NEGATED_STACK.sub(" ", requirements)):
        if _JAVA_STACK.search(clause):
            if _alternative(clause):
                best = 1
            elif _REQUIRED.search(clause):
                return 2
            elif not best:
                best = 2
    return best
