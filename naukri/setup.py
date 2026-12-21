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
from .storage import LocalStore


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
        cities = _terms(_answer("Preferred cities, comma-separated (ranking only)", "Remote"))
        limit = _number("Daily application limit, including existing applications", 1, 50, 5, whole=True)
        cap = _number("Distinct roles per employer per day", 1, 3, 1, whole=True)
        print("Press Enter for the built-in Java, backend, full-stack and consulting rules.")
        titles = _terms(_answer("Or enter custom job titles separated by commas", ""))
        filters = dict(experience_years=years, range_years=[], allow_exact_years=[],
                       target_min_years=int(years), target_max_years=math.ceil(years)+2,
                       preferred_max_years=math.ceil(years)+1, preferred_locations=cities,
                       minimum_lpa=pay, preferred_lpa=round(pay+1, 2), preferred_max_lpa=round(pay+3, 2))
        run = dict(max_submissions=limit, max_per_employer=cap)
        if titles:
            skills = _terms(_answer("Require any of these skills, comma-separated (Enter for none)", ""))
            filters.update(custom_titles=titles, custom_skills=skills, preferred_skills=skills)
            run.update(queries=titles, additional_queries=[], salary_queries=[], priority_queries=titles)
        text = "# Personal settings. Never commit this file.\n" + text[text.index("[account]"):]
        text = _update(_update(text, "filters", filters), "run", run)
    text = _update(text, "account", account)
    cfg = tomllib.loads(text)
    validate_config(cfg)
    print(f"Approved file: {cfg['account']['resume']}")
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
