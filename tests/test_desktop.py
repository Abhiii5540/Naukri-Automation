"""Exercise the Windows entry point with no network or live account."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from naukri import __main__ as worker
from naukri.run import IST, ROOT, load_config
from naukri.private_store import PrivateStore
from naukri.storage import LocalStore


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.private = LocalStore(self.root / "private")
        self.reports = self.root / "Reports"
        self.day = "2027-01-02"
        self.report = dict(day=self.day, mode="daily", state="complete", resume="verified",
                           items=[], clicks=0, unique_results=0, counts={})
        self.enterContext(patch.object(worker, "ROOT", self.root))
        # Never read the account or choices from a developer's local installation.
        self.enterContext(patch.object(worker, "load_config",
                                       side_effect=lambda: load_config(ROOT / "config.example.toml")))
        self.enterContext(patch.object(worker, "require_preview"))
        self.clock = self.enterContext(patch.object(worker, "now"))
        self.online = self.enterContext(patch.object(worker, "online", return_value=True))
        self.run = self.enterContext(patch.object(worker, "run", return_value=self.report))
        self.prompts = self.enterContext(patch.object(worker, "notifications"))
        self.prompts.ask_sign_in.return_value = False
        self.login = self.enterContext(patch.object(worker, "login"))
        self.enterContext(redirect_stdout(io.StringIO()))

    def daily(self, hour, minute=0):
        self.clock.return_value = datetime(2027, 1, 2, hour, minute, tzinfo=IST)
        return worker.main(["daily"])

    @unittest.skipUnless(os.name == "nt", "Requires the Windows user profile")
    def test_protect_sign_in_and_verify_round_trip_with_mock_data(self):
        value = b'{"cookies":[{"value":"example-only-123456"}],"origins":[]}'
        self.private.put("session.json", value)
        secured = PrivateStore(self.root / "private")
        secured.protect_session()
        self.assertNotIn(b"example-only", self.private.get("session.json")[0])
        self.assertEqual(secured.get("session.json")[0], value)
        self.assertEqual(secured.session_version(), self.private.get("session.json")[1])
        self.assertEqual(secured.put("other", b"ordinary"), self.private.get("other")[1])
        self.assertEqual(secured.get("other")[0], b"ordinary")

    def test_no_traffic_or_browser_before_eight(self):
        for hour, minute in [(7, 59), (0, 0), (3, 30)]:
            self.assertEqual(self.daily(hour, minute), 0)
        self.online.assert_not_called()
        self.run.assert_not_called()
        self.prompts.finished.assert_not_called()

    def test_comparison_enabled_only_after_a_live_run(self):
        self.private.put("matcher/enabled", b"yes")
        enriched = dict(self.report, comparison={"status": "ready"})
        with patch.object(worker, "display_copy", return_value=enriched) as compare, \
             patch.object(worker, "publish") as publish:
            self.assertEqual(self.daily(13), 0)
            observed = self.run.call_args.kwargs["observations"]
            self.assertIsInstance(observed, dict)
            self.assertIs(compare.call_args.args[3], observed)
            publish.assert_called_once_with(enriched)
            self.assertIs(self.prompts.finished.call_args.args[0], self.report)
            self.run.return_value = dict(self.report, mode="preview")
            self.assertEqual(worker.main(["preview"]), 0)
            self.assertIsNone(self.run.call_args.kwargs["observations"])
            self.assertEqual(compare.call_count, 1)
            self.assertEqual(self.prompts.finished.call_count, 1)

    def test_unclaimed_day_starts_from_eight_through_late_evening(self):
        with patch.object(worker, "publish"):
            for hour, minute in [(8, 0), (12, 0), (12, 7), (19, 13), (23, 59)]:
                with self.subTest(hour=hour, minute=minute):
                    self.run.reset_mock()
                    self.assertEqual(self.daily(hour, minute), 0)
                    self.run.assert_called_once()
                    self.assertTrue(self.run.call_args.kwargs["live"])
                    self.assertIsNone(self.run.call_args.kwargs.get("manual_day"))

    def test_run_now_is_separate_from_daily_and_explicitly_dated(self):
        from contextlib import redirect_stderr
        self.clock.return_value = datetime(2027, 1, 2, 19, 15, tzinfo=IST)
        with redirect_stderr(io.StringIO()):
            for args in (["run-now"], ["run-now", "--date", "2027-01-01"],
                         ["daily", "--date", self.day], ["preview", "--date", self.day]):
                with self.assertRaises(SystemExit):
                    worker.main(args)
        self.run.assert_not_called()
        self.online.assert_not_called()
        with patch.object(worker, "publish"):
            self.assertEqual(worker.main(["run-now", "--date", self.day]), 0)
            self.assertTrue(self.run.call_args.kwargs["live"])
            self.assertEqual(self.run.call_args.kwargs["manual_day"], self.day)
            self.assertFalse(self.run.call_args.kwargs["resume_after_check"])
            self.assertTrue(callable(self.run.call_args.kwargs["renew_login"]))
            self.private.put("runs/" + self.day + ".json", b'{"state":"complete"}')
            self.assertEqual(worker.main(["run-now", "--date", self.day]), 0)
            self.run.assert_called_once()
        self.assertEqual(self.daily(19), 0)
        self.run.assert_called_once()

    def test_already_started_morning_suppresses_all_repetitions(self):
        self.private.put("runs/" + self.day + ".json", b'{"state":"running"}')
        for h in (8, 9, 10, 11, 12, 19, 23):
            self.assertEqual(self.daily(h), 0)
        self.run.assert_not_called()
        self.online.assert_not_called()
        self.prompts.finished.assert_not_called()
        self.prompts.ask_sign_in.assert_not_called()

    def test_question_after_publication_and_no_preview_dialog(self):
        with patch.object(worker, "publish") as publish:
            self.prompts.finished.side_effect = lambda *_: publish.assert_called_once_with(self.report)
            self.assertEqual(self.daily(10), 0)
            self.prompts.finished.assert_called_once_with(self.report, self.reports)
            self.prompts.ask_sign_in.assert_not_called()
            self.run.return_value = dict(self.report, mode="preview")
            self.assertEqual(worker.main(["preview"]), 0)
            self.assertIsNone(self.run.call_args.kwargs["renew_login"])
            self.assertEqual(self.prompts.finished.call_count, 1)

    def test_declined_login_has_no_second_popup(self):
        self.report.update(state="blocked", login_prompted=True, login_declined=True, login_required=True)
        def declined(*args, **kwargs):
            self.assertFalse(kwargs["renew_login"](lambda: False))
            return self.report
        self.run.side_effect = declined
        with patch.object(worker, "publish"):
            self.assertEqual(self.daily(9), 1)
        self.prompts.ask_sign_in.assert_called_once_with(resume=True)
        self.prompts.finished.assert_not_called()
        self.login.assert_not_called()

    def test_post_upload_login_renews_without_replaying_run(self):
        self.report.update(state="blocked", login_required=True, counts={"confirmed": 8})
        self.prompts.ask_sign_in.return_value = True
        with patch.object(worker, "publish"):
            self.assertEqual(self.daily(11), 1)
        self.prompts.ask_sign_in.assert_called_once_with(resume=False, confirmed=8)
        self.login.assert_called_once()
        self.run.assert_called_once()
        self.prompts.finished.assert_not_called()

    def test_active_login_question_opens_chrome_only_on_yes_in_time(self):
        with patch.object(worker, "publish"):
            self.daily(9)
        renew = self.run.call_args.kwargs["renew_login"]
        self.prompts.ask_sign_in.return_value = True
        self.assertFalse(renew(lambda: True))
        self.login.assert_not_called()
        self.assertTrue(renew(lambda: False))
        self.login.assert_called_once()

    def test_reconnect_at_late_sign_in_does_not_consume_the_run(self):
        self.online.side_effect = [False, True]
        with patch.object(worker, "publish") as publish:
            self.assertEqual(self.daily(8), 2)
            self.assertFalse((self.root / "private" / "runs").exists())
            self.run.assert_not_called()
            self.assertEqual(self.daily(19, 29), 0)
            self.run.assert_called_once()
            self.assertTrue(self.run.call_args.kwargs["live"])
            publish.assert_called_once_with(self.report)

    def test_preview_does_not_overwrite_daily_or_dated_history(self):
        preview = dict(self.report, mode="preview", resume="read only")
        worker.publish(preview, self.reports)
        self.assertEqual(list(self.reports.glob("*manual-review*.txt")), [])
        latest = self.reports / "latest.html"
        self.assertIn("Search preview", latest.read_text(encoding="utf-8"))
        worker.publish(self.report, self.reports)
        real = latest.read_bytes()
        dated = self.reports / (self.day + "-manual-review.txt")
        snapshot = dated.read_bytes()
        self.assertIn(dated.name.encode(), real)
        self.assertIn(b"Daily applications", real)
        worker.publish(preview, self.reports)
        self.assertEqual(dated.read_bytes(), snapshot)
        self.assertEqual((self.reports / "manual-review.txt").read_bytes(), snapshot)
        self.assertNotIn("manual-review", (self.reports / "preview.html").read_text(encoding="utf-8"))
        self.assertEqual(real, latest.read_bytes())
        self.assertEqual(real, (self.reports / (self.day + ".html")).read_bytes())
        self.assertEqual((self.reports / "company-sites.csv").read_bytes(),
                         (self.reports / (self.day + "-company-sites.csv")).read_bytes())
        self.assertTrue((self.reports / "preview-company-sites.csv").exists())

    def test_checklist_refreshes_after_update_and_handles_locked_file(self):
        worker.publish(self.report, self.reports)
        item = dict(company="Example", title="Java Developer", status="review", reason="Check location.")
        worker.publish(dict(self.report, items=[item]), self.reports)
        text = (self.reports / "manual-review.txt").read_text(encoding="utf-8-sig")
        self.assertIn("Check location.", text)
        dated = self.day + "-manual-review.txt"
        self.assertEqual((self.reports / dated).read_text(encoding="utf-8-sig"), text)
        put = LocalStore.put
        def locked(store, key, data, *args, **kwargs):
            if key in {dated, "manual-review.txt"}:
                raise PermissionError("Text editor locked file")
            return put(store, key, data, *args, **kwargs)
        with patch.object(LocalStore, "put", locked):
            worker.publish(self.report, self.reports)
        alternate = self.day + "-manual-review-new.txt"
        self.assertEqual((self.reports / alternate).read_bytes(), (self.reports / "manual-review-new.txt").read_bytes())
        self.assertIn(alternate, (self.reports / "latest.html").read_text(encoding="utf-8"))
        self.assertNotIn("Check location.", (self.reports / alternate).read_text(encoding="utf-8-sig"))

    def test_excel_lock_on_shortcut_keeps_dated_file_and_fallback(self):
        real_put = LocalStore.put
        def excel(store, key, data, *args, **kwargs):
            if key == "company-sites.csv":
                raise PermissionError("Excel has this file open")
            return real_put(store, key, data, *args, **kwargs)
        with patch.object(LocalStore, "put", excel):
            worker.publish(self.report, self.reports)
        self.assertEqual((self.reports / (self.day + "-company-sites.csv")).read_bytes(),
                         (self.reports / "company-sites-new.csv").read_bytes())
        self.assertTrue((self.reports / "latest.html").exists())


if __name__ == "__main__":
    unittest.main()
