"""Windows desktop worker. Only daily and an explicitly dated run-now can submit applications."""
from __future__ import annotations

import argparse
import json
import os
import sys
import socket
from contextlib import contextmanager


from . import notifications
from .models import Blocked
from .run import ROOT, encode, load_config, now, pdf_data, require_preview, restricted_state, run, safe_failure, scheduled_time
from .storage import LocalStore
from .private_store import PrivateStore


@contextmanager
def browser(state, opts, *, interactive=False):
    from playwright.sync_api import sync_playwright
    from .site import Naukri
    with sync_playwright() as pw:
        channel = os.environ.get("NAUKRI_BROWSER_CHANNEL") or ("chrome" if sys.platform == "win32" else None)
        instance = pw.chromium.launch(headless=False, channel=channel)
        try:
            ctx = instance.new_context(storage_state=state, accept_downloads=False,
                                       timezone_id="Asia/Kolkata", locale="en-IN")
            try:
                yield Naukri(ctx, opts["timeout_seconds"] * 1000), ctx
            finally:
                ctx.close()
        finally:
            instance.close()


def login(store, cfg):
    account = cfg["account"]
    pdf_data(store, account)
    old = store.session_version() if isinstance(store, PrivateStore) else store.get("session.json")[1]
    print("Sign in on Naukri in the new browser. Complete verification on Naukri only.", flush=True)
    with browser(None, cfg["run"], interactive=True) as (site, context):
        page = site.open_login()
        print("Leave the signed-in Naukri window open. The app will automatically open and verify your profile.", flush=True)
        # No programmatic password or OTP entry. Match only the signed-in dashboard or profile on Naukri itself.
        import re
        from playwright.sync_api import TimeoutError
        try:
            page.wait_for_url(re.compile(r"^https://(?:www\.)?naukri\.com/mnjuser/(?:homepage|profile)/?(?:[?#].*)?$"),
                              timeout=900_000, wait_until="domcontentloaded")
        except TimeoutError:
            raise Blocked("Login timed out after 15 minutes. Run login again.") from None
        # Let Naukri finish loading the authenticated dashboard before navigating.
        if "/mnjuser/homepage" in page.url:
            page.get_by_text(re.compile(r"^view profile$", re.I)).first.wait_for(
                state="visible", timeout=cfg["run"]["timeout_seconds"] * 1000)
        # Initial access and résumé validation are separate. Only record the authenticated
        # context when its visible account name is the configured candidate.
        label = " ".join(account["name"].split())
        name = page.get_by_text(re.compile("^" + re.escape(label) + "$", re.I))
        try:
            name.first.wait_for(state="visible", timeout=cfg["run"]["timeout_seconds"] * 1000)
        except TimeoutError:
            raise Blocked("Signed-in page does not show the expected candidate. Check the account.") from None
        state = restricted_state(context.storage_state())
        if not state["cookies"] and not state["origins"]:
            raise Blocked("No Naukri session available.")
        store.put("session.json", encode(state), expected=old)
    print("Saved the Naukri session privately. Keep session.json secret. No upload or application was made.")


def show(report):
    # Keep identifying data and full listing history out of shared/cloud log streams.
    private = {"items", "resume_hash", "settings_id", "filters", "observed_today"}
    print(json.dumps({k: v for k, v in report.items() if k not in private}, indent=2), flush=True)
    return 0 if report.get("state") in ("complete", "duplicate", "outside_window") else 1


def publish_manual_review(report, dest):
    """Publish only the daily checklist and shortcut. Return the dated link."""
    from .report import manual_review_txt
    if report.get("mode") != "daily":
        return ""
    content = manual_review_txt(report)

    def write(stem):
        name = stem + ".txt"
        try:
            dest.put(name, content)
        except PermissionError:
            name = stem + "-new.txt"
            dest.put(name, content)
        return name

    dated = write(report["day"] + "-manual-review")
    write("manual-review")
    return dated


def publish(report, destination=ROOT / "Reports"):
    """Publish a dated copy and a stable shortcut. Never replace a real morning with a preview."""
    from .report import render, company_csv, applications_csv, questions_csv
    dest = LocalStore(destination)
    live = report["mode"] == "daily"
    base = report["day"] if live else "preview"
    checklist = publish_manual_review(report, dest)
    exports = None
    if live and report.get("comparison"):
        from .score_report import publish_comparison
        try:
            exports = publish_comparison(report, dest)
        except Exception:
            exports = {"reason": "Could not publish the optional match comparison."}
        report = dict(report, score_exports=exports)
    html = render(report, manual_review_name=checklist).encode("utf-8")
    csv = company_csv(report)
    dest.put(base + ".html", html)
    try:
        dest.put(base + "-company-sites.csv", csv)
    except PermissionError:
        dest.put(base + "-company-sites-new.csv", csv)
    if live:
        for stem, content in (("applications", applications_csv(report)),
                              ("screening-questions", questions_csv(report))):
            for name in (base + "-" + stem, stem):
                try:
                    dest.put(name + ".csv", content)
                except PermissionError:
                    dest.put(name + "-new.csv", content)
    if live or not (destination / "latest.html").exists() or not list(destination.glob("????-??-??.html")):
        dest.put("latest.html", html)
        try:
            dest.put("company-sites.csv", csv)
        except PermissionError:
            # Excel can lock the shortcut. The dated report and HTML remain available.
            dest.put("company-sites-new.csv", csv)
    if live:
        from .daily_report import update_dashboard
        from .breakdown import publish_breakdown
        publish_breakdown(report, dest)
        update_dashboard(report, dest, exports=exports)


def display_copy(report, store, cfg, observations=None, *, estimate=False):
    """Only enrich the report after Chrome closes and the app's receipts have been saved."""
    if report.get("mode") != "daily":
        return report
    try:
        from .comparison import enrich
        return enrich(report, store, cfg, observations, estimate=estimate)
    except Exception:
        return dict(report, comparison={"status": "unavailable", "reason": "Optional scoring unavailable."})


def online():
    """Leave the daily run available while the laptop reconnects."""
    try:
        with socket.create_connection(("www.naukri.com", 443), timeout=8):
            return True
    except OSError:
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["login", "preview", "daily", "run-now", "status", "check", "ready", "report", "protect"])
    parser.add_argument("--visible", action="store_true", help="Compatibility option. Chrome is always visible.")
    parser.add_argument("--date", help="Current IST date required for run-now (YYYY-MM-DD).")
    parser.add_argument("--estimate-scores", action="store_true",
                        help="Report only. Estimate missing scores from a historic run's saved fields.")
    parser.add_argument("--resume-after-check", action="store_true",
                        help="Recheck an interrupted run-now attempt, then continue without repeating it.")
    parser.add_argument("--extend-age", action="store_true",
                        help="Recheck age exclusions once after widening today's limit. Requires run-now and --date.")
    args = parser.parse_args(argv)
    if args.estimate_scores and args.command != "report":
        parser.error("--estimate-scores is only available for offline report generation.")
    if args.resume_after_check and args.command != "run-now":
        parser.error("Only run-now supports --resume-after-check.")
    if args.extend_age and (args.command != "run-now" or args.resume_after_check):
        parser.error("Use --extend-age only with run-now and today's --date.")
    if args.date is not None and args.command != "run-now":
        parser.error("--date is only for a one-off run-now.")
    if hasattr(os, "umask"):
        os.umask(0o077)
    cfg = load_config()
    store = PrivateStore(ROOT / "private")
    if args.command == "protect":
        store.protect_session()
        print("Windows sign-in protection verified.")
        return 0
    if args.command == "login":
        login(store, cfg)
        return 0
    if args.command in ("check", "ready"):
        pdf_data(store, cfg["account"])
        if args.command == "ready":
            require_preview(store, cfg)
        generation = store.session_version()
        print("Settings and approved PDF verified.")
        print("Session file present. Run preview to verify it." if generation else "Initial sign-in required.")
        return 0
    if args.command in ("status", "report"):
        latest, _ = store.get("latest.json")
        if not latest:
            print("No completed runs recorded.")
            return 0
        report = json.loads(latest)
        if args.command == "report":
            publish(display_copy(report, store, cfg, estimate=args.estimate_scores))
        return show(report)
    live = args.command in ("daily", "run-now")
    if live:
        moment = now()
        if args.command == "run-now" and args.date != moment.date().isoformat():
            parser.error("An on-demand run requires today's explicit IST --date.")
        if args.command == "daily" and not scheduled_time(moment):
            return 0
        if not (args.resume_after_check or args.extend_age) and store.get(f"runs/{moment.date().isoformat()}.json")[1]:
            if args.command == "run-now":
                print("A run has already started today. Check the report.")
            return 0
        require_preview(store, cfg)
        if not online():
            return 2  # A later trigger can try again on the same day.
    def renew_login(expired):
        if not notifications.ask_sign_in(resume=True) or expired():
            return False
        login(store, cfg)
        return True

    try:
        observations = {} if live and (ROOT / "private/matcher/enabled").is_file() else None
    except OSError:
        observations = None
    report = run(store, cfg, browser, live=live, manual_day=args.date, observations=observations,
                 resume_after_check=args.resume_after_check, extend_age=args.extend_age,
                 renew_login=renew_login if live else None)
    if "mode" in report:
        try:
            publish(display_copy(report, store, cfg, observations) if observations is not None else report)
        except Exception:
            if live and not report.get("login_declined"):
                notifications.finished(report, ROOT / "Reports", published=False)
            raise
        if live and not report.get("login_declined"):
            if report.get("login_required") and not report.get("login_prompted"):
                # An upload or Apply may already have started. No restart or replay.
                if notifications.ask_sign_in(resume=False, confirmed=report["counts"].get("confirmed", 0)):
                    try:
                        login(store, cfg)
                    except Exception as exc:
                        print(safe_failure(exc), file=sys.stderr)
                        notifications.finished(report, ROOT / "Reports")
            else:
                notifications.finished(report, ROOT / "Reports")
    return show(report)


if __name__ == "__main__":
    # pythonw has no console. Keep a short, non-sensitive local log for Task Scheduler.
    if sys.stdout is None or sys.stderr is None:
        folder = ROOT / "private"
        folder.mkdir(exist_ok=True)
        sys.stdout = sys.stderr = (folder / "scheduler.log").open("a", encoding="utf-8")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        print(now().isoformat(), safe_failure(exc), file=sys.stderr)
        sys.exit(1)
