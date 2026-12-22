"""One scheduled run. Persist the date and each attempt *before* side effects."""
from __future__ import annotations

import hashlib
import json
import re
import time
import tomllib
from collections import Counter
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .companies import CompanyTurns, employer_key, words
from .matching import evaluate, evaluate_external, experience_excluded
from .models import Blocked, Job, LoginRequired, SiteError
from .recency import freshness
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
    if not (a["name"].strip() and re.fullmatch(r"[\w][\w .()-]{0,129}\.pdf", a["resume"], re.I)
            and not re.fullmatch(r"(?:con|prn|nul|aux|com[0-9]|lpt[0-9])\..*", a["resume"], re.I)
            and re.fullmatch(r"[a-fA-F0-9]{64}", a["sha256"])):
        raise ValueError("Invalid résumé or profile settings")
    if not (0 < f["minimum_lpa"] <= f["preferred_lpa"] <= f["preferred_max_lpa"]
            and 0 <= f["target_min_years"] <= f["experience_years"] <= 30
            and f["experience_years"] <= f["target_max_years"]
            and r["queries"] and all(isinstance(q, str) and q.strip() for q in r["queries"])
            and r.get("max_per_employer", 2) in (1, 2, 3)
            and isinstance(f.get("allow_wider_experience", False), bool)
            and isinstance(f.get("range_years", []), list)
            and all(type(v) is int and 0 <= v <= 30 for v in f.get("range_years", []))
            and all(isinstance(f.get(k, []), list) and all(isinstance(v, str) and v.strip()
                    for v in f.get(k, [])) for k in ("custom_titles", "custom_skills", "exclude_titles"))
            and (not f.get("custom_skills") or f.get("custom_titles"))
            and isinstance(f.get("broad_role_matching", False), bool)
            and isinstance(f.get("bare_salary_ranges_lpa", False), bool)
            and isinstance(f.get("allow_exact_years", []), list)
            and all(type(v) is int and 0 <= v <= 60 for v in f.get("allow_exact_years", []))
            and type(submission_target(r)) is int and 1 <= submission_target(r) <= 50
            and 1 <= r["max_minutes"] <= 240
            and all(isinstance(q, str) and q.strip() for q in r.get("additional_queries", []))
            and 0 <= r.get("experience_pages_per_query", 0) <= 5
            and 1 <= r.get("priority_pages", 1) <= 5
            and 0 <= r.get("expansion_last_page", 0) <= 20
            and 0 <= r.get("salary_pages_per_query", 0) <= 10
            and 1 <= r["pages_per_query"] <= 20 and 5 <= r["timeout_seconds"] <= 60):
        raise ValueError("Invalid search or run settings")


def settings_id(store, cfg):
    """A preview must cover the actual candidate, filters and screening answers."""
    answers = store.get("screening.toml")[0]
    return hashlib.sha256(encode(cfg) + b"\0" + answers).hexdigest()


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


def run(store, cfg, browser_factory, *, live, clock=now, manual_day=None,
        resume_after_check=False, catch_up=False, renew_login=None, observations=None):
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
    if catch_up:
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
        try:
            report_version = store.put(key, encode(report), expected=0)
        except Conflict:
            return {"state": "duplicate", "day": day}
    else:
        store.put("preview-ok.json", encode({"valid": False}))
        preview_settings = settings_id(store, cfg)
    opts, account = cfg["run"], cfg["account"]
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
        if catch_up and job_key(job) in held:
            # Replace only a previously deferred row. Unvisited rows stay in the report.
            old = held.pop(job_key(job))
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
        answers["total_years"] = cfg["filters"]["experience_years"]
        ledger_raw, version = store.get("history.json")
        saved_ledger = json.loads(ledger_raw) if ledger_raw else {}
        if not isinstance(saved_ledger, dict) or not all(
                isinstance(e, dict) and e.get("status") in {"confirmed", "review", "already", "uncertain"}
                for e in saved_ledger.values()):
            raise Blocked("Invalid application history. Restore it before continuing.")
        ledger = saved_ledger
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
                    if (not live or not renew_login or prior or catch_up or expired()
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
            elif catch_up:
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
                        queue[ident] = Job(posted=row.get("posted", ""), **{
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
                        if ident in queue or (catch_up and ident in processed):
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
                # Only start a search if recommendations left capacity. Rank the first
                # batch across the keyword queries, without moving it ahead of the feeds.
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
            alternatives = []
            unnamed = []
            recognised = set(attempted)
            if catch_up:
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

            def first_choices(batch, *, recommended=False):
                as_of = clock()
                tab_order = {}
                def priority(pair):
                    card = pair[1]
                    tab = tab_order.setdefault(source_for[card.url], len(tab_order)) if recommended else 0
                    d = evaluate(card, filters)
                    if observations is not None:
                        # Read-only copies for the report. Never feed model results into sorting.
                        observations[card.url] = (card, "card", d.score)
                    return (freshness(card.posted, as_of), -tab,
                            {"apply": 2, "review": 1, "skip": 0}[d.action], d.score)

                # A confidential posting cannot prove we have reached a new
                # company. Try named employers across all sources before it.
                for ident, card in sorted(batch.items(), key=priority, reverse=True):
                    if employer_key(card.company) == "(undisclosed)":
                        unnamed.append((ident, card, None))
                    else:
                        yield ident, card, None

            def expanded_searches():
                # Do not fetch pages beyond the initial set unless there are still
                # slots to fill. Rotate through the terms in two-page batches.
                remaining = more_pages
                last = opts.get("expansion_last_page", 0)
                while remaining:
                    following = []
                    for label, phrase, first, settings in remaining:
                        if expired() or full():
                            return
                        if (alternatives or unnamed) and deadline - time.monotonic() <= min(240, duration / 5):
                            return  # Leave time to recheck distinct roles already found.
                        size = min(2, last - first + 1)
                        # An entire page can duplicate the feeds or an earlier keyword.
                        # Advance if the site returned results, even if none were new.
                        active_sources.discard(label)
                        added = collect(label, site.search(phrase, size, first_page=first, **settings))
                        include_manual_employers()
                        if label in active_sources and first + size <= last:
                            following.append((label, phrase, first + size, settings))
                        yield from first_choices(added)
                    remaining = following

            def in_employer_order():
                # Prefer a new employer even when a familiar employer has a
                # stronger second match. Try every second before any third.
                nonlocal since_check
                held_cards = dict(queue) if catch_up else {}
                if opts.get("recommended", False) and not expired() and not full():
                    # Drain the feeds before opening any listing. History reuses this
                    # browser tab, so an Apply must never interrupt a tab iterator.
                    feeds = collect("Recommended", site.recommended())
                    include_manual_employers()
                    yield from first_choices(feeds, recommended=True)
                    if live and since_check:
                        refresh_history()
                        include_manual_employers()
                        since_check = 0
                        save()
                if catch_up:
                    # Allow individual, recently advertised roles at familiar employers
                    # only after fresh employers. Every attempt has a different employer.
                    fallback = []
                    def fresh(items):
                        for item in items:
                            if employer_key(item[1].company) in familiar:
                                fallback.append(item)
                            else:
                                yield item
                    include_manual_employers()
                    if not full() and not expired():
                        yield from fresh(first_choices(held_cards))
                    yield from fresh(expanded_searches())
                    yield from fallback
                    for _, card, _ in unnamed:
                        record(card, "deferred", "Employer undisclosed. A distinct company could not be verified.")
                    return
                if not full() and not expired():
                    batch = keyword_cards()
                    include_manual_employers()
                    yield from first_choices(batch)
                yield from expanded_searches()
                yield from unnamed
                thirds = []
                confirmed = {employer_key(row["company"]) for row in report["items"]
                             if row["status"] == "confirmed"}
                as_of = clock()
                def rank(item):
                    return (employer_key(item[3].company) in confirmed,
                            -freshness(item[3].posted, as_of), -item[0])
                for _, ident, card, checked in sorted(alternatives, key=rank):
                    if rounds.plan(checked.company, checked.title, True) == "third":
                        thirds.append((ident, card, checked))
                        continue
                    yield ident, card, checked
                yield from thirds

            verified_details = report.get("verified_details", 0) if catch_up else 0
            detail_failures = 0
            since_check = 0
            for ident, card, checked in in_employer_order():
                if expired():
                    report["errors"].append("Daily window or time budget reached. Search was partial.")
                    break
                if catch_up and full():
                    break
                if ident in processed:
                    continue
                if checked is not None:
                    choice = rounds.plan(checked.company, checked.title, True)
                    if choice not in {"second", "third"} or full():
                        record(checked, "deferred", "Daily employer or application limit reached.")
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
                    job = site.details(card)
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
                if experience_excluded(job.experience, filters):
                    record(job, "skip", "Experience range excludes the candidate.")
                    continue
                if job.status == "external" or (live and ident in getattr(site,"external_history",set())):
                    external = evaluate_external(job, filters)
                    if observations is not None:
                        observations[job.url] = (job, "description", external.score)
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
                choice = rounds.plan(job.company, job.title, checked is not None)
                if choice in {"same_role", "limit"}:
                    reason = ("Same role at this employer already selected today." if choice == "same_role"
                              else "Daily employer limit reached.")
                    record(job, "deferred", reason)
                    continue
                if choice == "wait":
                    alternatives.append((result.score, ident, card, job))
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
                # Commit a reservation before touching Apply. On a crash, never click the same job again.
                row = record(job, "uncertain", "Attempt started. Check Applied Jobs before any retry.")
                row.update(attempted=True, employer_pass=choice)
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
            if not live and not verified_details:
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
