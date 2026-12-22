"""Read-only résumé comparison. Only compact scores and skill labels reach the dashboard."""

from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import date

from .breakdown import group
from .report import _CSS, _cell, _display_date, _html, _text, _url


_COLUMNS = (("rule", "Rule", 109), ("semantic", "Semantic", 100), ("hybrid", "Hybrid", 100))
_SOURCE = {"card": "Job card snippet", "title": "Title only", "description": "Description"}
_OUTCOMES = {"confirmed": "Confirmed", "review": "Review", "uncertain": "Review",
             "external": "Employer websites", "skip": "Skipped"}
_HEADER = tuple(f"{label} / {limit}" for _, label, limit in _COLUMNS)
SCORE_HEADINGS = "".join(f'<th scope="col" class="score">{name}</th>' for name in _HEADER)
SCORE_STYLE = """
th.score,td.score{padding:10px 8px;text-align:center;white-space:nowrap;font-variant-numeric:tabular-nums}
td.score{font-weight:600;color:#284964}
td.score.combined{background:#effaf7;color:#086457}
td.score.none{font-weight:400;color:#748592}
@media(max-width:720px){
  td.score{display:inline-block;width:33%;padding:6px 0;vertical-align:top}
  td.score[data-label]::before{content:attr(data-label);display:block;font-size:12px;color:#52697d;font-weight:400}
}
"""


def scores(row):
    """Preserve legitimate zero scores. A missing score is never a zero."""
    match = row.get("match")
    match = match if isinstance(match, dict) else {}
    result = []
    for key, _, limit in _COLUMNS:
        value = match.get(key)
        result.append(value if type(value) in (float, int) and 0 <= value <= limit else None)
    return result


def score_cells(values):
    cells = []
    for label, value, (key, _, _) in zip(_HEADER, values, _COLUMNS):
        style = "none" if value is None else "combined" if key == "hybrid" else ""
        text = "—" if value is None else f"{value:g}" if key == "rule" else f"{value:.1f}"
        cells.append(f'<td class="score {style}" data-label="{label}">{text}</td>')
    return "".join(cells)


def basis(row):
    match = row.get("match")
    source = match.get("source") if isinstance(match, dict) else None
    return _SOURCE.get(source, "Unavailable")


def _skills(row, key):
    names = (row.get("match") or {}).get(key)
    return ", ".join(_text(name) for name in names) if isinstance(names, list) else ""


def _order(entry):
    _, (_, semantic, hybrid) = entry
    return (hybrid if hybrid is not None else -1, semantic if semantic is not None else -1)


def _spreadsheet(day, entries, limited):
    data = io.StringIO(newline="")
    writer = csv.writer(data)
    writer.writerow(("Date (IST)", "Employer", "Role", "Outcome", "Status", *_HEADER,
                     "Text compared", "Score basis", "Preferred skills in both", "Skills not found in résumé text",
                     "Reason", "Location", "Experience", "Pay", "Job ID", "Naukri listing"))
    for row, values in entries:
        link = _url(row)
        writer.writerow(_cell(field) for field in (
            day, row.get("company"), row.get("title"), group(row), row.get("status"), *values,
            basis(row), "Historical estimate" if limited else "Current run",
            _skills(row, "matched"), _skills(row, "gaps"), row.get("reason"),
            row.get("location"), row.get("experience"), row.get("salary"), link.rsplit("-", 1)[-1], link))
    return data.getvalue().encode("utf-8-sig")


def _filters(entries):
    counts = Counter(_OUTCOMES.get(row.get("status"), "Other") for row, _ in entries)
    choices = {"All": len(entries), **counts}
    return "".join(
        f'<input type="radio" name="outcome" id="show-{name.split()[0]}"'
        f'{" checked" if name == "All" else ""}><label for="show-{name.split()[0]}">{name} · {count:,}</label>'
        for name, count in choices.items())


def _listing(row, values):
    link = _url(row)
    title = _html(row.get("title") or "Untitled role")
    if link:
        title = f'<a href="{_html(link)}" target="_blank" rel="noopener noreferrer">{title}</a>'
    label = "Skipped · " + group(row) if row.get("status") == "skip" else group(row)
    reason = _html(row.get("reason"))
    matched, gaps = _skills(row, "matched"), _skills(row, "gaps")
    evidence = f'<small><b>Both</b> · {_html(matched)}</small>' if matched else ""
    if gaps:
        evidence += f'<small class="gap"><b>Check résumé</b> · {_html(gaps)}</small>'
    kind = _OUTCOMES.get(row.get("status"), "Other").split()[0]
    return (f'<tr class="{kind}"><td><b>{title}</b><small>{_html(row.get("company") or "Undisclosed")}</small></td>'
            f'{score_cells(values)}<td><b>{_html(label)}</b><small>{reason}</small></td>'
            f'<td><b>{basis(row)}</b>{evidence}</td></tr>')


_STYLE = """
main{max-width:1250px}
header a{color:#a4f5e0;font-weight:600}
nav{display:flex;flex-wrap:wrap;gap:8px 20px;margin-top:14px}
section.results{overflow:visible}
.results input{position:absolute;clip-path:inset(100%);width:1px;height:1px}
.results label{display:inline-block;font-weight:600;font-size:13px;cursor:pointer;margin:0 0 12px 12px;
 border-radius:20px;background:#edf3f7;padding:7px 12px;color:#28485f}
.results input:focus-visible+label{outline:3px solid #e5ab2f;outline-offset:2px}
.results input:checked+label{background:#085e56;color:#fff}
#show-Confirmed:checked~table tbody tr:not(.Confirmed),#show-Review:checked~table tbody tr:not(.Review),
#show-Employer:checked~table tbody tr:not(.Employer),#show-Skipped:checked~table tbody tr:not(.Skipped),
#show-Other:checked~table tbody tr:not(.Other){display:none}
table{width:100%;border-collapse:collapse;text-align:left;font-size:14px}
th,td{padding:13px 16px;vertical-align:top;overflow-wrap:anywhere;border-top:1px solid #dce4eb}
th{position:sticky;top:0;background:#f1f7f8;color:#355666;font-size:13px}
td:first-child{width:26%}td:last-child{width:23%}
td small{display:block;color:#52697d;font-size:13px;margin-top:3px}
td small.gap{color:#89500b}
tr:hover td{background:#eaf4fc}
.head p{line-height:1.6}
@media(max-width:720px){
  table,tbody,tr,td{display:block}
  thead{position:absolute;clip-path:inset(100%);width:1px;height:1px;overflow:hidden}
  tr{border-top:1px solid #dce4eb;padding:12px 16px}
  td{border:0;padding:5px 0}
  td:first-child,td:last-child{width:auto}
}
@media print{th{position:static}tr{break-inside:avoid}nav{display:none}}
"""


def _coverage(counts):
    return " · ".join(f"{counts[name]:,} {label}" for name, label in (
        (_SOURCE["description"], "with descriptions"), (_SOURCE["card"], "from job cards"),
        (_SOURCE["title"], "from titles only"))
        if counts[name])


def _explain(info):
    if info["limited"]:
        return ('<p><span class="badge warn">Historical estimate</span> Similarity uses titles only. '
                "Rules are recalculated from saved listing fields where possible. "
                "Original scores and full descriptions were not saved.</p>")
    return ""


def _render(day, entries, info, csv_name):
    cards = ((len(entries), "Listings"), (info["rules"], "Rule scores"),
             (info["semantic"], "Semantic scores"), (info["hybrid"], "Hybrid scores"))
    stats = "".join(f'<div><b>{value:,}</b>{name}</div>' for value, name in cards)
    listing = "".join(_listing(row, values) for row, values in entries)
    csv_link = f'<a href="{csv_name}">Download scores CSV</a>' if csv_name else "CSV unavailable"
    return f"""<!doctype html><html lang="en-IN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>Match scores · {day}</title>
<style>{_CSS}{_STYLE}{SCORE_STYLE}</style></head><body><main>
<header><div class="flex"><span class="brand">Naukri / Match scores</span><span class="badge">Comparison only</span></div>
<h1>How closely did the jobs match?</h1>
<div class="meta"><span>{_display_date(day)}</span><span>{_html(info["model"])}</span></div>
<nav><a href="daily.html">Daily dashboard</a><a href="{day}.html">Full run report</a>
<a href="{day}-filters.html">Filter breakdown</a>{csv_link}</nav></header>
<div class="stats">{stats}</div>
<section><div class="head"><h2>Reading the scores</h2>
<p>Only the existing rules controlled applications. Scores measure relevance. They cannot predict a shortlist.</p>
<p><b>Rule</b> shows the matcher's points out of 109. <b>Semantic</b> compares the listing with your résumé using
cosine similarity on a 0–100 scale, with negative values set to zero. <b>Hybrid</b> combines 60% semantic
and 40% rule after scaling the rule score to 100. A dash means no score was available.</p>
{_explain(info)}
<p><b>Text compared</b> · {_html(info["coverage"] or "No listing text scored")}</p>
<p><b>Both</b> lists preferred skills found in the listing and your résumé.
<b>Check résumé</b> highlights preferred skills mentioned only in the listing. You may have experience the résumé text doesn’t mention.</p>
</div></section>
<section class="results"><div class="head"><h2>All listings</h2>
<p>Highest hybrid scores first. Listings without a hybrid score follow in order of semantic similarity.
Compare jobs with similar amounts of text. Outcomes reflect the original run.</p></div>
{_filters(entries)}
<table><thead><tr><th scope="col">Role and employer</th>{SCORE_HEADINGS}
<th scope="col">Outcome</th><th scope="col">Text and skills</th></tr></thead>
<tbody>{listing}</tbody></table></section></main></body></html>"""


def _save(dest, day, extension, data):
    for extra in ("", "-new"):
        name = f"{day}-matches{extra}.{extension}"
        try:
            dest.put(name, data)
            return name
        except PermissionError:
            continue
    return ""


def publish_comparison(report, dest):
    """Write sidecar exports only. Sorting these rows never mutates the worker's list."""
    meta = report["comparison"]
    if meta.get("status") != "ready":
        return {"reason": _text(meta.get("reason") or "The local model was unavailable.")}
    day = date.fromisoformat(report["day"]).isoformat()
    entries = [(row, scores(row)) for row in report.get("items", [])]
    entries.sort(key=_order, reverse=True)
    counts = Counter(basis(row) for row, (_, semantic, _) in entries if semantic is not None)
    info = dict(model=_text(meta.get("model")), limited=bool(meta.get("limited")),
                total=len(entries), rules=sum(rule is not None for _, (rule, _, _) in entries),
                semantic=sum(counts.values()), hybrid=sum(hybrid is not None for _, (_, _, hybrid) in entries),
                coverage=_coverage(counts))
    info["csv"] = _save(dest, day, "csv", _spreadsheet(day, entries, info["limited"]))
    data = _render(day, entries, info, info["csv"]).encode("utf-8")
    info["html"] = _save(dest, day, "html", data)
    return info


def score_link(record, extension="html", label="Match scores"):
    """Limit indexed links to known local filenames for this particular day."""
    name = (record.get("comparison") or {}).get(extension)
    day = date.fromisoformat(record["day"]).isoformat()
    if name in (f"{day}-matches.{extension}", f"{day}-matches-new.{extension}"):
        return f'<a href="{name}">{_html(label)}</a>'
    return ""


def summary(record):
    info = record.get("comparison")
    if not info:
        return ""
    if info.get("reason"):
        return ('<section class="alert"><h2>Score comparison unavailable</h2>'
                f'<p>{_html(info["reason"])} Application decisions were unchanged.</p></section>')
    links = (score_link(record, "html", "Compare all listings") or "Comparison page unavailable",
             score_link(record, "csv", "Match scores CSV") or "Scores CSV unavailable")
    coverage = _html(info["coverage"])
    return f"""<section><div class="head"><div class="flex"><h2>Match scores</h2><span class="badge">Comparison only</span></div>
<p><strong>{int(info["hybrid"]):,} of {int(info["total"]):,}</strong> listings have all three scores.
{coverage}</p>{_explain(info)}
<p>The original rules still decide which jobs receive an application. Semantic measures résumé similarity.
Hybrid combines 60% semantic and 40% rule after scaling both to 100. A dash means no score was available.</p>
<div class="downloads">{links[0]}{links[1]}<a href="#confirmed">Confirmed applications ↓</a></div></div></section>"""
