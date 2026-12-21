"""Simulate the user's dashboard landing after successful login."""
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from naukri.__main__ import login
from naukri.models import Blocked
from naukri.storage import LocalStore


class LoginTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = LocalStore(Path(tmp.name))
        self.store.put("demo.pdf", b"%PDF-1.6")
        self.cfg = {"account": {"name": "Test", "resume": "demo.pdf",
                                "sha256": hashlib.sha256(b"%PDF-1.6").hexdigest()},
                    "run": {"timeout_seconds": 20}}
        self.site, self.ctx = Mock(), Mock()
        self.page = self.site.open_login.return_value
        self.page.url = "https://www.naukri.com/mnjuser/homepage"
        self.site.check_profile.return_value = "demo.pdf"
        self.ctx.storage_state.return_value = {
            "cookies": [{"domain": ".naukri.com"}, {"domain": ".google.com"}],
            "origins": [],
        }

    def sign_in(self):
        @contextmanager
        def fake_browser(*args, **kwargs):
            yield self.site, self.ctx
        with patch("naukri.__main__.browser", fake_browser), redirect_stdout(io.StringIO()):
            login(self.store, self.cfg)

    def test_dashboard_completes_without_manually_opening_profile(self):
        self.sign_in()
        pattern = self.page.wait_for_url.call_args.args[0]
        self.assertTrue(pattern.match(self.page.url))
        self.assertTrue(pattern.match("https://naukri.com/mnjuser/profile?ref=home"))
        self.assertFalse(pattern.match("https://www.naukri.com.other.com/mnjuser/profile"))
        self.site.check_profile.assert_not_called()
        self.site.apply.assert_not_called()
        self.site.refresh_resume.assert_not_called()
        self.assertEqual(json.loads(self.store.get("session.json")[0])["cookies"], [{"domain": ".naukri.com"}])

    def test_wrong_name_doesnt_replace_session(self):
        self.store.put("session.json", b"old")
        from playwright.sync_api import TimeoutError
        self.page.url = "https://www.naukri.com/mnjuser/profile"
        self.page.get_by_text.return_value.first.wait_for.side_effect = TimeoutError("name mismatch")
        with self.assertRaises(Blocked):
            self.sign_in()
        self.assertEqual(self.store.get("session.json")[0], b"old")
