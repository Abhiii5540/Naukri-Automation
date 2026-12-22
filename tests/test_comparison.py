"""Offline observation and scoring tests, no optional packages or live accounts needed."""
import copy
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from naukri import __main__ as app, matcher_files
from naukri.comparison import _infer, _score, enrich
from naukri.embedding_worker import mentions, terms
from naukri.models import Job
from naukri.storage import LocalStore


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = LocalStore(self.root / "private")
        pdf = b"%PDF-example"
        self.store.put("doc.pdf", pdf)
        digest = hashlib.sha256(pdf).hexdigest()
        self.cfg = dict(account=dict(sha256=digest, resume="doc.pdf"))
        self.urls = ["https://www.naukri.com/job-listings-demo-12345678900" + n for n in "123"]
        self.report = dict(day="2026-12-23", started="2026-12-23T08:00:00+05:30",
                           mode="daily", state="complete", resume_hash=digest,
                           filters=dict(preferred_skills=["Java", "Kubernetes"]),
                           items=[dict(url=url, title="Java Developer", company="Example",
                                       status=status, reason="Recorded outcome") for
                                  url, status in zip(self.urls, ["confirmed", "skip", "external"])])
        self.inputs = {
            url: (Job(url=url, title="Java Developer", description="Example private JD",
                      skills="Kubernetes"), "description", score)
            for url, score in zip(self.urls, [109, 0, 54])
        }
        self.result = [dict(semantic=75.0, matched=["Java"], gaps=["Kubernetes"])]

    def test_rule_gates_and_aliases(self):
        self.assertEqual(_score(109, "description", {"semantic": 75})["hybrid"], 85)
        self.assertEqual(_score(109, "description", {"semantic": 0})["hybrid"], 40)
        self.assertIsNone(_score(0, "description", {"semantic": 99})["hybrid"])
        self.assertIsNone(_score(60, "card", {"semantic": float("nan")})["semantic"])
        vocab = terms({"preferred_skills": ["Java", "Spring Boot", "SpringBoot", "Node.js", "SQL"]})
        self.assertEqual(mentions("JavaScript, SpringBoot and NodeJS with NoSQL", vocab),
                         ["Spring Boot", "Node.js"])

    def test_uses_the_wizard_copy_and_custom_skill_names(self):
        self.cfg["account"].update(local_copy=True, resume="Example CV.pdf")
        self.store.put("approved.pdf", b"%PDF-example")
        self.report["filters"]["preferred_skills"] = ["SQL", "Power BI"]
        with patch("naukri.comparison._infer", return_value=self.result) as worker:
            view = enrich(self.report, self.store, self.cfg, self.inputs)
        self.assertEqual(view["comparison"]["status"], "ready")
        self.assertEqual(worker.call_args.args[1], b"%PDF-example")
        self.assertEqual(mentions("Power BI dashboards and SQL reports", terms(self.report["filters"])),
                         ["SQL", "Power BI"])

    def test_disable_keeps_scores_and_never_runs_setup(self):
        self.store.put("matcher/enabled", b"enabled")
        self.store.put("matcher/scores/sample.json", b"{}")
        with patch.object(matcher_files, "PROJECT", self.root), \
             patch.object(matcher_files, "install") as install, \
             patch("sys.argv", ["matcher_files", "--disable"]), patch("builtins.print"):
            matcher_files.main()
            matcher_files.main()
            install.assert_not_called()
        self.assertFalse((self.store.root / "matcher/enabled").exists())
        self.assertEqual(self.store.get("matcher/scores/sample.json")[0], b"{}")

    def test_install_checks_model_before_enabling_comparison(self):
        with patch.object(matcher_files, "PROJECT", self.root), \
             patch.object(matcher_files, "verified", return_value=b"asset"), \
             patch("venv.create"), patch("subprocess.run") as command, patch("builtins.print"):
            command.side_effect = [None, subprocess.CalledProcessError(1, "model test")]
            with self.assertRaises(subprocess.CalledProcessError):
                matcher_files.install()
            self.assertFalse((self.store.root / "matcher/enabled").exists())
            command.side_effect = None
            matcher_files.install()
            self.assertIn("--check", command.call_args.args[0])
            self.assertTrue((self.store.root / "matcher/enabled").is_file())

    def test_unchanged_decisions_and_rebuild_without_inference(self):
        before = copy.deepcopy(self.report)
        with patch("naukri.comparison._infer", return_value=self.result) as model:
            result = enrich(self.report, self.store, self.cfg, self.inputs)
            self.assertEqual(len(model.call_args.args[3]), 1)
            replay = enrich(self.report, self.store, self.cfg)
            self.assertEqual(model.call_count, 1)
        self.assertEqual(result, replay)
        self.assertEqual(before, self.report)
        self.assertEqual([row["status"] for row in result["items"]], ["confirmed", "skip", "external"])
        scores = [r["match"] for r in result["items"]]
        self.assertEqual([s["rule"] for s in scores], [109, None, 54])
        self.assertEqual([s["hybrid"] for s in scores], [85, None, 64.8])
        self.assertEqual(scores[1]["semantic"], 75)
        self.assertEqual(scores[0]["gaps"], ["Kubernetes"])
        self.assertNotIn("Example private JD", json.dumps(result))
        data = self.store.get("matcher/scores/2026-12-23.json")[0]
        for secret in (b"%PDF-", b"Example private JD", b"Java Developer"):
            self.assertNotIn(secret, data)
        other = dict(self.report, started="2026-12-23T10:12:00+05:30")
        self.assertNotIn("comparison", enrich(other, self.store, self.cfg))
        self.assertNotIn("comparison", enrich(dict(self.report, mode="preview"), self.store,
                                               self.cfg, self.inputs))
        dest = self.root / "Reports"
        app.publish(result, dest)
        for name in ("latest.html", "2026-12-23.html", "daily.html"):
            html = (dest / name).read_text(encoding="utf-8")
            self.assertIn('href="2026-12-23-matches.html"', html)
            self.assertNotIn("Example private JD", html)
            for term in ("Rule", "Semantic", "Hybrid"):
                self.assertIn(term, html)

    def test_new_observations_only_replace_revisited_rows(self):
        with patch("naukri.comparison._infer", return_value=self.result):
            first = enrich(self.report, self.store, self.cfg, self.inputs)
        changed = Job(url=self.urls[1], title="Java", skills="Java")
        with patch("naukri.comparison._infer", return_value=[{"semantic":55.3}]):
            second = enrich(self.report, self.store, self.cfg, {changed.url: (changed, "card", 85)})
        self.assertEqual(first["items"][0], second["items"][0])
        self.assertEqual(second["items"][1]["match"]["source"], "card")
        self.assertEqual(second["items"][1]["match"]["rule"], 85)

    def test_model_failures_are_isolated(self):
        for error in (subprocess.TimeoutExpired("local", 1), OSError("sensitive message"),
                      ValueError("sensitive message")):
            with patch("naukri.comparison._infer", side_effect=error):
                result = enrich(self.report, self.store, self.cfg, self.inputs)
            self.assertEqual(result["comparison"]["status"], "unavailable")
            self.assertNotIn("sensitive", json.dumps(result))
            self.assertEqual(result["items"][0]["match"]["rule"], 109)
            self.assertIsNone(result["items"][0]["match"]["hybrid"])
            app.publish(result, self.root / "Reports")
            self.assertTrue((self.root / "Reports/daily.html").is_file())
        with patch("naukri.comparison._infer") as model:
            self.store.put("doc.pdf", b"%PDF-other")
            self.assertEqual(enrich(self.report, self.store, self.cfg, self.inputs)["comparison"]["status"],
                             "unavailable")
            model.assert_not_called()

    def test_subprocess_receives_data_on_stdin_and_has_deadline(self):
        with patch("naukri.comparison.subprocess.run") as worker:
            worker.return_value.stdout = json.dumps(self.result).encode()
            self.assertEqual(self.result, _infer(self.root, b"file", {}, ["Sensitive job description"]))
            cmd = worker.call_args
            self.assertNotIn("Sensitive job description", " ".join(cmd.args[0]))
            self.assertNotIn("Sensitive job description", str(cmd.kwargs["cwd"]))
            self.assertIn(b"Sensitive job description", cmd.kwargs["input"])
            self.assertLessEqual(cmd.kwargs["timeout"], 240)
            self.assertEqual(cmd.kwargs["stderr"], subprocess.DEVNULL)

    def test_historical_estimate_requires_explicit_flag(self):
        with patch("naukri.comparison._infer", return_value=self.result) as worker:
            self.assertIs(enrich(self.report, self.store, self.cfg), self.report)
            worker.assert_not_called()
            with patch("naukri.comparison.evaluate") as rule, patch("naukri.comparison.evaluate_external") as external:
                rule.return_value.score = 55
                external.return_value.score = 0
                result = enrich(self.report, self.store, self.cfg, estimate=True)
            self.assertEqual(worker.call_args.args[3], ["Java Developer"])
        self.assertTrue(result["comparison"]["limited"])
        self.assertEqual(result["items"][0]["match"]["source"], "title")
        self.assertIsNone(result["items"][2]["match"]["hybrid"])
