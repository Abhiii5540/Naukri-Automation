"""Spread direct applications across the employer labels visible on Naukri."""
from __future__ import annotations

import re
import unicodedata

_SUFFIX = re.compile(
    r"(?:\s+(?:pvt|private|ltd|limited|inc|incorporated|llp|llc|plc|corp|corporation|"
    r"pvtltd|gmbh))+$"
)
_PLACEHOLDER = re.compile(
    r"(?:confidential|company confidential|client confidential|confidential employer|"
    r"undisclosed|company undisclosed|leading client|mnc hiring|hiring for (?:a )?client)"
)
_INFOSYS = re.compile(r"\binfo\s*sys\b")
_DEVELOPER = re.compile(r"\b(?:developers?|engineers?|programmers?|sde|swe)\b")
_FULL_STACK = re.compile(r"\b(?:full\s*stack|mern)\b")


def words(value: str) -> str:
    clean = unicodedata.normalize("NFKC", value).casefold().replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", clean))


def is_infosys(name: str) -> bool:
    """Check the full label, including a named client in parentheses."""
    return bool(_INFOSYS.search(words(name)))


def employer_key(name: str) -> str:
    """Group common legal suffixes, parenthetical labels and known aliases."""
    if is_infosys(name):
        return "infosys"
    name = re.sub(r"\s*\([^()]*\)\s*$", "", name)
    value = words(name)
    if (not value or _PLACEHOLDER.fullmatch(value)
            or value.startswith(("leading ", "a leading ", "reputed ", "a reputed ",
                                 "confidential ", "client of ", "hiring for "))):
        return "(undisclosed)"
    value = _SUFFIX.sub("", value).strip() or value
    return "airtel" if value == "bharti airtel" else value


def role_key(title: str, company: str) -> str:
    """Group the matching titles by work performed, ignoring stack and seniority variants.

    Java, API, backend and generic software roles all target the same Java development
    work in this app. A mixed or unclear title cannot establish a distinct second role.
    """
    title = words(title)
    company = words(company)
    if company and title.endswith(" " + company):
        title = title[:-len(company)].strip()
    full_stack = _FULL_STACK.search(title)
    developer = _DEVELOPER.search(title)
    if re.search(r"\bconsultants?\b", title):
        return "unclear" if developer or full_stack else "consulting"
    if full_stack:
        return "fullstack"
    if developer and not re.search(r"\b(?:react(?:js)?|node(?:js)?)\b", title):
        return "development"
    return "unclear"


class CompanyTurns:
    """One attempt per employer per pass, each in a distinct role family."""

    def __init__(self, limit=2, rows=()):
        if limit not in (1, 2, 3):
            raise ValueError("Daily employer limit must be between one and three.")
        self.limit = limit
        self.titles = {}
        for row in rows:
            if row.get("attempted") or row["status"] in {"confirmed", "uncertain", "eligible"} or (
                    row["status"] == "review" and row.get("reason", "").startswith("Screening")):
                self.reserve(row["company"], row["title"])

    def plan(self, company: str, title: str, second_pass: bool = False) -> str:
        used = self.titles.get(employer_key(company), [])
        if not used:
            return "first"
        if len(used) >= self.limit:
            return "limit"
        role = role_key(title, company)
        if role in used or "unclear" in used or role == "unclear":
            return "same_role"
        if not second_pass:
            return "wait"
        return "second" if len(used) == 1 else "third"

    def reserve(self, company: str, title: str) -> None:
        self.titles.setdefault(employer_key(company), []).append(role_key(title, company))
