"""Optional Java-family requirements and preference order for built-in roles."""
import re

from .matching import (
    _DEVELOPER, _FULL_STACK, _JAVA_STACK, _NEGATED_STACK, _SOFTWARE_TITLE,
    _SPECIALIST, _clean, _expanded_role,
)
from .models import Decision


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


def strict_java_role(title: str, requirements: str, filters: dict | None = None) -> Decision | None:
    """Run after the regular title exclusions, before scoring or any application."""
    title, requirements = _normalize(title), _normalize(requirements)
    if _banking_exception(title, requirements, filters or {}):
        return None
    positive_title = _NEGATED_STACK.sub(" ", title)
    positive = _NEGATED_STACK.sub(" ", requirements)
    if not (_JAVA_STACK.search(positive_title) or _JAVA_STACK.search(positive)):
        return Decision("skip", "No qualifying Java stack or enabled banking exception.")
    # A skill tag can contradict the employer's specific wording.
    if any(_JAVA_STACK.search(m.group()) for m in _NEGATED_STACK.finditer(title + " . " + requirements)):
        return Decision("review", "Java stack requirements conflict with the listing.")
    return _expanded_role(positive_title, positive)


_PREFERENCE = re.compile(
    r"\b(?:prefer(?:red|able|ably)?|optional|nice[ -]to[ -]have|good[ -]to[ -]have|"
    r"bonus|a plus|one of|any of|either)\b"
)
_OTHER_LANGUAGE = re.compile(
    r"\b(?:go|golang|python|javascript|typescript|node[. -]?js|kotlin|scala|php|ruby|"
    r"rust|dotnet|csharp|perl|swift)\b|\.net\b|\bc(?:#|\+\+)"
)
_CHOICE = re.compile(
    rf"(?:\bor\b|/|\|)\s*{_JAVA_STACK.pattern}|{_JAVA_STACK.pattern}\s*(?:\bor\b|/|\|)"
)
_REQUIRED = re.compile(
    rf"\b(?:must[ -]have|requires?|required|mandatory|primary)(?: (?:skills?|language|stack))?"
    rf"\s*[:=-]?\s*{_JAVA_STACK.pattern}|{_JAVA_STACK.pattern} (?:is )?(?:mandatory|required|a must)\b"
)


def _alternative(clause: str) -> bool:
    # "Java or Python required" is a choice. "Java required, React or Node.js
    # preferred" still requires Java.
    if _OTHER_LANGUAGE.search(clause) and _CHOICE.search(clause):
        return True
    if _REQUIRED.search(clause):
        return False
    return bool(_PREFERENCE.search(clause) or (
        _OTHER_LANGUAGE.search(clause) and re.search(r",\s*[^,;]+?\bor\b", clause)
    ))


def java_priority(title: str, requirements: str, filters: dict | None = None) -> int:
    """Rank primary matches above alternatives while keeping report scores independent."""
    if filters and filters.get("custom_titles"):
        return 2
    title, requirements = _normalize(title), _normalize(requirements)
    if _banking_exception(title, requirements, filters or {}):
        return 2
    title = _NEGATED_STACK.sub(" ", title)
    if _JAVA_STACK.search(title):
        return 1 if _alternative(title) else 2
    # A simple 'Java' tag should not overrule 'Java or Python' in the actual JD.
    # Split at sentence boundaries, keeping the dots in .NET, React.js or Node.js.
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
