"""Native questions for the signed-in Windows user. No browser or cloud service needed."""
from __future__ import annotations

from datetime import date
import os
from pathlib import Path
import subprocess
import sys


def _dialog(title, text):
    import ctypes
    from ctypes import wintypes

    message = ctypes.WinDLL("user32", use_last_error=True).MessageBoxW
    message.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    message.restype = ctypes.c_int
    # Yes/No, information icon, No by default, foreground and topmost.
    return message(None, text, title, 0x04 | 0x40 | 0x100 | 0x10000 | 0x40000) == 6


def ask(title, text, timeout=300):
    """Bound the lifetime of the popup, even if the desktop is locked."""
    if sys.platform != "win32":
        return False
    try:
        # No shell, credentials, recruiter text, arbitrary URLs or user commands.
        # A separate process lets subprocess close just the dialog on timeout.
        answer = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--dialog",
             "Naukri Morning  |  " + title, text],
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=timeout, check=False,
        )
        return answer.returncode == 6
    except (OSError, subprocess.TimeoutExpired):
        return False


def ask_sign_in(*, resume, confirmed=0):
    if resume:
        text = ("Your saved Naukri login is unavailable. No résumé upload or application has started.\n\n"
                "Sign in now in Chrome and continue today's run?\n\n"
                "Enter your password or OTP only on Naukri. Choosing No or waiting 10 minutes stops today's run.")
    else:
        text = (f"Naukri needs a new login. This run stopped with {confirmed} confirmed applications. "
                "Check the report before retrying any job.\n\n"
                "Sign in now in Chrome for the next run?\n\n"
                "This will not repeat any upload or application.")
    return ask("Sign-in needed", text, timeout=600)


def finished(report, folder, *, published=True):
    """One question per finished live run. Open only a local report for that date."""
    if report.get("mode") != "daily" or report.get("state") not in {"complete", "partial", "blocked"}:
        return
    day = date.fromisoformat(report["day"])
    counts = report.get("counts", {})
    label = {"complete": "Run finished", "partial": "Run partially completed",
             "blocked": "Run stopped"}[report["state"]]
    if report.get("quota_reached"):
        label = "Application limit reached"
    elif report.get("login_required"):
        label = "Sign-in needed"
    review = counts.get("review", 0) + counts.get("uncertain", 0)
    text = (f"{day:%d %b %Y}  ·  {counts.get('confirmed', 0)} confirmed applications\n"
            f"{review} to review  ·  {counts.get('external', 0)} on employer websites")
    path = folder / (day.isoformat() + ".html")
    if published and path.is_file():
        text += "\n\nOpen the daily report now?"
    else:
        path = folder
        text += "\n\nThe daily report could not be saved. Open the Reports folder?"
    if ask(label, text) and path.exists():
        try:
            os.startfile(str(path))
        except OSError:
            print("Could not open the local report. Check the Reports folder.")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--dialog":
        sys.exit(6 if _dialog(sys.argv[2], sys.argv[3]) else 7)
    sys.exit(2)
