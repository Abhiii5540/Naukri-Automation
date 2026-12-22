"""Opt-in post-run scoring. No browser, application ledger or scheduling APIs."""
from __future__ import annotations

import base64
import json
import subprocess
from datetime import date

from .matcher_files import MODEL, interpreter
from .matching import evaluate, evaluate_external
from .models import Job
from .run import encode, pdf_data

# The current matcher awards up to 40 base +10 location +10 experience
# +20 salary +20 skills +4 Java title +5 full-stack technology points.
RULE_MAX = 109
TIMEOUT = 210


def _infer(root, pdf, filters, texts):
    preferences = {k: filters[k] for k in ("preferred_skills",) if k in filters}
    payload = dict(pdf=base64.b64encode(pdf).decode("ascii"), preferences=preferences, texts=texts)
    # No résumé or listing data in argv, logs or temporary files. Isolate
    # native model failures and bound time even on a laptop without AVX2.
    result = subprocess.run([str(interpreter(root)), "-E", "-s", "-B", "-m", "naukri.embedding_worker"],
                            input=encode(payload), cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            timeout=TIMEOUT, check=True)
    answers = json.loads(result.stdout)
    if not isinstance(answers, list) or len(answers) != len(texts):
        raise ValueError("Missing model output")
    return answers


def _valid_score(value):
    return type(value) in (int, float) and 0 <= value <= 100


def _score(rule, source, output=None):
    rule = rule if type(rule) is int and 0 < rule <= RULE_MAX else None
    result = dict(rule=rule, semantic=None, hybrid=None, matched=[], gaps=[], source=source)
    if output is not None and _valid_score(output.get("semantic")):
        semantic = output["semantic"]
        result["semantic"] = semantic
        if rule is not None:
            result["hybrid"] = round(0.6 * semantic + 0.4 * rule * 100 / RULE_MAX, 1)
        for key in ("matched", "gaps"):
            if isinstance(output.get(key), list):
                result[key] = [s for s in output[key] if isinstance(s, str)]
    return result


def _identity(report):
    return {k: report.get(k) for k in ("started", "day", "resume_hash")}


def _read_scores(store, key, report):
    try:
        record = json.loads(store.get(key)[0])
        if record["run"] != _identity(report) or record["version"] != 1:
            return {}, False
        rows = {}
        for url, data in record["rows"].items():
            if data["source"] in ("card", "description", "title"):
                rows[url] = _score(data["rule"], data["source"], data)
        return rows, bool(record["limited"])
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}, False


def _title_estimate(row, filters):
    """Old run records omit requirements. Recompute only from fields available."""
    job = Job(**{k: row.get(k, "") for k in ("url", "title", "company", "location", "experience", "salary")})
    check = evaluate_external if row.get("status") == "external" else evaluate
    return job, "title", check(job, filters).score


def _listing(job, source):
    # Cap pathological page dumps and include both qualifications and duties.
    body = job.description.strip()
    if len(body) > 16000:
        body = body[:11000] + "\n" + body[-5000:]
    if not body:
        source = "card" if job.skills.strip() else "title"
    return source, "\n".join((job.title[:512], job.skills[:2048], body)).strip()


def _with_scores(report, scores, limited, reason=""):
    rows = [dict(row, match=scores[row["url"]]) if row.get("url") in scores else row
            for row in report["items"]]
    info = dict(model=MODEL, status="unavailable" if reason else "ready",
                limited=limited, reason=reason)
    return dict(report, items=rows, comparison=info)


def enrich(report, store, cfg, observations=None, *, estimate=False):
    """Return a separate display copy. No scoring can feed back into run(), even on resume."""
    if report.get("mode") != "daily" or not report.get("items"):
        return report
    scores = {}
    limited = False
    try:
        day = date.fromisoformat(report["day"]).isoformat()
        key = f"matcher/scores/{day}.json"
        scores, limited = _read_scores(store, key, report)
        if observations is None and (scores or not estimate):
            # Regenerating a report never needs the original JD or model.
            return _with_scores(report, scores, limited) if scores else report
        if report.get("resume_hash") != cfg["account"]["sha256"]:
            raise ValueError("Different approved PDF")
        filters = report["filters"]
        by_text = {}
        for row in report["items"]:
            url = row.get("url")
            if not url:
                continue
            observation = (observations or {}).get(url)
            if observation is None:
                if url in scores or not estimate:
                    continue
                limited = True
                observation = _title_estimate(row, filters)
            job, source, rule = observation
            source, text = _listing(job, source)
            scores[url] = _score(rule, source)
            if text:
                by_text.setdefault(text, []).append(url)
        if not by_text:
            return _with_scores(report, scores, limited) if scores else report
        answers = _infer(store.root.parent, pdf_data(store, cfg["account"]), filters, list(by_text))
        for urls, answer in zip(by_text.values(), answers):
            if not isinstance(answer, dict) or not _valid_score(answer.get("semantic")):
                raise ValueError("Invalid model output")
            for url in urls:
                base = scores[url]
                scores[url] = _score(base["rule"], base["source"], answer)
        try:
            store.put(key, encode(dict(version=1, run=_identity(report), limited=limited, rows=scores)))
        except (OSError, ValueError):
            pass  # The current dashboard can still use the in-memory comparison.
        return _with_scores(report, scores, limited)
    except subprocess.TimeoutExpired:
        return _with_scores(report, scores, limited, "Local matching timed out. Rule scores are shown where available.")
    except Exception:
        # No model stderr, job descriptions or private file paths in scheduler logs.
        return _with_scores(report, scores, limited, "Local scoring failed. Check the model installation and approved PDF.")
