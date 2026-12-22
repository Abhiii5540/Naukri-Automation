"""Show where listings dropped out and which recommendation tabs produced applications."""
from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from datetime import date

from .report import _CSS, _cell, _html, _text, _time, _url


def group(row):
    status, reason = row.get("status"), _text(row.get("reason"))
    if status == "skip":
        if reason.startswith("Posting age"):
            return "Posting age"
        if reason.startswith("Expired recruitment event."):
            return "Expired event"
        if "experience" in reason.lower():
            return "Experience"
        if reason.startswith(("Salary", "Advertised pay")):
            return "Pay"
        if "india" in reason.lower() or "location" in reason.lower():
            return "Location"
        return "Role or technology"
    if status == "review":
        if row.get("attempted") or reason.startswith("Screening"):
            return "Unfinished application"
        return "Review before applying"
    return {"external": "Company website", "deferred": "Deferred", "duplicate": "Duplicate or prior attempt",
            "already": "Already applied", "eligible": "Direct match", "closed": "Closed",
            "confirmed": "Confirmed", "uncertain": "Unconfirmed"}.get(status, "Other")


def _feed(row):
    source = _text(row.get("source"))
    if source == "Recommended":
        return "Recommended"
    if source.startswith("Recommended / "):
        return source.removeprefix("Recommended / ")
    return "Keyword searches" if source else "Source unavailable"


def _recommendation(row):
    return _text(row.get("source")).startswith("Recommended")


def _export(rows):
    buf = io.StringIO(newline="")
    out = csv.writer(buf)
    out.writerow(["Source", "Outcome", "Reason", "Company", "Role", "Experience", "Pay", "Location",
                  "Attempted", "Job ID", "Listing"])
    for row in rows:
        link = _url(row)
        out.writerow(_cell(x) for x in (row.get("source"), group(row), row.get("reason"), row.get("company"),
                      row.get("title"), row.get("experience"), row.get("salary") or "Undisclosed",
                      row.get("location"), "Yes" if row.get("attempted") or row.get("status") == "confirmed" else "No",
                      link.rsplit("-",1)[-1], link))
    return buf.getvalue().encode("utf-8-sig")


_STYLES = """
table{width:100%;border-collapse:collapse;font-size:14px;text-align:right;font-variant-numeric:tabular-nums}
th,td{padding:10px 16px;border-top:1px solid #e4ebf1;vertical-align:top}
th:first-child,td:first-child{text-align:left;overflow-wrap:anywhere}
td:first-child{min-width:145px}th{background:#f1f6f9;color:#405b70}
tbody tr:hover{background:#f1fcfa}tfoot{font-weight:bold;background:#e5f6f2}
.scroll{overflow-x:auto}details{padding:12px 0 0}summary{cursor:pointer;font-weight:600;color:#065f57;padding:0 20px 12px}
details[open] summary{color:#162e43}.head{overflow-wrap:anywhere}
header a{color:#a4f5e0}.nav{margin-top:16px;display:flex;flex-wrap:wrap;gap:8px 25px}
.nav a{font-weight:600}.small{font-size:13px;color:#587084;margin-top:15px}
.bar{margin-top:6px;height:5px;background:#e1eaf0;border-radius:5px;display:block;max-width:340px}
.bar i{display:block;height:100%;background:#138476;border-radius:5px}
@media(max-width:620px){th,td{padding:9px 10px}table{font-size:13px}td:first-child{min-width:120px}}
"""


def _table(heads, body, total=""):
    header = "".join(f'<th scope="col">{_html(label)}</th>' for label in heads)
    footer = f"<tfoot>{total}</tfoot>" if total else ""
    return f'<div class="scroll"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody>{footer}</table></div>'


def _cells(values):
    return "<tr>" + "".join(f"<td>{_html(v)}</td>" for v in values) + "</tr>"


def render_breakdown(report, sheet):
    preview = report["mode"] == "preview"
    day = date.fromisoformat(report["day"])
    rows = report.get("items", [])
    feeds = defaultdict(list)
    breakdown = defaultdict(list)
    for row in rows:
        feeds[_feed(row)].append(row)
        breakdown[group(row)].append(row)
    end_label = "Direct match" if preview else "Confirmed"
    matches = breakdown.get(end_label, [])
    recommended = sum(1 for r in rows if _recommendation(r))
    from_feeds = sum(1 for r in matches if _recommendation(r))
    result = ("direct match" if len(matches)==1 else "direct matches") if preview else (
        "confirmed application" if len(matches)==1 else "confirmed applications")
    heading = "Recommendation check" if preview else "Application filters"
    checked = _time(report.get("checked"))
    sub = (f"Read-only check at {checked} IST. No applications were sent. Availability can change." if preview
           else "One recorded outcome per job ID. An opening can fail several checks. Only the first recorded reason is counted.")
    stats = ((len(rows), "Listings reviewed"), (recommended, "From recommendations"),
             (from_feeds, "Matches from tabs" if preview else "Confirmed from tabs"),
             (len(matches), "Direct matches" if preview else "Total confirmed"))
    cards = "".join(f'<div><b>{v:,}</b>{label}</div>' for v,label in stats)
    nav = "" if preview else f'<a href="{day}.html">Full run report</a><a href="daily.html">Daily dashboard</a>'
    html = [f"""<!doctype html><html lang="en-IN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>{heading} · {day}</title><style>{_CSS}{_STYLES}</style></head>
<body><main><header><span class="brand">Naukri / {heading} · {day:%d %b %Y}</span>
<h1>{len(matches):,} {result} from {len(rows):,} listings</h1>
<p class="meta">{sub}</p><nav class="nav"><a href="{_html(sheet)}">Open all decisions in Excel</a>{nav}</nav></header>
<div class="stats">{cards}</div>"""]
    def feed_line(name, items):
        c = Counter(group(i) for i in items)
        return _cells((name,len(items),c["Experience"],c["Role or technology"],c["Pay"],c["Company website"],
                       sum(i.get("attempted") or i["status"]=="confirmed" for i in items),c[end_label]))
    feed_table = _table(("First source","Unique","Experience","Role / skills","Pay","External","Attempted",end_label),
                        "".join(feed_line(name,items) for name,items in feeds.items()),feed_line("All",rows))
    html.append(f"""<section><div class="head"><h2>Results by source</h2>
<p>Overlapping listings count once, under the first source that found them. The experience, role and pay columns show exclusions.
Attempts can also end in a referral or an unfinished questionnaire.</p></div>{feed_table}</section>""")
    order = sorted(breakdown, key=lambda key: -len(breakdown[key]))
    scale = max((len(v) for v in breakdown.values()),default=1)
    body = []
    for key in order:
        n = len(breakdown[key])
        m = sum(_recommendation(i) for i in breakdown[key])
        body.append(f'<tr><td>{key}<span class="bar"><i style="width:{100*n/scale:.2f}%"></i></span></td>'
                    f'<td>{m:,}</td><td>{n-m:,}</td><td><strong>{n:,}</strong></td></tr>')
    summary = _table(("Outcome","Recommendations","Other sources","Total"),"".join(body),
                     _cells(("All listings",recommended,len(rows)-recommended,len(rows))))
    html.append(f'<section><div class="head"><h2>Where the listings went</h2>'
                f'<p>Only {end_label.lower()} rows contribute to the headline. Deferred jobs may not have had a full eligibility check.</p></div>{summary}</section>')
    html.append('<section><div class="head"><h2>Exact reasons</h2><p>Expand a category for the recorded decisions. '
                'The spreadsheet includes the employer, title, experience, advertised pay and listing link for each job.</p></div>')
    for key in order:
        if key in (end_label, "Unfinished application"):
            continue
        reasons = Counter(_text(row.get("reason")) or "Reason unavailable" for row in breakdown[key])
        expanded = " open" if key in {"Role or technology", "Experience"} else ""
        detail = _table(("Recorded reason","Jobs"),"".join(_cells((reason,num)) for reason,num in reasons.most_common()))
        html.append(f'<details{expanded}><summary>{key} · {len(breakdown[key]):,}</summary>{detail}</details>')
    html.append("</section>")
    if "Experience" in breakdown:
        ranges = Counter(_text(r.get("experience")) or "No range displayed" for r in breakdown["Experience"]
                         if _text(r.get("reason")).startswith("Experience range excludes"))
        if ranges:
            detail = _table(("Advertised experience","Jobs"),"".join(_cells(pair) for pair in ranges.most_common()))
            html.append(f'<section><div class="head"><h2>Experience ranges excluded</h2><p>{sum(ranges.values()):,} '
                        f'jobs failed the range check. Conflicts in the description are counted separately.</p></div>{detail}</section>')
    if "Unfinished application" in breakdown:
        pending = "".join(_cells((r.get("company"),_text(r.get("reason")).removeprefix("Screening needs review. ")))
                          for r in breakdown["Unfinished application"])
        html.append('<section><div class="head"><h2>Unfinished applications</h2><p>These are the prompts from this run. '
                    'A form can stop even with a saved answer. A saved response does not resubmit an application.</p></div>'
                    + _table(("Employer","Question or error"),pending) + "</section>")
    if preview and matches:
        lines=[]
        for r in matches:
            name=_html(r.get("company"))
            if _url(r):
                name=f'<a href="{_html(_url(r))}" rel="noopener noreferrer" target="_blank">{name}</a>'
            lines.append(f'<tr><td>{name}</td><td>{_html(r.get("title"))}</td><td>{_html(r.get("experience"))}</td>'
                         f'<td>{_html(_feed(r))}</td></tr>')
        html.append('<section><div class="head"><h2>Potential direct applications</h2><p>These passed the listing checks. '
                    'Employer limits, screening questions and job availability still apply.</p></div>'
                    +_table(("Employer","Role","Experience","First tab"),"".join(lines))+'</section>')
    html.append('</main></body></html>')
    return '\n'.join(html)


def publish_breakdown(report, dest):
    day = date.fromisoformat(report["day"]).isoformat()
    key = day + ("-recommendation-check" if report["mode"] == "preview" else "-filters")
    sheet = key + ".csv"
    content = _export(report.get("items", []))
    try:
        dest.put(sheet, content)
    except PermissionError:
        sheet = key + "-new.csv"
        dest.put(sheet, content)
    dest.put(key + ".html", render_breakdown(report, sheet).encode("utf-8"))
