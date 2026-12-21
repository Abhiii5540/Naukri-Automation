"""No actual popups, shell calls, reports or sign-ins in these tests."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from naukri import notifications as notices


class NotificationTests(unittest.TestCase):
    def test_explicit_yes_only_and_no_shell(self):
        with patch.object(notices.sys, "platform", "win32"), \
             patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
             patch.object(subprocess, "run") as dispatch:
            for code in (0, 1, 6, 7):
                dispatch.return_value.returncode = code
                self.assertEqual(notices.ask_sign_in(resume=True), code == 6)
            args = dispatch.call_args
            self.assertFalse(args.kwargs.get("shell"))
            self.assertIn("--dialog", args.args[0])
            self.assertIn("continue today's run?", args.args[0][-1])
            self.assertEqual(args.kwargs["timeout"], 600)
            dispatch.side_effect = subprocess.TimeoutExpired("dialog", 600)
            self.assertFalse(notices.ask_sign_in(resume=False, confirmed=11))
            self.assertIn("11 confirmed", dispatch.call_args.args[0][-1])
            self.assertIn("next run?", dispatch.call_args.args[0][-1])
            dispatch.side_effect = OSError()
            self.assertFalse(notices.ask("test", "test"))

    def test_only_open_dated_local_report_on_yes(self):
        report = dict(day="2027-01-04", mode="daily", state="partial",
                      counts=dict(confirmed=21, review=2, uncertain=1, external=14),
                      errors=["private details"], items=[{"title":"irrelevant text"}])
        with tempfile.TemporaryDirectory() as tmp, patch.object(notices, "ask") as ask, \
             patch.object(notices.os, "startfile", create=True) as start:
            folder = Path(tmp)
            html = folder / "2027-01-04.html"
            html.write_text("test", encoding="utf-8")
            for update in (dict(mode="preview"), dict(state="duplicate"), dict(state="outside_window")):
                notices.finished(dict(report, **update), folder)
            ask.assert_not_called()
            ask.return_value = False
            notices.finished(report, folder)
            start.assert_not_called()
            title, text = ask.call_args.args
            self.assertIn("partially", title)
            self.assertIn("21 confirmed", text)
            self.assertIn("3 to review", text)
            self.assertIn("14 on employer websites", text)
            self.assertNotIn("private details", text)
            self.assertNotIn("irrelevant text", text)
            ask.return_value = True
            notices.finished(report, folder)
            start.assert_called_once_with(str(html))
            notices.finished(report, folder, published=False)
            start.assert_called_with(str(folder))
