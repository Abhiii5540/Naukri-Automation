"""Local, self-contained morning report and manual application list."""

import csv
import io
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from html import escape

from .companies import employer_key
from .matching import _clean, _listed_salary, experience_excluded

_IST = timezone(timedelta(hours=5, minutes=30))
_LISTING = re.compile(r"https://www\.naukri\.com/job-listings-(?:[\w,().&+~-]|%[a-fA-F0-9]{2})+-[0-9]{8,16}", re.ASCII)
_INVISIBLE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_DEFAULTS = {"experience_years": 3.5, "target_min_years": 3, "target_max_years": 5, "minimum_lpa": 18}


def _text(value) -> str:
    return " ".join(_INVISIBLE.sub(" ", str(value if value is not None else "")).split())


def _html(value) -> str:
    return escape(_text(value))


def _url(row):
    value = row.get("url") or ""
    return value if isinstance(value, str) and _LISTING.fullmatch(value) else ""


def _display_date(day):
    try:
        d = date.fromisoformat(day)
        return f"{d:%A}, {d.day} {d:%B %Y}"
    except (ValueError, TypeError):
        return "Date unavailable"


def _time(iso):
    try:
        t = datetime.fromisoformat(iso)
    except (ValueError, TypeError):
        return ""
    t = t.astimezone(_IST) if t.tzinfo else t
    return t.strftime("%I:%M %p").lstrip("0")


def _sessions(report, total):
    """Represent an explicit follow-up separately from the morning run."""
    periods = dict(started=_time(report.get("started")), finished=_time(report.get("finished")))
    catchup = _time(report.get("catchup_started"))
    if report.get("mode") != "daily" or not catchup:
        return periods
    periods.update(morning_finished=_time(report.get("morning_finished")), catchup_started=catchup)
    morning = report.get("morning_confirmed")
    if type(morning) is int and 0 <= morning <= total:
        periods.update(morning_confirmed=morning, catchup_confirmed=total - morning)
    return periods


def _periods(record):
    def period(start, end):
        times = " – ".join(_html(record[key]) for key in (start, end) if record.get(key))
        return f"{times} IST" if times else ""

    if not record.get("catchup_started"):
        one = period("started", "finished")
        return [one] if one else []
    result = []
    for name, start, end, field in (
            ("Morning", "started", "morning_finished", "morning_confirmed"),
            ("Catch-up", "catchup_started", "finished", "catchup_confirmed")):
        count = f" · {int(record[field])} confirmed" if field in record else ""
        result.append(f"{name} · {period(start, end)}{count}")
    return result


def _morning_note(report):
    if not report.get("catchup_started"):
        return ""
    active = report.get("errors", [])
    return " ".join(_text(e) for e in report.get("morning_errors", []) if e and e not in active)


def _rows(report):
    # Show only actionable rows, even if the report also records rejected cards.
    preview = report.get("mode") == "preview"
    groups = {"external": [], "review": [], "deferred": [], "eligible" if preview else "confirmed": []}
    if not preview:
        groups["uncertain"] = []
    filters = {**_DEFAULTS, **report.get("filters", {})}
    minimum = Decimal(str(filters["minimum_lpa"]))
    for row in report.get("items", []):
        status = row.get("status")
        if status not in groups:
            continue
        reason = _text(row.get("reason"))
        issue, _ = _listed_salary(_clean(row.get("salary")), minimum, filters)
        if status in ("external", "review", "eligible"):
            if (experience_excluded(row.get("experience", ""), filters)
                    or "higher experience requirement" in reason.lower()
                    or issue and issue.action == "skip"):
                continue
        note = reason.replace("Employer website requires manual application.", "").strip()
        if issue and status != "uncertain":
            note = note.replace(issue.reason, "").strip()
        groups[status].append((row, issue.reason if issue else "", note))
    return groups


def _companies(rows):
    names = {}
    for row, _, _ in rows:
        name = _text(row.get("company"))
        if name:
            k = employer_key(name)
            first, count = names.get(k, (name, 0))
            names[k] = first, count + 1
    return sorted(names.values(), key=lambda pair: (-pair[1], pair[0].casefold()))


def _cell(value):
    # Protect all fields, including company and title, when opened in Excel.
    text = _text(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) else text


def company_csv(report: dict) -> bytes:
    """UTF-8 with BOM. Each external vacancy has its own row and Naukri link."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["Date (IST)", "Company", "Role", "Naukri listing", "Location",
                     "Experience", "Advertised pay", "Pay check", "Source", "Notes"])
    for row, flag, note in _rows(report)["external"]:
        writer.writerow(_cell(v) for v in (
            report.get("day"), row.get("company"), row.get("title"), _url(row),
            row.get("location"), row.get("experience"), row.get("salary") or "Undisclosed",
            flag or "Minimum met", row.get("source"), note,
        ))
    return out.getvalue().encode("utf-8-sig")


def screening_groups(report: dict):
    """Consolidate repeat prompts for review without changing any application."""
    from .screening import _skill
    groups = {}
    for row in report.get("items", []):
        message = _text(row.get("reason", ""))
        if row.get("status") != "review" or not message.startswith("Screening"):
            continue
        q = message.removeprefix("Screening needs review. ")
        for flag in ("Ambiguous screening controls.", "Additional form or consent needs review.",
                     "Unrecognized screening input.", "Unverified reply buttons."):
            q = q.removeprefix(flag+" ")
        key = re.sub(r"^(?:q(?:uestion)?\s*)?\d{1,2}[.):]\s+", "", q.casefold())
        key = re.sub(r"\s*\(mandatory\)$", "", key).rstrip(" ?.:")
        skill = re.fullmatch(
            r"how many years of (?:hands-on )?experience (?:do you have )?(?:in|with|as) (.{1,110})",
            key)
        if skill:
            key = "years in " + _skill(skill[1])
        group = groups.setdefault(key, {"question":q, "items":[]})
        group["items"].append(row)
    return sorted(groups.values(), key=lambda g:(-len(g["items"]),g["question"].casefold()))


def questions_csv(report: dict) -> bytes:
    """One row per distinct prompt. The local answer file is never copied here."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["Date (IST)", "Unfinished question or issue", "Listings", "Employers"])
    for group in screening_groups(report):
        names = sorted({r.get("company") or "Undisclosed" for r in group["items"]},key=str.casefold)
        writer.writerow(_cell(v) for v in (
            report.get("day"), group["question"], len(group["items"]), ", ".join(names)))
    return out.getvalue().encode("utf-8-sig")


def applications_csv(report: dict) -> bytes:
    """One row per confirmed application. Keep unverified forms out of this export."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["Date (IST)", "Employer", "Role", "Naukri listing", "Location",
                     "Experience", "Advertised pay", "Pay check", "Source", "Evidence", "Job ID"])
    for row, flag, note in sorted(_rows(report).get("confirmed", []),
                                  key=lambda x: employer_key(x[0].get("company", ""))):
        writer.writerow(_cell(v) for v in (
            report.get("day"), row.get("company"), row.get("title"), _url(row),
            row.get("location"), row.get("experience"), row.get("salary") or "Undisclosed",
            flag or "Minimum met", row.get("source"),
            "Application history" if row.get("history_verified") else (note or "Naukri confirmation"),
            _url(row).rsplit("-", 1)[-1],
        ))
    return out.getvalue().encode("utf-8-sig")


def manual_review_txt(report: dict) -> bytes:
    """Dated, standalone checklist in UTF-8 for Windows Notepad."""
    def clean(value):
        # Only the verified job URL below should become a clickable link.
        return re.sub(r"(?:https?://|www\.)\S+", "[link omitted]", _text(value), flags=re.I)

    def identity(row):
        link = _url(row)
        if link:
            return link.rsplit("-", 1)[-1]
        return tuple(_text(row.get(k)).casefold() for k in ("company", "title", "location", "reason"))

    # Do not re-evaluate saved review decisions against current or historical
    # filters. A flagged attempt needs a status check even if the pay changed.
    rows = report.get("items", [])
    seen = {identity(r) for r in rows if r.get("status") in {"already", "confirmed"} and _url(r)}
    checks, forms, other, external = [], [], [], []
    for row in rows:
        if row.get("status") == "uncertain" or row.get("status") == "review" and row.get("reserved"):
            checks.append(row)
        elif row.get("status") == "review":
            needs_form = _text(row.get("reason")).startswith("Screening")
            (forms if needs_form else other).append(row)
    external.extend(row for row, _, _ in _rows(report)["external"])

    def unique(group):
        result = []
        for row in sorted(group, key=lambda r: (not r.get("attempted"), clean(r.get("company")).casefold(),
                                                clean(r.get("title")).casefold())):
            key = identity(row)
            if key not in seen:
                seen.add(key)
                result.append(row)
        return result

    checks, forms, other, external = map(unique, (checks, forms, other, external))
    total = len(checks) + len(forms) + len(other)
    lines = [
        "NAUKRI  |  Manual review  |  " + _display_date(report.get("day")) + " (IST)",
        f"Needs review · {total}     Employer-site openings · {len(external)}",
        "",
    ]
    if report.get("state") in {"partial", "blocked", "running"}:
        lines.extend(["This run was incomplete. Check the daily report for details.", ""])
    if total:
        lines.extend(["Check application history before retrying any attempted job.",
                      "https://www.naukri.com/myapply/historypage", ""])
    else:
        lines.extend(["No Naukri listings were flagged for review.", ""])

    def section(heading, group, hint):
        if not group:
            return
        lines.extend([f"{heading} ({len(group)})", hint, ""])
        for number, row in enumerate(group, 1):
            name = clean(row.get("company")) or "Employer unavailable"
            role = clean(row.get("title")) or "Role unavailable"
            details = (clean(row.get("location")), clean(row.get("experience")),
                       clean(row.get("salary")) or "Pay undisclosed")
            lines.extend([f"{number}. {name} — {role}", "   " + " · ".join(filter(None, details))])
            if row.get("posted"):
                lines.append("   Posted (as shown during this run) · " + clean(row["posted"]))
            if group is not external:
                reason = clean(row.get("reason")) or "Review the listing before applying."
                lines.append("   " + reason)
                if row.get("attempted") or row.get("reserved") or row.get("status") == "uncertain":
                    lines.append("   Attempt recorded. Verify the submission before continuing.")
            lines.extend(["   " + (_url(row) or "Listing link unavailable"), ""])

    section("CHECK APPLICATION STATUS", checks, "These submissions are unconfirmed.")
    section("UNFINISHED RECRUITER QUESTIONS", forms, "Review the prompt and complete any outstanding steps.")
    section("REVIEW BEFORE APPLYING", other, "Check the requirements or details flagged below.")
    section("APPLY ON EMPLOYER WEBSITES", external,
            "Open the Naukri listing and follow the employer link. Confirm pay before applying.")
    return "\r\n".join(lines).encode("utf-8-sig")


_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f3f6f8;color:#172e42;font:15px/1.48 'Segoe UI',Arial,sans-serif}
main{max-width:1120px;margin:auto;padding:32px 28px 48px}
header,section,.stats{border:1px solid #dce4eb;border-radius:16px;background:#fff;overflow:hidden}
header{padding:27px 30px;color:#fff;background:#12324b;border-color:#12324b}
.flex,.meta,.counts,.sources{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px}
.flex{justify-content:space-between}
.brand,.eyebrow{font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:700}
.brand{color:#87e5d2}
h1,h2,p{margin:0}
h1{letter-spacing:-.03em;font-size:clamp(24px,4vw,33px);line-height:1.2;margin:13px 0}
h2{font-size:20px;line-height:1.3}
.badge,.chip{font-weight:600;font-size:13px;border-radius:18px;display:inline-block;padding:4px 11px}
.badge{background:#d8f7ed;color:#075d53}
.warn{background:#ffefcd;color:#89500b}
.meta{color:#d4e3ed;font-size:14px}
.stats{margin:16px 0;display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:#dce4eb}
.stats>div{padding:16px 22px;background:white;color:#476074;font-weight:500}
.stats b{display:block;color:#142f46;font-size:28px;line-height:1.3;font-variant-numeric:tabular-nums}
.stats>div:first-child{background:#e5f6f2;color:#11655f}
.stats>div:first-child b{color:#085e56}
section{margin-top:16px}
.head{padding:20px 24px 17px}
.head p,.empty,.sources{color:#52697d;font-size:14px}
.head p{margin-top:5px}
.eyebrow{color:#0a7167;margin-bottom:4px;letter-spacing:.08em}
.alert{padding:18px 24px;background:#fff8ea;border-color:#ecd8ae;color:#77440a}
.alert h2{font-size:18px}
.alert ul{padding-left:19px;margin:6px 0}
.job,.empty{border-top:1px solid #e3eaf0;padding:16px 24px}
.job{display:grid;grid-template-columns:1.3fr 1fr 1fr 142px;align-items:center;gap:7px 16px}
.job>div{min-width:0}
.job strong{font-size:16px}
.job span,.job strong,.job small{display:block}
.job small{font-size:13px;color:#52697d;margin-top:3px}
.job .caution{font-weight:600;color:#965407}
a{color:#065f57;text-decoration:underline;text-underline-offset:3px}
a:focus-visible{outline:3px solid #e5ab2f;outline-offset:3px}
.link a{font-size:14px;font-weight:600;display:block;padding:8px 11px;border-radius:8px;
background:#e5f6f2;text-align:center;text-decoration:none}
.link a:hover{background:#ccefe6}
.link small{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:11px}
.job .note{grid-column:1/-1;color:#415d70;font-size:14px}
.counts{margin-top:12px;gap:6px}
.chip{background:#edf3f7;color:#28485f}
.sources{padding:20px 4px 0;gap:4px 15px}
.job,.counts,.alert,.sources{overflow-wrap:anywhere}
@media(max-width:780px){
  main{padding:16px 12px 32px}.stats{grid-template-columns:1fr 1fr}
  header,.head,.job,.empty,.alert{padding:16px}.stats>div{padding:12px 14px;font-size:14px}
  .job{grid-template-columns:1fr 1fr;align-items:start}
  .job>div:first-child,.job .link{grid-column:1/-1}
  .link a{text-align:left}.link small{font-size:12px}
}
@media print{
  @page{margin:12mm}body{font-size:10pt;background:#fff}main{padding:0}
  header,section,.stats,.job,.alert{background:#fff;color:#111;border-color:#bbb;overflow:visible}
  header,.head,.job,.empty,.alert{padding:10px}
  header *, .meta,.brand,.badge,.chip,.stats>div,.link a,.job small,.job strong{color:#111;background:#fff}
  .job,.head,header,.stats,.alert{break-inside:avoid}
  .head{break-after:avoid}
  .stats{grid-template-columns:repeat(4,1fr)}
  .stats>div{padding:8px;font-size:10pt}.stats b{font-size:15pt}
  .job{grid-template-columns:1.3fr 1fr 1fr;gap:3px 12px}
  .job>div:first-child{grid-column:auto}.job .link{grid-column:1/-1}
  .link a{padding:0;text-align:left;font-size:9pt;text-decoration:underline}
  .link small{white-space:normal;overflow-wrap:anywhere;font-size:8pt}
}
"""


def _listing(row, flag, note):
    link = escape(_url(row))
    company = _html(row.get("company")) or "Company unavailable"
    title = _html(row.get("title")) or "Role unavailable"
    location = _html(row.get("location")) or "Location unlisted"
    years = _html(row.get("experience")) or "Experience unlisted"
    pay = _html(row.get("salary")) or "Pay undisclosed"
    source = _html(row.get("source"))
    source_line = f"<small>{source}</small>" if source else ""
    if row.get("posted"):
        source_line += f'<small>Posted (as shown during this run) · {_html(row["posted"])}</small>'
    if row.get("answered"):
        source_line += f'<small>Screening answers sent \u00b7 {_html(row["answered"])}</small>'
    flag_line = f'<small class="caution">{_html(flag)}</small>' if flag else ""
    if row.get("match"):
        from .score_report import basis, scores
        rule, semantic, hybrid = scores(row)
        def points(value):
            return "—" if value is None else f"{value:g}"
        source_line += (f'<small><b>Rule {points(rule)}/109 · Semantic {points(semantic)}/100'
                        f' · Hybrid {points(hybrid)}/100</b> · {_html(basis(row))}</small>')
    note_line = f'<p class="note">{_html(note)}</p>' if note else ""
    if row.get("status") == "confirmed" and row.get("history_verified"):
        note_line = '<p class="note">Verified in Naukri Application History.</p>'
    anchor = (f'<a href="{link}" target="_blank" rel="noopener noreferrer" '
              f'aria-label="Open {company} listing on Naukri">Open Naukri ↗</a>'
              f'<small title="{link}">Job ID {link.rsplit("-", 1)[-1]}</small>') if link else "<small>Link unavailable</small>"
    return (f'<article class="job"><div><strong>{company}</strong><span>{title}</span>{source_line}</div>'
            f'<div>{location}<small>{years}</small></div><div>{pay}{flag_line}</div>'
            f'<div class="link">{anchor}</div>{note_line}</article>')


def _section(title, hint, rows, *, confirmed=False):
    summary = ""
    if confirmed and rows:
        chips = "".join(f'<span class="chip">{escape(name)} · {count}</span>'
                        for name, count in _companies(rows))
        summary = f'<div class="counts">{chips}</div>'
    content = "".join(_listing(*values) for values in rows)
    return (f'<section><div class="head"><h2>{title} ({len(rows)})</h2><p>{hint}</p>'
            f'{summary}</div>{content}</section>')


def _errors(report):
    errors = [_text(e) for e in report.get("errors", []) if e]
    if not errors and report.get("state") != "blocked":
        return ""
    auth = any(re.search(r"sign[ -]?in|log[ -]?in|session|captcha|\botp\b", e, re.I) for e in errors)
    heading = "Check your Naukri sign-in" if auth else "Run needs attention"
    if report.get("quota_reached"):
        heading = "Daily application limit reached"
    hint = ("<p>Open Renew-login.cmd in the app folder and complete verification in Chrome. A read-only preview follows.</p>"
            if auth else "")
    details = "".join(f"<li>{escape(e)}</li>" for e in dict.fromkeys(errors))
    return f'<section class="alert"><h2>{heading}</h2><ul>{details}</ul>{hint}</section>'


def render(report: dict, *, manual_review_name: str = "") -> str:
    """Return a complete HTML document. No scripts or remote resources."""
    groups = _rows(report)
    preview = report.get("mode") == "preview"
    mode = "Search preview" if preview else "Daily applications"
    if report.get("trigger") == "manual" and not preview and not report.get("catchup_started"):
        mode = "One-time applications"
    day = _display_date(report.get("day"))
    state = report.get("state")
    label = {"complete": "Complete", "partial": "Partial results", "blocked": "Stopped",
             "running": "In progress", "duplicate": "Already run",
             "outside_window": "Outside run window"}.get(state, "Unknown status")
    if report.get("quota_reached"):
        label = "Daily limit reached"
    badge = "badge" if state == "complete" else "badge warn"
    if not preview and state == "complete" and report.get("submission_target") and not report.get("quota_reached"):
        under = len(groups["confirmed"]) < report["submission_target"]
        label = "Below target" if under else "Target reached"
        badge = "badge warn" if under else "badge"
    meta = _periods(_sessions(report, len(groups.get("confirmed", []))))
    if preview:
        meta.append("Read only. No résumé upload or applications.")
    else:
        upload = {"verified": "Résumé upload verified", "pending": "Résumé upload pending",
                  "attempting upload": "Résumé upload unconfirmed"}.get(report.get("resume"))
        if upload:
            meta.append(upload)
        if "clicks" in report:
            openings = report.get("reopened_forms", 0)
            if openings:
                meta.append(f'Jobs attempted \u00b7 {max(0, int(report["clicks"]) - int(openings))}')
                meta.append(f'Questionnaires reopened \u00b7 {_html(openings)}')
            else:
                meta.append(f'Apply attempts \u00b7 {_html(report["clicks"])}')
    if report.get("answered"):
        meta.append(f'Screening answers sent \u00b7 {_html(report["answered"])}')
    if report.get("questions_skipped"):
        meta.append(f'Questions skipped \u00b7 {_html(report["questions_skipped"])}')
    if not preview:
        confirmed_groups = _companies(groups["confirmed"])
        named = sum(1 for name, _ in confirmed_groups if employer_key(name) != "(undisclosed)")
        meta.append(f'Named employers reached \u00b7 {named}')
        if report.get("submission_target") or report.get("shortlist_started"):
            target = report.get("submission_target", 50)
            meta.append(f'Submissions \u00b7 {len(groups["confirmed"])} of {_html(target)}')
            if report.get("external_referrals"):
                meta.append(f'External referrals \u00b7 {_html(report["external_referrals"])}')
            other = report.get("other_submissions_today", 0)
            if other:
                meta.append(f'Other submissions seen today \u00b7 {_html(other)}')
            held = report.get("submission_slots_used", 0) - len(groups["confirmed"]) - other
            if held > 0:
                meta.append(f'Unverified slots reserved \u00b7 {held}')
    if "employer_groups_attempted" in report:
        count = report["employer_groups_attempted"]
        meta.append(f'Employer groups selected \u00b7 {_html(count)}')
    metadata = "".join(f"<span>{v}</span>" for v in meta)
    direct = groups["eligible" if preview else "confirmed"]
    external = groups["external"]
    review, uncertain = groups["review"], groups.get("uncertain", [])
    metrics = [(len(external), "Company site roles"), (len(direct), "Eligible on Naukri" if preview else "Confirmed"),
               (len(review) + len(uncertain), "Needs review"), (report.get("unique_results", "—"), "Unique listings")]
    if not preview:
        metrics[0], metrics[1] = metrics[1], metrics[0]
    stats = "".join(f"<div><b>{_html(n)}</b>{name}</div>" for n, name in metrics)
    parts = [f"""<!doctype html>
<html lang="en-IN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>Naukri · {mode} · {day}</title><style>{_CSS}</style></head>
<body><main><header><div class="flex"><span class="brand">Naukri / {mode}</span>
<span class="{badge}">{label}</span></div><h1>{day}</h1><div class="meta">{metadata}</div></header>
{_errors(report)}<div class="stats">{stats}</div>"""]
    n = len(_companies(external))
    hint = (f'{n} {"company" if n == 1 else "companies"}. Open each Naukri listing and follow “Apply on company website”.'
            if external else "No company-site roles to show from this search.")
    external_section = _section("Apply on company websites", hint, external)
    if not preview:
        checklist = ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}-manual-review(?:-new)?\.txt", manual_review_name):
            checklist = f'<a href="{manual_review_name}">Manual review (TXT)</a>'
        parts.append('<nav class="sources"><a href="daily.html">All daily totals</a>'
                     '<a href="https://www.naukri.com/myapply/historypage" target="_blank" '
                     'rel="noopener noreferrer">Check Naukri Application History</a>'
                     f'{checklist}<a href="#companies">Company site roles</a></nav>')
        if report.get("score_exports"):
            from .score_report import score_link
            info = report["score_exports"]
            record = dict(day=report["day"], comparison=info)
            links = " ".join([score_link(record, label="Compare all jobs"),
                              score_link(record, "csv", "Match scores CSV")])
            note = ("Historical estimate from saved fields and titles only. "
                    "Original scores and full descriptions were not saved." if info.get("limited") else
                    "Hybrid uses 60% résumé similarity and 40% normalized rule points. "
                    "A dash means no score was available.")
            parts.append(f'<section><div class="head"><h2>Match scores · Comparison only</h2>'
                         f'<p>{_html(info.get("reason") or note)} Application decisions are unchanged.</p>'
                         f'<nav class="sources">{links}</nav></div></section>')
        morning_note = _morning_note(report)
        if morning_note:
            parts.append(f'<p class="sources"><strong>Morning run</strong> {_html(morning_note)}</p>')
        if report.get("history_note"):
            parts.append(f'<p class="sources">{_html(report["history_note"])}</p>')
    if uncertain:
        parts.append(_section("Check application status", "Check Applied Jobs on Naukri before retrying.", uncertain))
    if preview:
        parts.append(_section("Eligible for direct application", "These openings passed the filters in this preview.", direct))
    else:
        hint = ("Only verified submissions are counted. Multiple roles at one employer count toward the daily application limit." if direct else "No submissions were verified during this run.")
        parts.append(_section("Confirmed applications", hint, direct, confirmed=True))
    if review:
        questions = [r for r in review if r[0].get("reason", "").startswith("Screening")]
        other = [r for r in review if r not in questions]
        if questions:
            parts.append(_section("Unfinished recruiter questions",
                                  "Open the listing to finish. Check Applied Jobs before submitting.", questions))
        if other:
            parts.append(_section("Review separately", "Check the flagged details before applying.", other))
    parts.append('<div id="companies">' + external_section + '</div>')
    if groups["deferred"]:
        parts.append(_section("Held for another day",
                              "New employers come first. A second or third role must involve different work. "
                              "Held jobs can be reconsidered if they appear again.", groups["deferred"]))
    excluded = {}
    for item in report.get("items", []):
        status = item.get("status")
        if status not in {"skip", "duplicate", "already", "closed"}:
            continue
        reason = _text(item.get("reason")).lower()
        if status != "skip":
            category = {"duplicate": "Duplicate", "already": "Already applied", "closed": "Closed"}[status]
        elif "experience" in reason:
            category = "Experience"
        elif "salary" in reason or "advertised pay" in reason:
            category = "Salary"
        elif "location" in reason or "india" in reason or "overseas" in reason:
            category = "Location"
        else:
            category = "Role or skills"
        excluded[category] = excluded.get(category, 0) + 1
    if excluded:
        entries = "".join(f"<span>{name} · {count}</span>" for name, count in
                          sorted(excluded.items(), key=lambda item: -item[1]))
        parts.append(f'<footer class="sources"><strong>Why jobs were skipped</strong>{entries}</footer>')
    sources = report.get("sources") or {}
    if (report.get("items") and len(report["items"]) == report.get("unique_results")
            and all(r.get("source") for r in report["items"])):
        from collections import Counter
        sources = dict(Counter(r["source"] for r in report["items"]))
    if sources:
        entries = "".join(f"<span>{_html(name)} · {_html(count)}</span>" for name, count in sources.items())
        parts.append(f'<footer class="sources"><strong>Search results by source</strong>{entries}</footer>')
    parts.append("</main></body></html>")
    return "\n".join(parts)
