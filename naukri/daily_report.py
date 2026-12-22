"""Offline daily application dashboard. Index only dated live runs."""
from __future__ import annotations

import csv
import io
import json
from datetime import date

from .companies import employer_key
from .report import _CSS, _cell, _display_date, _html, _morning_note, _periods, _rows, _sessions, _url
from .score_report import (SCORE_HEADINGS, SCORE_STYLE, basis, publish_comparison, score_cells,
                           score_link, scores, summary)
from .storage import LocalStore


_COLUMNS = (
    ("day", "Date (IST)"), ("started", "Start (IST)"), ("finished", "End (IST)"),
    ("run", "Run"), ("resume", "Resume upload"), ("attempts", "Jobs attempted"),
    ("confirmed", "Confirmed by app"), ("target", "Target"), ("employers", "Named employers"),
    ("verified", "Of confirmed in history"), ("other", "Other history entries"),
    ("excluded", "Prior submissions excluded"), ("sites", "Company site roles"),
    ("outcome", "Run result"),
    ("morning_finished", "Morning end (IST)"), ("catchup_started", "Catch-up start (IST)"),
    ("morning_confirmed", "Morning confirmed"), ("catchup_confirmed", "Catch-up confirmed"),
)


def _snapshot(report):
    groups = _rows(report)
    roles = []
    employers = set()
    seen = set()
    for row, _, _ in groups["confirmed"]:
        url = _url(row)
        if url:
            ident = url.rsplit("-", 1)[-1]
            if ident in seen:
                continue
            seen.add(ident)
        name = row.get("company") or "Undisclosed"
        employers.add(employer_key(name))
        roles.append(dict(company=name, title=row.get("title"), url=url,
                          history=bool(row.get("history_verified"))))
        if report.get("comparison"):
            roles[-1]["scores"] = scores(row)
            roles[-1]["basis"] = basis(row)
    employers.discard("(undisclosed)")
    target = report.get("submission_target", 50)
    state = report.get("state")
    if report.get("quota_reached"):
        outcome = "Naukri limit reached"
    elif state == "complete":
        outcome = "Target reached" if len(roles) >= target else "Below target"
    else:
        outcome = {"blocked": "Stopped", "partial": "Partial run",
                   "running": "In progress"}.get(state, "Check report")
    periods = _sessions(report, len(roles))
    run = "Manual" if report.get("trigger") == "manual" else "Scheduled"
    return dict(day=date.fromisoformat(report["day"]).isoformat(), **periods,
                run="Morning and catch-up" if periods.get("catchup_started") else run,
                resume="Verified" if report.get("resume") == "verified" else "Unverified",
                attempts=max(0, report.get("clicks", 0) - report.get("reopened_forms", 0)),
                confirmed=len(roles), target=target, employers=len(employers),
                verified=sum(job["history"] for job in roles),
                other=report.get("other_submissions_today", 0),
                excluded=report.get("prior_history_excluded", 0),
                sites=len(groups["external"]), outcome=outcome, roles=roles,
                explanation=" ".join(report.get("errors", [])[:2]),
                morning_note=_morning_note(report),
                note=report.get("history_note", ""))


def _spreadsheet(days):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow([header for _, header in _COLUMNS])
    for record in days:
        writer.writerow([_cell(record.get(key, "")) for key, _ in _COLUMNS])
    return out.getvalue().encode("utf-8-sig")


_STYLES = """
nav,.downloads{display:flex;gap:12px 20px;flex-wrap:wrap;align-items:center;font-weight:600}
nav{margin:20px 0 0}
nav a{background:#e3faf5;padding:8px 13px;border-radius:8px;text-decoration:none}
nav a+a{background:none;color:#fff;text-decoration:underline;padding:0}
.bar{height:8px;overflow:hidden;border-radius:8px;background:#365670;margin:16px 0 12px}
.bar i{display:block;height:100%;background:#7ce1c8}
table{width:100%;border-collapse:collapse;line-height:1.45;font-variant-numeric:tabular-nums}
th,td{padding:13px 18px;text-align:left;border-top:1px solid #dce4eb}
th{background:#f1f7f8;color:#355666;font-size:13px}
td small{display:block;color:#52697d;font-size:13px}
td a{font-weight:600}
td:nth-child(2){overflow-wrap:anywhere}
.tablebox{overflow:auto}
.head,.alert{overflow-wrap:anywhere}
.head a,.downloads a{font-size:14px}
.downloads{margin-top:12px}
.id{font-variant-numeric:tabular-nums;white-space:nowrap}
.tip{margin-top:8px;color:#465c72}
@media(max-width:720px){
  table,tbody,tr,td{display:block}
  thead{position:absolute;clip-path:inset(100%);width:1px;height:1px;overflow:hidden}
  tr{padding:12px 16px;border-top:1px solid #dce4eb}
  td{border:0;padding:4px 0;overflow-wrap:anywhere}
  td[data-label]::before{content:attr(data-label) "  ";font-size:13px;color:#52697d}
  nav a+a{width:100%}
}
@media print{.tablebox{overflow:visible}tr{break-inside:avoid}nav a+a{color:#12324b}}
"""


def _listing(role, compare=False):
    url = _url(role)
    link = (f'<a class="id" target="_blank" rel="noopener noreferrer" href="{_html(url)}">'
            f'{url.rsplit("-", 1)[-1]}</a>') if url else "Unavailable"
    proof = "Application history" if role["history"] else "Naukri confirmation"
    cells = score_cells(role.get("scores", [None] * 3)) if compare else ""
    source = f'<small>{_html(role["basis"])}</small>' if compare and role.get("basis") else ""
    return (f'<tr><td><strong>{_html(role["company"])}</strong></td><td>{_html(role["title"])}{source}</td>'
            f'{cells}<td data-label="Job ID">{link}</td><td>{proof}</td></tr>')


def _day_row(record):
    day = date.fromisoformat(record["day"])
    key = day.isoformat()
    comparison = score_link(record, label="Scores")
    stamp = f'<small>{_html(record["run"])} · {_html(record["started"])}</small>'
    split = ""
    if record.get("catchup_started"):
        stamp = (f'<small>Morning · {_html(record["started"])}</small>'
                 f'<small>Catch-up · {_html(record["catchup_started"])}</small>')
        if "catchup_confirmed" in record:
            split = (f'<small>Morning · {int(record["morning_confirmed"])}</small>'
                     f'<small>Catch-up · {int(record["catchup_confirmed"])}</small>')
    return f"""<tr><td><a href="{key}.html">{day:%d %b %Y}</a>
    {stamp}</td>
    <td data-label="Confirmed"><strong>{int(record['confirmed'])} / {int(record['target'])}</strong>{split}</td>
    <td data-label="Employers">{int(record['employers'])}</td>
    <td data-label="Other entries">{int(record['other'])}</td>
    <td>{_html(record['outcome'])}<small>Résumé · {_html(record['resume'])}</small></td>
    <td><a href="{key}-applications.csv">Applications</a> · <a href="{key}-company-sites.csv">Company sites</a>{' · ' + comparison if comparison else ''}</td></tr>"""


def _render(days, sheet):
    newest = days[0]
    key = date.fromisoformat(newest["day"]).isoformat()
    count, target = int(newest["confirmed"]), int(newest["target"])
    progress = min(100, max(0, 100 * count / max(1, target)))
    badge = "badge" if count >= target else "badge warn"
    periods = _periods(newest)
    if not newest.get("catchup_started"):
        periods = [" · ".join([_html(newest["run"]), *periods])]
    timing = "".join(f"<span>{period}</span>" for period in periods)
    stats = "".join(f'<div><b>{int(newest[k])}</b>{name}</div>' for k, name in (
        ("employers", "Named employers"), ("attempts", "Jobs attempted"),
        ("verified", "Matched in history"), ("other", "Other history entries")))
    note = (f'<section class="alert"><h2>Run details</h2><p>{_html(newest["explanation"])}</p></section>'
            if newest.get("explanation") else "")
    morning = (f'<p><strong>Morning run</strong> {_html(newest["morning_note"])}</p>'
               if newest.get("morning_note") else "")
    history = "".join(_day_row(record) for record in days)
    compare = bool(newest.get("comparison"))
    headings = SCORE_HEADINGS if compare else ""
    jobs = "".join(_listing(role, compare) for role in sorted(newest["roles"], key=lambda x: x["company"].casefold()))
    if not jobs:
        jobs = f'<tr><td colspan="{7 if compare else 4}">No confirmed applications in this run.</td></tr>'
    detail = f'<p>{_html(newest["note"])}</p>' if newest.get("note") else ""
    return f"""<!doctype html>
<html lang="en-IN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>Naukri · Daily applications</title><style>{_CSS}{_STYLES}{SCORE_STYLE if compare else ""}</style></head>
<body><main><header>
<div class="flex"><span class="brand">Naukri / Daily applications</span><span class="{badge}">{_html(newest['outcome'])}</span></div>
<h1>{count} of {target} applications confirmed</h1>
<div class="meta"><span>{_display_date(key)}</span>{timing}
<span>Résumé upload · {_html(newest['resume'])}</span></div>
<div class="bar" aria-hidden="true"><i style="width:{progress:.2f}%"></i></div>
<nav><a href="{key}.html">Full run report</a>
<a href="https://www.naukri.com/myapply/historypage" target="_blank" rel="noopener noreferrer">Check Naukri history ↗</a>
<a href="{key}-filters.html">Filter breakdown</a>
<a href="{sheet}">Daily totals CSV</a>{score_link(newest)}</nav></header>
<div class="stats">{stats}</div>{note}{summary(newest)}
<section><div class="head"><h2>Daily totals</h2>
<p>Open a date for the full report. Each row combines the day’s runs in India. “Other entries” are additional applications seen on Naukri outside those runs.</p>{morning}</div>
<div class="tablebox"><table><thead><tr><th>Date (IST)</th><th>Confirmed</th><th>Employers</th><th>Other entries</th><th>Result</th><th>Reports</th></tr></thead>
<tbody>{history}</tbody></table></div></section>
<section id="confirmed"><div class="head"><p class="eyebrow">Latest run · {date.fromisoformat(key):%d %b %Y}</p><h2>Confirmed applications ({count})</h2>
<p>In Naukri’s Application History, select <strong>Applies on Naukri</strong>. Match the company, role and the job ID at the end of each listing link.
A “today” label can include a prior date. Company-site links and unfinished forms are excluded.</p>{detail}
<div class="downloads"><a href="{key}-applications.csv">Confirmed jobs CSV</a><a href="{key}-company-sites.csv">Company sites ({int(newest['sites'])})</a>
<a href="{key}-screening-questions.csv">Unfinished questions</a></div></div>
<div class="tablebox"><table><thead><tr><th>Employer</th><th>Role</th>{headings}<th>Job ID</th><th>Evidence</th></tr></thead>
<tbody>{jobs}</tbody></table></div></section>
<p class="tip">This page updates after each live run. Refresh to see the latest saved date. Previews are excluded.</p>
</main></body></html>"""


def update_dashboard(report, dest: LocalStore, *, exports=None):
    """Replace one date at a time. Keep the previous days even if a CSV is open in Excel."""
    if report.get("mode") != "daily":
        return
    snapshot = _snapshot(report)
    if report.get("comparison"):
        try:
            snapshot["comparison"] = exports if exports is not None else publish_comparison(report, dest)
        except Exception:
            # Never suppress the standard dashboard or leak listing data on an optional export error.
            snapshot["comparison"] = {"reason": "Could not publish the comparison files."}
    store_key = "index/days.json"
    raw, version = dest.get(store_key)
    index = json.loads(raw) if raw else {}
    index[snapshot["day"]] = snapshot
    days = [index[day] for day in sorted(index, reverse=True)]
    # Only the latest list of roles is needed here. Dated exports retain the full lists.
    for older in days[1:]:
        for field in ("roles", "explanation", "note", "morning_note"):
            older.pop(field, None)
    sheet = "daily-summary.csv"
    content = _spreadsheet(days)
    dest.put(store_key, json.dumps(index, ensure_ascii=False).encode("utf-8"), expected=version)
    try:
        dest.put(sheet, content)
    except PermissionError:
        sheet = "daily-summary-new.csv"
        dest.put(sheet, content)
    dest.put("daily.html", _render(days, sheet).encode("utf-8"))
