"""Local onboarding. This module never signs in or submits applications."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import tomllib
from pathlib import Path

from .run import ROOT, validate_config
from .locations import valid_location
from .storage import LocalStore
from .technology import SUPPORTED_BACKENDS


def _answer(label, default=None):
    hint = f" [{default}]" if default is not None else ""
    while True:
        value = input(label + hint + ": ").strip()
        if value:
            return value
        if default is not None:
            return str(default)
        print("Please enter a value.")


def _number(label, low, high, default=None, *, whole=False):
    while True:
        try:
            value = (int if whole else float)(_answer(label, default))
            if math.isfinite(value) and low <= value <= high:
                return value
        except ValueError:
            pass
        print(f"Enter a {'whole ' if whole else ''}number between {low} and {high}.")


def _terms(raw):
    return list(dict.fromkeys(item.strip() for item in raw.split(",") if item.strip()))


def _yes_no(label, default):
    while True:
        value = _answer(label, "yes" if default else "no").casefold()
        if value in ("yes", "y", "no", "n"):
            return value in ("yes", "y")
        print("Please enter yes or no.")


def _locations():
    while True:
        cities = _terms(_answer("Indian cities or Remote in order, comma-separated (Enter for all India)", ""))
        if all(valid_location(city) for city in cities):
            return cities, bool(cities) and _yes_no("Only apply in these locations?", True)
        print("Enter one city name per item, e.g. Pune, Remote, Jaipur.")


def _skill_evidence(default):
    print("1. Job title and requirements, excluding optional sections")
    print("2. Also include Key Skills tags")
    print("3. Include the full listing, including tags and optional sections")
    choice = _number("Where should skills count? Enter 1, 2 or 3", 1, 3, default, whole=True)
    return ("requirements", "requirements_and_tags", "full_listing")[choice - 1]


def _languages(label):
    supported = {name.casefold(): name for name in SUPPORTED_BACKENDS}
    while True:
        value = _answer(label, "Python").casefold()
        if value == "none":
            return []
        names = _terms(value)
        if names and all(name in supported for name in names):
            return [supported[name] for name in names]
        print("Choose languages from the list above or type none.")


def _read_pdf(path):
    path = Path(path).expanduser()
    data = path.read_bytes()
    if not data.startswith(b"%PDF-") or not path.name.lower().endswith(".pdf"):
        raise ValueError("Select a PDF file, using the same filename as your Naukri attachment.")
    if not re.fullmatch(r"[\w][\w .()-]{0,129}\.pdf", path.name, re.I):
        raise ValueError("Use a simple PDF filename such as Resume.pdf locally and on Naukri.")
    return data, {"resume": path.name, "sha256": hashlib.sha256(data).hexdigest(), "local_copy": True}


def _update(text, section, changes):
    """Update one setting at a time without deleting the surrounding help text."""
    block = re.search(rf"(?ms)^\[{re.escape(section)}\]\s*\n(.*?)(?=^\[|\Z)", text)
    if not block:
        raise ValueError(f"Missing [{section}] in configuration.")
    body = block[1]
    for key, value in changes.items():
        line = f"{key} = {json.dumps(value, ensure_ascii=False, allow_nan=False)}"
        # Arrays in the distributed template can span multiple lines.
        pattern = rf"(?m)^{key}\s*=\s*(?:\[[^\]]*\]|[^\n]*)[ \t]*(?:#.*)?$"
        body, count = re.subn(pattern, lambda _: line, body, count=1)
        if not count:
            body = body.rstrip() + "\n" + line + "\n\n"
    return text[:block.start(1)] + body + text[block.end(1):]


def configure(root=ROOT, *, replace_pdf=False):
    target = root / "config.toml"
    if target.is_file() != replace_pdf:
        if replace_pdf:
            raise ValueError("Run Setup.cmd before updating your PDF.")
        raise ValueError("config.toml already exists. Edit it locally or run Setup.cmd --update-resume.")
    print("Naukri Automation  |  Local setup")
    print("No login, profile change, upload or application will happen here.")
    if not replace_pdf:
        name = _answer("Full name exactly as shown on Naukri")
    pdf = _answer("Path to the PDF already attached on Naukri (you can drag the file here)")
    data, account = _read_pdf(pdf.strip('"'))
    source = target if replace_pdf else root / "config.example.toml"
    text = source.read_text(encoding="utf-8-sig")
    if not replace_pdf:
        account["name"] = name
        print("Total experience is also sent as your answer to total-experience questions.")
        years = _number("Actual years of experience, e.g. 2.5", 0, 30)
        pay = _number("Minimum annual pay in LPA, e.g. 12", 0.01, 990)
        cities, restricted = _locations()
        days = _number("Maximum posting age in days (0 for no upper limit)", 0, 365, 0, whole=True)
        max_hours = 24 * (days or 365)
        hours = _number("Prioritize posts this many hours old or newer", 1, max_hours,
                        min(72, max_hours), whole=True)
        limit = _number("Daily application limit, including existing applications", 1, 50, 5, whole=True)
        cap = _number("Distinct roles per employer per day", 1, 3, 1, whole=True)
        print("Press Enter for built-in developer and technical consultant matching.")
        titles = _terms(_answer("Or enter custom job titles separated by commas", ""))
        filters = dict(experience_years=years, range_years=[], allow_exact_years=[],
                       restrict_locations=restricted, max_age_days=days, preferred_age_hours=hours,
                       require_java=False, allow_flexcube=False, allow_banking_consultants=False,
                       target_min_years=int(years), target_max_years=math.ceil(years)+2,
                       preferred_max_years=math.ceil(years)+1, preferred_locations=cities,
                       minimum_lpa=pay, preferred_lpa=round(pay+1, 2), preferred_max_lpa=round(pay+3, 2))
        run = dict(max_submissions=limit, max_per_employer=cap)
        if titles:
            skills = _terms(_answer("Skills to match, comma-separated (Enter for none)", ""))
            filters.update(custom_titles=titles, custom_skills=skills, preferred_skills=skills,
                           skill_evidence=_skill_evidence(3) if skills else "full_listing")
            if len(skills) > 1 and _yes_no("Require all listed skills?", False):
                filters["custom_skill_match"] = "all"
            run.update(queries=titles, additional_queries=[], salary_queries=[], priority_queries=titles)
        else:
            filters["require_java"] = _yes_no("Require Java or a Java framework for development roles?", True)
            if filters["require_java"]:
                print("By default, Java or a Java framework must appear in the title or requirements.")
                print("This includes mandatory Python with Java preferred and unclear Java + Python roles.")
                if _yes_no("Customize Java matching?", False):
                    filters["skill_evidence"] = _skill_evidence(1)
                    print("Supported languages and frameworks include", ", ".join(SUPPORTED_BACKENDS))
                    print("Enter comma-separated languages or type none to turn off either allowance.")
                    filters["java_preferred_with"] = _languages(
                        "Allow these required languages when Java is preferred")
                    filters["java_mixed_with"] = _languages(
                        "Allow these languages alongside Java when priority is unclear")
                filters["allow_flexcube"] = _yes_no("Also include FLEXCUBE roles without Java?", False)
                filters["allow_banking_consultants"] = _yes_no("Also include banking consultants without Java?", False)
                additional = tomllib.loads(text)["run"]["additional_queries"]
                if filters["allow_flexcube"]:
                    additional.append("Oracle FLEXCUBE")
                if filters["allow_banking_consultants"]:
                    additional.append("Banking Consultant")
                run["additional_queries"] = additional
        text = "# Personal settings. Never commit this file.\n" + text[text.index("[account]"):]
        text = _update(_update(text, "filters", filters), "run", run)
    text = _update(text, "account", account)
    cfg = tomllib.loads(text)
    validate_config(cfg)
    print(f"Approved file: {cfg['account']['resume']}")
    f = cfg["filters"]
    print("Locations:", ", ".join(f.get("preferred_locations", [])) or "India",
          "(only)" if f.get("restrict_locations") else "(India-wide)")
    if "max_age_days" in f:
        days = f["max_age_days"]
        hours = min(f.get("preferred_age_hours", 72), days * 24) if days else f.get("preferred_age_hours", 72)
        limit = f"maximum {days} day(s)" if days else "no upper age limit"
        print(f"Posting age: first {hours} hours prioritized, {limit}.")
    print(f"Limit: {cfg['run']['max_submissions']} per day, {cfg['run']['max_per_employer']} per employer")
    print("A live run re-uploads your PDF first. Live runs require a successful preview.")
    if _answer("Save the local settings and PDF copy? Type YES", "no").casefold() != "yes":
        print("Cancelled. No settings saved.")
        return False
    store = LocalStore(root / "private")
    store.put("approved.pdf", data, expected=None if replace_pdf else 0)
    LocalStore(root).put("config.toml", text.encode("utf-8"), expected=None if replace_pdf else 0)
    print("Saved. Review config.toml, then run Sign-in.cmd for a read-only preview.")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-resume", action="store_true", help="Replace only the local PDF and fingerprint.")
    args = parser.parse_args()
    try:
        return 0 if configure(replace_pdf=args.update_resume) else 1
    except (OSError, ValueError, RuntimeError, EOFError, KeyboardInterrupt) as exc:
        print("Setup stopped.", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
