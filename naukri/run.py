"""One scheduled run. Persist the date and each attempt *before* side effects."""
from __future__ import annotations

import hashlib
import heapq
import json
import math
import re
import time
import tomllib
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .companies import CompanyTurns, employer_key, words
from .events import event_decision
from .locations import location_rank, valid_location
from .matching import evaluate, evaluate_external, experience_excluded, role_evidence
from .java_policy import java_priority
from .technology import validate_technology
from .models import Blocked, Job, LoginRequired, SiteError
from .recency import age_band, posting_age, posting_age_hours, posting_band
from .storage import Conflict

IST = timezone(timedelta(hours=5, minutes=30), "IST")
ROOT = Path(__file__).resolve().parents[1]


def now():
    return datetime.now(IST)


def scheduled_time(moment):
    """Allow a single scheduled start from 08:00 through the end of that IST date."""
    return moment.astimezone(IST).hour >= 8


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def load_config(path=ROOT / "config.toml"):
    if not path.is_file():
        raise Blocked("Run Setup.cmd in the project folder to create your local config.toml.")
    with path.open("rb") as source:
        cfg = tomllib.load(source)
    validate_config(cfg)
    return cfg


def validate_config(cfg):
    a, f, r = cfg["account"], cfg["filters"], cfg["run"]
    validate_technology(f)
    for name in ("require_java", "allow_flexcube", "allow_banking_consultants", "restrict_locations"):
        if name in f and type(f[name]) is not bool:
            raise ValueError(f"[filters] {name} must be true or false.")
    hours = f.get("preferred_age_hours", 72)
    days = f.get("max_age_days", 0)
    if type(hours) is not int or hours < 1:
        raise ValueError("[filters] preferred_age_hours must be a positive whole number.")
    if type(days) is not int or days < 0:
        raise ValueError("[filters] max_age_days must be a whole number. Use 0 for no upper limit.")
    if days and "preferred_age_hours" in f and hours > days * 24:
        raise ValueError("preferred_age_hours cannot exceed max_age_days times 24.")
    cities = f.get("preferred_locations", [])
    if not isinstance(cities, list) or any(not isinstance(city, str) or not city.strip() for city in cities):
        raise ValueError("preferred_locations must be a list of Indian city names or Remote.")
    if f.get("restrict_locations") and (not cities or not all(valid_location(city) for city in cities)):
        raise ValueError("For restricted locations, enter at least one Indian city or Remote, one per list entry.")
    for name in ("queries", "additional_queries", "priority_queries", "salary_queries"):
        terms = r.get(name, [])
        if not isinstance(terms, list) or not all(isinstance(q, str) and q.strip() for q in terms):
            raise ValueError(f"[run] {name} must be a list of search phrases.")
    if not (a["name"].strip() and re.fullmatch(r"[\w][\w .()-]{0,129}\.pdf", a["resume"], re.I)
            and not re.fullmatch(r"(?:con|prn|nul|aux|com[0-9]|lpt[0-9])\..*", a["resume"], re.I)
            and re.fullmatch(r"[a-fA-F0-9]{64}", a["sha256"])):
        raise ValueError("Invalid résumé or profile settings")
    if not (0 < f["minimum_lpa"] <= f["preferred_lpa"] <= f["preferred_max_lpa"]
            and 0 <= f["target_min_years"] <= f["experience_years"] <= 30
            and f["experience_years"] <= f["target_max_years"]
            and r.get("queries") and type(r.get("recommended", False)) is bool
            and type(r.get("max_per_employer", 2)) is int and r.get("max_per_employer", 2) in (1, 2, 3)
            and isinstance(f.get("allow_wider_experience", False), bool)
            and isinstance(f.get("range_years", []), list)
            and all(type(v) is int and 0 <= v <= 30 for v in f.get("range_years", []))
            and all(isinstance(f.get(k, []), list) and all(isinstance(v, str) and v.strip()
                    for v in f.get(k, [])) for k in ("custom_titles", "custom_skills", "exclude_titles", "preferred_skills"))
            and (not f.get("custom_skills") or f.get("custom_titles"))
            and isinstance(f.get("broad_role_matching", False), bool)
            and isinstance(f.get("bare_salary_ranges_lpa", False), bool)
            and isinstance(f.get("allow_exact_years", []), list)
            and all(type(v) is int and 0 <= v <= 60 for v in f.get("allow_exact_years", []))
            and type(submission_target(r)) is int and 1 <= submission_target(r) <= 50
            and 1 <= r["max_minutes"] <= 240
            and 0 <= r.get("experience_pages_per_query", 0) <= 5
            and 1 <= r.get("priority_pages", 1) <= 5
            and 0 <= r.get("expansion_last_page", 0) <= 20
            and 0 <= r.get("salary_pages_per_query", 0) <= 10
            and 1 <= r["pages_per_query"] <= 20 and 5 <= r["timeout_seconds"] <= 60):
        raise ValueError("Invalid search or run settings")


def settings_id(store, cfg):
    """A preview must cover the actual candidate, filters and screening answers."""
    answers = store.get("screening.toml")[0]
    # A preview made before the Java rules changed can't verify the new decisions.
    filters = cfg["filters"]
    policy = b"java-v2\0" if filters.get("require_java") and not filters.get("custom_titles") else b""
    return hashlib.sha256(policy + encode(cfg) + b"\0" + answers).hexdigest()


def require_preview(store, cfg):
    receipt, _ = store.get("preview-ok.json")
    proof = json.loads(receipt) if receipt else {}
    if not proof.get("valid") or proof.get("settings_id") != settings_id(store, cfg):
        raise Blocked("Run Sign-in.cmd and review a successful preview with these settings first.")


def submission_target(opts):
    """An older config may still specify its daily limit under the original key."""
    return opts.get("max_submissions", opts.get("max_apply_clicks", 0))


def submission_slot(status, reason=""):
    """Keep a slot for post-submit ambiguity. An open questionnaire is not a submission."""
    if status != "review":
        return status in {"confirmed", "uncertain"}
    return any(signal in reason.casefold() for signal in (
        "screening complete.", "screening interrupted", "check applied jobs",
        "check application status", "something went wrong", "please try again later",
        "screening job changed", "unverified job or screening page",
    ))


def slots_used(day, ledger, sent_today=()):
    """Count a job ID once across manual activity, local records and visible history."""
    return len(set(sent_today).union(
        ident for ident, entry in ledger.items() if entry.get("day") == day and
        (entry.get("reserved") or submission_slot(entry["status"], entry.get("reason", "")))
    ))


def earlier_submissions(day, ledger, previous_report=None):
    """Return positive evidence predating this IST day, never just an earlier attempt."""
    today = date.fromisoformat(day)
    earlier = set()
    # Naukri's relative "today" label can persist past midnight. A saved
    # observation also covers manual submissions with no local attempt.
    if (isinstance(previous_report, dict) and previous_report.get("mode") == "daily"
            and previous_report.get("day") == (today - timedelta(days=1)).isoformat()
            and isinstance(previous_report.get("observed_today"), list)):
        earlier.update(ident for ident in previous_report["observed_today"]
                       if isinstance(ident, str) and re.fullmatch(r"\d{8,16}", ident))
    for ident, entry in ledger.items():
        if entry.get("day") == day:
            earlier.discard(ident)
        elif entry.get("status") == "confirmed" and not entry.get("external"):
            try:
                submitted = date.fromisoformat(entry.get("day", ""))
            except (TypeError, ValueError):
                continue
            if submitted < today and submitted.isoformat() == entry["day"]:
                earlier.add(ident)
    return earlier


def pdf_data(store, account):
    data, _ = store.get("approved.pdf" if account.get("local_copy") else account["resume"])
    if not data.startswith(b"%PDF-") or hashlib.sha256(data).hexdigest() != account["sha256"].lower():
        raise Blocked("The approved PDF is missing or its SHA-256 fingerprint changed.")
    return data


def restricted_state(state):
    """Preserve only this website's browser state, never an unrelated sign-in."""
    def allowed(cookie):
        domain = cookie.get("domain", "").lower().lstrip(".")
        return domain in {"naukri.com", "www.naukri.com"}
    return {
        "cookies": [c for c in state["cookies"] if allowed(c)],
        "origins": [o for o in state["origins"] if o["origin"] in
                    {"https://www.naukri.com", "https://naukri.com"}],
    }


def job_key(job):
    parsed = urlsplit(job.url)
    found = re.fullmatch(r"/job-listings-[^/]+-(\d{8,16})", parsed.path)
    if not (parsed.scheme == "https" and parsed.netloc == "www.naukri.com"
            and not parsed.query and not parsed.fragment and found):
        raise SiteError("Unverified Naukri listing link.")
    return found[1]


def signature(job):
    text = "|".join(" ".join(v.casefold().split()) for v in
                    (job.company, job.title, job.location, job.description))
    return hashlib.sha256(text.encode()).hexdigest()


def safe_failure(exc):
    if isinstance(exc, SiteError):
        return str(exc)
    if isinstance(exc, Conflict):
        return "A concurrent update was detected. Check the history before proceeding."
    # Avoid dumping browser state, personal details or storage responses in logs.
    return f"{type(exc).__name__} interrupted the run. Inspect access, connectivity and history."


def search_plan(opts, filters, *, live):
    """Target the three-year search bucket first. Keep unfiltered discovery too."""
    extra = opts.get("experience_pages_per_query", 0)
    if extra:
        # Search sliders are for discovery only. Screening uses the actual profile.
        sliders = dict.fromkeys([int(filters["experience_years"]), *filters.get("range_years", [])])
        for slider in sliders:
            for phrase in dict.fromkeys(opts["queries"] + opts.get("additional_queries", [])):
                pages = max(extra, opts.get("priority_pages", 1)) if phrase in opts.get("priority_queries", []) else extra
                yield (f"{phrase} ({slider} yr search)", phrase, pages if live else 1, {"whole_years": slider})
    for phrase in opts["queries"]:
        yield (phrase, phrase, opts["pages_per_query"] if live else 1, {})
        salary = opts.get("salary_pages_per_query", 0)
        if salary and phrase in opts.get("salary_queries", opts["queries"]):
            yield (phrase + " (salary filters)", phrase, salary if live else 1, {"salary_bands": True})


def _age_recheck(row):
    """Only reconsider unattempted age exclusions, never an application."""
    return not row.get("attempted") and not row.get("reserved") and (
        (row["status"] == "skip" and row["reason"] == "Posting age exceeds the configured maximum.") or
        (row["status"] == "review" and row["reason"].startswith(
            ("Posting age could not be verified", "Verify posting age before applying on the employer website."))))


def _claim_age_extension(store, cfg, key, day, start):
    """Archive and claim one same-day follow-up after a user widens the posting limit."""
    require_preview(store, cfg)
    raw, version = store.get(key)
    report = json.loads(raw) if raw else {}
    old_filters = report.get("filters", {})
    old_limit = old_filters.get("max_age_days", 0)
    new_limit = cfg["filters"].get("max_age_days")
    if (not old_limit or new_limit is None or (new_limit and new_limit <= old_limit)
            or dict(old_filters, max_age_days=new_limit) != cfg["filters"]):
        raise Blocked("Only max_age_days can change. Increase the previous limit or set it to 0.")
    # Check the whole account, run settings and authorized answers on runs
    # that recorded them. Older versions saved only the filters, PDF and limit.
    if "settings_id" in report and report["settings_id"] != settings_id(store, dict(cfg, filters=old_filters)):
        raise Blocked("Settings or screening answers changed since the original run.")
    rows = report.get("items", [])
    if not (report.get("mode") == "daily" and report.get("day") == day
            and report.get("state") == "complete" and report.get("finished")
            and not report.get("age_extension_started") and not report.get("quota_reached")
            and not report.get("errors") and not report.get("login_required")
            and report.get("resume") == "verified" and report.get("resume_hash") == cfg["account"]["sha256"]
            and report.get("submission_target") == submission_target(cfg["run"])
            and report.get("submission_slots_used", 50) < report["submission_target"]
            and any(row.get("history_verified") and row["status"] == "confirmed" for row in rows)
            and not any(row["status"] == "uncertain" for row in rows)
            and any(_age_recheck(row) for row in rows)):
        raise Blocked("No completed run with verified history and spare slots for an age extension.")
    processed = {job_key(Job(url=row["url"])) for row in rows}
    if len(processed) != len(rows):
        raise Blocked("Check duplicate job IDs in the original report.")
    store.put(f"audit/{day}-before-age-extension.json", raw, expected=0)
    report["before_age_finished"] = report.pop("finished")
    report.update(state="running", filters=cfg["filters"], settings_id=settings_id(store, cfg),
                  age_extension_started=start.isoformat())
    return report, store.put(key, encode(report), expected=version), processed


def run(store, cfg, browser_factory, *, live, clock=now, manual_day=None,
        resume_after_check=False, catch_up=False, renew_login=None, observations=None, extend_age=False):
    start = clock().astimezone(IST)
    day = start.date().isoformat()
    # A manual run must name the current IST date and shares the daily reservation.
    # The scheduled task never supplies a date. Neither mode can cross midnight.
    manual = live and manual_day == day
    if live and ((manual_day is not None and not manual) or (not manual and not scheduled_time(start))):
        return {"state": "outside_window", "day": day}
    mode = "daily" if live else "preview"
    report = {"day": day, "mode": mode, "started": start.isoformat(), "state": "running",
              "trigger": "manual" if manual else mode,
              "resume": "pending" if live else "read only", "items": [], "errors": [],
              "clicks": 0, "counts": {}, "sources": {}, "filters": cfg["filters"]}
    source_for = {}
    key = f"runs/{day}.json" if live else "preview.json"
    report_version = None
    prior = None
    processed = set()
    if extend_age:
        if not manual or resume_after_check or catch_up:
            raise Blocked("An age extension requires an explicit date and no other continuation.")
        report, report_version, processed = _claim_age_extension(store, cfg, key, day, start)
    elif catch_up:
        # Explicit same-date continuation only. The scheduled worker never sets this flag.
        if not manual or resume_after_check:
            raise Blocked("A catch-up needs an explicit manual date.")
        raw_report, report_version = store.get(key)
        previous = json.loads(raw_report) if raw_report else {}
        if not (previous.get("mode") == "daily" and previous.get("day") == day
                and previous.get("trigger") == "daily" and previous.get("state") == "partial"
                and previous.get("finished") and previous.get("prior_history_excluded", 0) > 0
                and previous.get("resume") == "verified" and not previous.get("quota_reached")
                and previous.get("resume_hash") == cfg["account"]["sha256"]
                and previous.get("filters") == cfg["filters"] and not previous.get("catchup_started")
                and previous.get("submission_target") == submission_target(cfg["run"])
                and previous.get("submission_slots_used", 50) < previous["submission_target"]
                and any(item.get("history_verified") and item["status"] == "confirmed"
                        for item in previous.get("items", []))
                and not any(x.get("reserved") or x.get("status") == "uncertain" for x in previous["items"])):
            raise Blocked("No reconciled partial morning run eligible for catch-up.")
        report = previous
        report["morning_finished"] = report.pop("finished")
        report["morning_errors"] = report.pop("errors", [])
        report.update(state="running", catchup_started=start.isoformat(), errors=[],
                      morning_confirmed=sum(x["status"] == "confirmed" for x in report["items"]))
        processed = {job_key(Job(url=row["url"])) for row in report["items"]}
        # Claim the continuation once. Keep the original receipts for independent audit.
        store.put(f"audit/{day}-morning.json", raw_report, expected=0)
        report_version = store.put(key, encode(report), expected=report_version)
    elif resume_after_check:
        if not manual:
            raise Blocked("Only a dated manual run can be continued.")
        raw_report, report_version = store.get(key)
        if not raw_report:
            raise Blocked("No previous run for this date.")
        previous = json.loads(raw_report)
        rows = previous.get("items", [])
        if not (previous.get("state") == "blocked" and previous.get("trigger") == "manual"
                and previous.get("mode") == "daily" and previous.get("day") == day
                and previous.get("resume") == "verified" and previous.get("errors")
                and previous["errors"][-1] == "No clear Apply confirmation. Check Naukri history before continuing."
                and rows and rows[-1]["status"] == "uncertain"
                and previous.get("resume_hash", cfg["account"]["sha256"]) == cfg["account"]["sha256"]
                and previous.get("filters") == cfg["filters"]):
            raise Blocked("No interrupted manual application suitable for verification.")
        prior = Job(**{k: rows[-1][k] for k in ("url", "title", "company", "experience", "location", "salary")})
        processed = {job_key(Job(url=row["url"])) for row in rows}
        report = previous
    elif live:
        report["resume_hash"] = cfg["account"]["sha256"]
        report["settings_id"] = settings_id(store, cfg)
        try:
            report_version = store.put(key, encode(report), expected=0)
        except Conflict:
            return {"state": "duplicate", "day": day}
    else:
        store.put("preview-ok.json", encode({"valid": False}))
        preview_settings = settings_id(store, cfg)
    opts, account = cfg["run"], cfg["account"]
    if extend_age:
        # Refresh the first pages for new matches before drawing on the saved
        # listings. Do not enable additional search modes the user disabled.
        opts = dict(opts, additional_queries=[], pages_per_query=1, priority_queries=[],
                    experience_pages_per_query=min(1, opts.get("experience_pages_per_query", 0)),
                    salary_pages_per_query=0, expansion_last_page=0)
    target = submission_target(opts)
    ledger = {}
    sent_today = set(report.get("observed_today", []))
    earlier = set()
    excluded = set()
    previous_report = None
    previous_exclusions = report.get("prior_history_excluded", 0)
    attempted = {job_key(Job(url=row["url"])): row for row in report["items"] if row.get("attempted")}
    duration = (opts["max_minutes"] if live else min(40, opts["max_minutes"])) * 60
    if live:
        window_end = start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        duration = min(duration, (window_end - start).total_seconds())
    deadline = time.monotonic() + duration

    def expired():
        current = clock().astimezone(IST)
        return time.monotonic() >= deadline or (live and (
            current.date() != start.date() or (not manual and not scheduled_time(current))))

    def save():
        nonlocal report_version
        report["counts"] = dict(Counter(x["status"] for x in report["items"]))
        if live:
            report["submission_target"] = target
            report["submission_slots_used"] = slots_used(day, ledger, sent_today)
            report["observed_today"] = sorted(sent_today)
            report["prior_history_excluded"] = max(previous_exclusions, len(excluded))
            if catch_up:
                report["verified_in_history"] = sum(
                    x["status"] == "confirmed" and bool(x.get("history_verified")) for x in report["items"])
            report["external_referrals"] = sum(1 for row in attempted.values() if row["status"]=="external")
            report["other_submissions_today"] = len(sent_today - {
                ident for ident, row in attempted.items() if row["status"] == "confirmed"
            })
            report["employer_groups_attempted"] = len({
                employer_key(row["company"]) for row in attempted.values()
            })
            report["employer_groups_confirmed"] = len({
                employer_key(row["company"]) for row in report["items"] if row["status"] == "confirmed"
            })
        report_version = store.put(key, encode(report), expected=report_version)

    def record(job, status, reason):
        row = {field: getattr(job, field) for field in
               ("url", "title", "company", "location", "experience", "salary")}
        if job.posted:
            row["posted"] = job.posted
        row.update(status=status, reason=reason, source=source_for.get(job.url, ""))
        if (catch_up or extend_age) and job_key(job) in held:
            # Replace an existing row rather than duplicating it in the report.
            old = held.pop(job_key(job))
            if extend_age:
                old.clear()
            old.update(row)
            return old
        report["items"].append(row)
        return row

    def refresh_history():
        """Positive evidence can reconcile a held job. A missing row cannot disprove it."""
        nonlocal version
        if not live or not hasattr(site, "sent_today") or expired():
            return
        observed = site.sent_today()
        if not isinstance(observed, set) or not all(
                isinstance(ident, str) and re.fullmatch(r"\d{8,16}", ident) for ident in observed):
            raise Blocked("Could not verify today's application IDs.")
        excluded.update(observed & earlier)
        observed = observed - earlier
        sent_today.update(observed)
        changed = False
        for ident in attempted.keys() & getattr(site, "external_history", set()):
            # A web job can show "Applied" on the listing when the account history
            # identifies only a referral. The employer must confirm that separately.
            row = attempted[ident]
            if row["status"] == "external":
                continue
            row.update(status="external", reason="Naukri lists this job on an external website. Check the employer site.")
            row.pop("reserved", None)
            row.pop("history_verified", None)
            sent_today.discard(ident)
            ledger[ident].update(status="review", external=True)
            ledger[ident].pop("reserved", None)
            changed = True
        for ident in attempted.keys() & observed:
            row = attempted[ident]
            if row["status"] in {"review", "uncertain"}:
                row["status"] = ledger[ident]["status"] = "confirmed"
                row["reason"] = "Verified today's submission by job ID in Naukri Application History."
                row.pop("reserved", None)
                ledger[ident].pop("reserved", None)
                changed = True
            if row["status"] == "confirmed":
                row["history_verified"] = True
        if changed:
            version = store.put("history.json", encode(ledger), expected=version)

    try:
        data = pdf_data(store, account)
        answers = {"total_years": cfg["filters"]["experience_years"]}
        saved, _ = store.get("screening.toml")
        if saved:
            answers.update(tomllib.loads(saved.decode("utf-8-sig")))
        if cfg["filters"].get("restrict_locations"):
            # Filter only answers the applicant has separately authorized.
            answers.update(restrict_locations=True, preferred_move_only=True,
                           allowed_work_locations=list(cfg["filters"]["preferred_locations"]))
        answers["total_years"] = cfg["filters"]["experience_years"]
        ledger_raw, version = store.get("history.json")
        saved_ledger = json.loads(ledger_raw) if ledger_raw else {}
        if not isinstance(saved_ledger, dict) or not all(
                isinstance(e, dict) and e.get("status") in {"confirmed", "review", "already", "uncertain"}
                for e in saved_ledger.values()):
            raise Blocked("Invalid application history. Restore it before continuing.")
        ledger = saved_ledger
        if extend_age and any(ledger.get(i, {}).get("day") != day for i in attempted):
            raise Blocked("Application history and the original report disagree.")
        if live:
            yesterday = (start.date() - timedelta(days=1)).isoformat()
            raw_previous, _ = store.get(f"runs/{yesterday}.json")
            try:
                previous_report = json.loads(raw_previous) if raw_previous else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                previous_report = None  # No extra exclusions without readable evidence.
            earlier = earlier_submissions(day, ledger, previous_report)
            excluded.update(sent_today & earlier)
            sent_today.difference_update(earlier)
        seen_postings = {v["fingerprint"] for v in ledger.values() if v.get("fingerprint")}
        with TemporaryDirectory() as folder, ExitStack() as browsers:
            # Only repeat read-only checks before the first upload. Keep this run's
            # date reservation, time budget and history through one human sign-in.
            while True:
                try:
                    raw, session_version = store.get("session.json")
                    if not raw:
                        raise LoginRequired("No Naukri session. Sign in once with the local login command.")
                    state = restricted_state(json.loads(raw))
                    if not state["cookies"] and not state["origins"]:
                        raise LoginRequired("Empty Naukri session. Run login again.")
                    site, context = browsers.enter_context(browser_factory(state, opts))
                    site.screening_profile = answers
                    site.manual_check = manual
                    site.expired = expired
                    existing = site.check_profile(account["name"])
                    if existing != account["resume"]:
                        raise Blocked("Attached résumé has a different name. Review it before any upload.")
                    if not prior:
                        refresh_history()
                        if live and slots_used(day, ledger, sent_today) >= target:
                            raise Blocked("Today's application budget is already used. No new applications attempted.")
                    break
                except LoginRequired:
                    if (not live or not renew_login or prior or catch_up or extend_age or expired()
                            or report.get("login_prompted")):
                        raise
                    browsers.close()
                    report["login_prompted"] = True
                    if not renew_login(expired):
                        report["login_declined"] = True
                        raise
                    if expired():
                        raise Blocked("The run window ended during sign-in. No upload was attempted.")
                    report["login_renewed"] = True
            if prior:
                ident = job_key(prior)
                entry = ledger.get(ident, {})
                if (entry.get("day") != day or entry.get("status") != "uncertain"
                        or expired() or not site.resume_after_confirmation(report, prior, account["resume"])):
                    raise Blocked("Prior attempt is still unverified. No application retried.")
                row = report["items"][-1]
                row["status"] = entry["status"] = "confirmed"
                row["reason"] = "The original job is now marked Applied by Naukri."
                report["state"] = "running"
                report["errors"].pop()
                report.pop("finished", None)
                report["continued"] = start.isoformat()
                report["resume_hash"] = account["sha256"]
                save()  # Atomically claim the previous report before any new submission.
                version = store.put("history.json", encode(ledger), expected=version)
                refresh_history()
            elif catch_up or extend_age:
                anchors = [item for ident, item in attempted.items()
                           if item.get("history_verified") and item["status"] == "confirmed"
                           and ledger.get(ident, {}).get("day") == day
                           and ledger[ident].get("status") == "confirmed" and ident in sent_today]
                if not anchors or expired() or not any(site.resume_after_confirmation(
                        report, Job(url=item["url"], title=item["title"], company=item["company"]),
                        account["resume"]) for item in reversed(anchors)):
                    raise Blocked("The verified upload or earlier application could not be reconfirmed.")
                save()
            elif live:
                path = Path(folder) / account["resume"]
                path.write_bytes(data)
                if expired():
                    raise Blocked("Outside the scheduled window before upload.")
                report["resume"] = "attempting upload"
                save()
                proof = site.refresh_resume(path)
                if not proof:
                    raise Blocked("No upload confirmation.")
                report["resume"] = "verified"
                save()

            queue = {}
            held = {}
            restored = set()
            if extend_age:
                for row in report["items"]:
                    if not _age_recheck(row):
                        continue
                    card = Job(**{k: row.get(k, "") for k in (
                        "url", "title", "company", "location", "experience", "salary", "posted")})
                    ident = job_key(card)
                    processed.remove(ident)
                    queue[ident], held[ident] = card, row
                    restored.add(ident)
                    source_for[card.url] = row.get("source", "")
                    if row["status"] == "skip":
                        row.update(status="deferred", reason="Not yet rechecked under the wider posting age limit.")
                report["age_candidates"] = len(restored)
            familiar = set()
            previous_roles = set()
            def role_identity(r):
                return (employer_key(r["company"]), words(r["title"]))
            if catch_up:
                for row in (previous_report or {}).get("items", []):
                    if row.get("attempted") or row.get("status") == "confirmed":
                        previous_roles.add(role_identity(row))
                        if row.get("status") == "confirmed":
                            familiar.add(employer_key(row["company"]))
                for row in report["items"]:
                    if row["status"] == "deferred" and not row.get("attempted"):
                        ident = job_key(Job(url=row["url"]))
                        held[ident] = row
                        # A relative label from a previous session is no longer current.
                        queue[ident] = Job(**{
                            k:row[k] for k in ("url", "title", "company", "location", "experience", "salary")})
                        source_for[row["url"]] = row.get("source", "Morning shortlist")
                        processed.discard(ident)
            active_sources = set()
            last_ids = {}
            def collect(label, listings):
                added = {}
                returned = set()
                report["sources"].setdefault(label, 0)
                try:
                    for card in listings:
                        if expired():
                            report["errors"].append("Search time budget reached.")
                            break
                        ident = job_key(card)
                        returned.add(ident)
                        if ident in queue or ident in processed:
                            if ident in restored and card.posted:
                                # This ID is already scheduled with the saved batch.
                                source_for[card.url] = held[ident].get("source", label)
                                queue[ident] = card
                                restored.discard(ident)
                            elif ident in held and not queue[ident].posted and card.posted:
                                queue[ident] = card
                            continue
                        source = label
                        if label == "Recommended":
                            tabs = getattr(site, "recommendation_tabs", {})
                            tab = tabs.get(ident) if isinstance(tabs, dict) else None
                            if tab:
                                source = f"Recommended / {tab}"
                        source_for[card.url] = source
                        report["sources"][source] = report["sources"].get(source, 0) + 1
                        queue[ident] = card
                        added[ident] = card
                except Blocked:
                    raise
                except SiteError as exc:
                    report["errors"].append(f"{label} — {safe_failure(exc)}")

                if returned and last_ids.get(label) != returned:
                    active_sources.add(label)
                last_ids[label] = returned
                if live:
                    report["unique_results"] = len(queue.keys() | processed)
                    save()
                return added

            more_pages = []
            plan = list(search_plan(opts, cfg["filters"], live=live))
            if catch_up:
                # Search deeper in the targeted queries after the recommendation pass.
                more_pages = [(label, phrase, 1, settings) for label, phrase, _, settings in plan
                              if "whole_years" in settings]
            def keyword_cards():
                # Collect and rank the initial keyword queries together.
                batch = {}
                for label, phrase, pages, settings in plan:
                    if expired():
                        report["errors"].append("Search time budget reached.")
                        break
                    batch.update(collect(label, site.search(phrase, pages, **settings)))
                    if (live and label in active_sources and "whole_years" in settings and
                            pages < opts.get("expansion_last_page", 0)):
                        more_pages.append((label, phrase, pages + 1, settings))
                return batch

            filters = dict(cfg["filters"])
            if "official_notice_days" in answers:
                filters["official_notice_days"] = answers["official_notice_days"]
            rounds = CompanyTurns(1 if catch_up else opts.get("max_per_employer", 2), report["items"])
            recognised = set(attempted)
            if catch_up or extend_age:
                for row in report["items"]:
                    ident = job_key(Job(url=row["url"]))
                    if ident in sent_today and ident not in recognised:
                        rounds.reserve(row["company"], row["title"])
                        recognised.add(ident)

            def include_manual_employers():
                # When a manual application is also in the results, use its visible
                # title and employer to avoid selecting another similar role there.
                for ident in (sent_today & queue.keys()) - recognised:
                    card = queue[ident]
                    rounds.reserve(card.company, card.title)
                    recognised.add(ident)

            def full():
                if live:
                    return slots_used(day, ledger, sent_today) >= target
                return sum(map(len, rounds.titles.values())) >= target

            # One queue across sources. Only fresh, top-location, primary matches
            # from named employers can run before the other searches have drained.
            # All second/third roles in the fresh tier precede the older tier.
            pending = []
            tabs = {}
            sequence = 0

            def priority(card, job, band, turn, score, action, as_of):
                city = location_rank(job.location, filters["preferred_locations"]) if filters.get("restrict_locations") else 0
                strength = (java_priority(*role_evidence(job, filters), filters)
                            if filters.get("require_java") and not filters.get("custom_titles") else 2)
                preferred = filters.get("preferred_age_hours", 72)
                tier = 0
                if "max_age_days" in filters:
                    age = posting_age_hours(card.posted, job.posted, as_of)
                    if band == "fallback":
                        # Complete each older day across all sources before going
                        # further back. Coarse ages must stay behind fresh posts.
                        tier = max(preferred // 24 + 1, math.ceil((age or 0) / 24))
                else:
                    # Older configs used seconds only to sort recent listings.
                    age = posting_age(job.posted, as_of)
                    if age is not None and age > 3600 * preferred:
                        age = None
                name = employer_key(job.company)
                source = source_for.get(job.url, "")
                tab = tabs.setdefault(source, len(tabs)) if source.startswith("Recommended") else 100
                return (tier, turn, name in familiar or name == "(undisclosed)",
                        city if city is not None else 100, -strength, age if age is not None else float("inf"),
                        tab, {"apply": 0, "review": 1, "skip": 2}[action], -score)

            def enqueue(ident, card, *, checked=None, turn=1, band=None, decision=None):
                nonlocal sequence
                job = checked or card
                as_of = clock()
                band = band or age_band(job.posted, as_of, filters)
                d = decision or evaluate(job, filters)
                if observations is not None and checked is None and ident not in restored:
                    observations[card.url] = (card, "card", d.score)
                sequence += 1
                key = priority(card, job, band, turn, d.score, d.action, as_of)
                heapq.heappush(pending, (key, sequence, ident, card, checked, turn, band))

            def drain(batch=None):
                nonlocal since_check
                if batch is not None:
                    for ident, card in batch.items():
                        enqueue(ident, card)
                fallback_started = False
                while pending:
                    key = pending[0][0]
                    if batch is not None and key[:5] != (0, 1, False, 0, -2):
                        return
                    if key[0] and not fallback_started and live and since_check:
                        # Reconcile direct applications and employer-site redirects
                        # before deciding how much of the older tier is needed.
                        refresh_history()
                        include_manual_employers()
                        since_check = 0
                        save()
                    fallback_started = fallback_started or bool(key[0])
                    yield heapq.heappop(pending)

            def expanded_searches():
                remaining = more_pages
                last = opts.get("expansion_last_page", 0)
                while remaining:
                    following = []
                    for label, phrase, first, settings in remaining:
                        if expired() or full():
                            return
                        if pending and deadline - time.monotonic() <= min(900, duration / 5):
                            return  # Reserve time for the fresh and fallback queues.
                        size = min(2, last - first + 1)
                        active_sources.discard(label)
                        added = collect(label, site.search(phrase, size, first_page=first, **settings))
                        include_manual_employers()
                        if label in active_sources and first + size <= last:
                            following.append((label, phrase, first + size, settings))
                        yield from drain(added)
                    remaining = following

            def in_employer_order():
                nonlocal since_check
                if opts.get("recommended", False) and not expired() and not full():
                    # History uses the feeds tab too. Finish collecting before applying.
                    feeds = collect("Recommended", site.recommended())
                    include_manual_employers()
                    yield from drain(feeds)
                    if live and since_check:
                        refresh_history()
                        include_manual_employers()
                        since_check = 0
                        save()
                if not full() and not expired():
                    batch = {ident: queue[ident] for ident in held} if catch_up else keyword_cards()
                    if extend_age:
                        batch.update((ident, queue[ident]) for ident in held)
                    include_manual_employers()
                    yield from drain(batch)
                yield from expanded_searches()
                yield from drain()

            verified_details = report.get("verified_details", 0) if catch_up or extend_age else 0
            detail_failures = 0
            since_check = 0
            for key_order, _, ident, card, checked, turn, band in in_employer_order():
                if expired():
                    report["errors"].append("Daily window or time budget reached. Search was partial.")
                    break
                if catch_up and full():
                    break
                if ident in processed:
                    continue
                if band == "expired":
                    record(card, "skip", "Posting age exceeds the configured maximum.")
                    continue
                if band == "fallback" and full():
                    if extend_age and ident in held and held[ident]["status"] == "review":
                        continue  # Preserve outstanding manual checks and company-site links.
                    record(checked or card, "deferred", "Daily submission budget reached before older listings.")
                    continue
                if turn > 1:
                    choice = rounds.plan(checked.company, checked.title, True)
                    if choice not in {"second", "third"} or full():
                        record(checked, "deferred", "Daily employer or application limit reached.")
                        continue
                    if choice == "third" and turn == 2:
                        enqueue(ident, card, checked=checked, turn=3, band=band)
                        continue
                if ident in ledger:
                    record(card, "duplicate", "A prior attempt is already recorded.")
                    continue
                if ident in earlier:
                    record(card, "already", "This listing was in a previous day's Naukri Application History.")
                    continue
                if ident in sent_today:
                    record(card, "already", "This listing appears in today's Naukri Application History.")
                    continue
                if catch_up:
                    name = employer_key(card.company)
                    if name in rounds.titles or name == "(undisclosed)":
                        record(card, "deferred", "A different named employer is required for this catch-up.")
                        continue
                    if (name, words(card.title)) in previous_roles:
                        record(card, "duplicate", "Same employer and role title as a previous attempt.")
                        continue
                if experience_excluded(card.experience, filters):
                    record(card, "skip", "Experience range excludes the candidate.")
                    continue
                card_decision = evaluate(card, filters)
                if card.location and card_decision.reason.startswith("Location is outside"):
                    record(card, "skip", card_decision.reason)
                    continue
                if card_decision.reason.startswith((
                        "Salary ceiling", "Advertised pay", "Experience range excludes", "Overseas location",
                        "Experience range extends beyond", "Experience range starts below",
                        "Job title is outside", "Title indicates a different",
                        "Listing gives a wider experience")):
                    record(card, "skip", card_decision.reason)
                    continue
                # Read qualified cards even when salary is missing. Only a detail page
                # reliably identifies company-site applications. Never follow that link.
                try:
                    # A saved timestamp can guide ordering but cannot authorize
                    # Apply. Obtain the current posting date from the live page.
                    live_card = replace(card, posted="") if ident in restored else card
                    job = site.details(live_card)
                    if job_key(job) != ident or not job.title.strip() or not job.company.strip():
                        raise SiteError("Could not verify the employer and job ID.")
                except Blocked:
                    raise
                except SiteError as exc:
                    record(card, "review", safe_failure(exc))
                    detail_failures += 1
                    if detail_failures >= 5:
                        raise Blocked("Repeated job page verification failures. Check site layout.")
                    continue
                detail_failures = 0
                if observations is not None and job.status != "closed":
                    observations[job.url] = (job, "description", 0)
                if checked is not None and job != checked:
                    record(job, "review", "Listing changed before the next employer pass.")
                    continue
                if checked is None and job.status in ("direct", "already", "external") and job.description:
                    verified_details += 1
                    if live and verified_details % 15 == 0:
                        report["verified_details"] = verified_details
                        save()
                if job.status in ("already", "closed"):
                    record(job, job.status, "No new application is possible.")
                    continue
                # Check dates before any reservation, application, or employer-site referral.
                event = event_decision(job, start.date(), card)
                if event:
                    record(job, event.action, event.reason)
                    continue
                resolved = posting_band(live_card.posted, job.posted, clock(), filters)
                if resolved == "expired":
                    record(job, "skip", "Posting age exceeds the configured maximum.")
                    continue
                if experience_excluded(job.experience, filters):
                    record(job, "skip", "Experience range excludes the candidate.")
                    continue
                if job.status == "external" or (live and ident in getattr(site,"external_history",set())):
                    external = evaluate_external(job, filters)
                    if observations is not None:
                        observations[job.url] = (job, "description", external.score)
                    if resolved == "unknown" and external.action == "review":
                        record(job, "review", "Verify posting age before applying on the employer website.")
                        continue
                    record(job, "external" if external.action == "review" else "skip", external.reason)
                    continue
                result = evaluate(job, filters)
                if observations is not None:
                    observations[job.url] = (job, "description", result.score)
                if result.action != "apply":
                    hide = result.reason.startswith(("Experience range extends beyond",
                                                     "Listing gives a wider", "Experience range starts below"))
                    record(job, "skip" if hide else result.action, result.reason)
                    continue
                if catch_up and (employer_key(job.company) != employer_key(card.company)
                                 or employer_key(job.company) in rounds.titles
                                 or (employer_key(job.company), words(job.title)) in previous_roles):
                    record(job, "deferred", "Could not verify a distinct job and employer.")
                    continue
                if job.status != "direct" or not job.description:
                    record(job, "review", "No verified direct application available.")
                    continue
                fingerprint = signature(job)
                if fingerprint in seen_postings:
                    record(job, "duplicate", "Identical employer, title, location and description.")
                    continue
                if resolved == "unknown":
                    record(job, "review", "Posting age could not be verified.")
                    continue
                choice = rounds.plan(job.company, job.title, turn > 1)
                if choice in {"same_role", "limit"}:
                    reason = ("Same role at this employer already selected today." if choice == "same_role"
                              else "Daily employer limit reached.")
                    record(job, "deferred", reason)
                    continue
                if choice == "wait":
                    enqueue(ident, card, checked=job, turn=2, band=resolved, decision=result)
                    continue
                # A card may omit important details or show a younger posting.
                # Reopen deferred jobs and check them again before reserving a slot.
                if priority(card, job, resolved, turn, result.score, result.action, clock())[:5] > key_order[:5]:
                    enqueue(ident, card, checked=job, turn=turn, band=resolved, decision=result)
                    continue
                if full():
                    record(job, "deferred", "Daily submission budget reached.")
                    continue
                if not live:
                    seen_postings.add(fingerprint)
                    rounds.reserve(job.company, job.title)
                    record(job, "eligible", result.reason)["employer_pass"] = choice
                    continue
                if report["resume"] != "verified" or expired():
                    raise Blocked("Stopped before Apply. Check résumé status and time window.")
                # A relative age isn't part of Job equality. Check the fresh DOM
                # immediately before the click, even on repeats or manual runs.
                site.posting_allowed = lambda current, first=live_card.posted, tier=resolved: (
                    posting_band(first, current.posted, clock(), filters) == tier)
                # Commit a reservation before touching Apply. On a crash, never click the same job again.
                row = record(job, "uncertain", "Attempt started. Check Applied Jobs before any retry.")
                row.update(attempted=True, employer_pass=choice)
                row["posting_band"] = resolved
                attempted[ident] = row
                recognised.add(ident)
                rounds.reserve(job.company, job.title)
                seen_postings.add(fingerprint)
                entry = {"day": day, "status": "uncertain", "fingerprint": fingerprint}
                ledger[ident] = entry
                version = store.put("history.json", encode(ledger), expected=version)
                report["clicks"] += 1
                save()
                outcome = site.apply(job)
                if getattr(outcome, "answered", 0):
                    row["answered"] = outcome.answered
                    report["answered"] = report.get("answered", 0) + outcome.answered
                if outcome.status not in {"confirmed", "already", "review", "uncertain"}:
                    raise Blocked("Unknown submission state. Check Applied Jobs.")
                entry["status"] = row["status"] = outcome.status
                row["reason"] = outcome.reason
                if outcome.status == "review" and submission_slot(outcome.status, outcome.reason):
                    entry["reserved"] = row["reserved"] = True
                version = store.put("history.json", encode(ledger), expected=version)
                save()
                since_check += 1
                if outcome.status != "confirmed" or since_check >= 5 or full():
                    refresh_history()
                    include_manual_employers()
                    since_check = 0
                    save()
                if row["status"] == "uncertain":
                    raise Blocked("No clear Apply confirmation. Check Naukri history before continuing.")
            if since_check:
                refresh_history()
            if not queue:
                raise Blocked("No readable search results. Verify Naukri access and page layout.")
            report["unique_results"] = len(queue.keys() | processed)
            report["verified_details"] = verified_details
            if not live:
                report["employer_groups_attempted"] = len(rounds.titles)
            # On manual continuation the previous job may no longer appear in search.
            if len(report["items"]) == report["unique_results"]:
                report["sources"] = dict(Counter(row["source"] for row in report["items"]))
            if not live and not verified_details and not (report["items"] and all(
                    row["status"] == "skip" for row in report["items"])):
                raise Blocked("Preview could not verify a full listing. Check the search results.")
            new_state = restricted_state(context.storage_state())
            if not new_state["cookies"] and not new_state["origins"]:
                raise LoginRequired("Session lost during run. Renew the session.")
            session_version = store.put("session.json", encode(new_state), expected=session_version)
        report["state"] = "partial" if report["errors"] else "complete"
    except Exception as exc:
        report["state"] = "blocked"
        if isinstance(exc, LoginRequired):
            report["login_required"] = True
        if isinstance(exc, Blocked) and "quota is exhausted" in str(exc):
            report["quota_reached"] = True
        report["errors"].append(safe_failure(exc))
    report["finished"] = clock().astimezone(IST).isoformat()
    save()
    store.put("latest.json", encode(report))
    if not live and report["state"] == "complete":
        store.put("preview-ok.json", encode({"valid": True, "settings_id": preview_settings,
                                            "session_generation": session_version,
                                            "finished": report["finished"]}))
    return report
