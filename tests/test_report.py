"""Report grouping must never merge evidence decisions or lose locations."""
import json
import tempfile
import unittest
from pathlib import Path

from test_core import core, tiger
from pt import report


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = core.Workspace(self.root / ".paper-tiger")

    def render(self, files, lanes):
        for name, content in files.items():
            (self.root / name).write_text(content, encoding="utf-8")
        tiger("poke", ".", "--only", lanes, cwd=self.root)
        tiger("roar", cwd=self.root)
        return [(self.ws.root / name).read_text(encoding="utf-8")
                for name in ("report.md", "report_full.md", "report.html")]

    def test_repeated_claim_keeps_every_id_and_frees_top_three(self):
        paper = "Test accuracy was 90.0%.\n" * 43 + "Test accuracy was 91.0%.\nTest accuracy was 92.0%."
        pages = self.render({"paper.md": paper, "scores.json": '{"test_accuracy":0.8}'}, "trace")
        fs = self.ws.load_run()["findings"]
        self.assertEqual(len(fs), 45)
        self.assertEqual(len(json.loads((self.ws.root / "provenance.json").read_text())), 45)
        for page in pages:
            self.assertEqual(page.count("论文数字与候选记录不符"), 3)
            for i, f in enumerate(fs, 1):
                self.assertIn(f["id"], page)
                self.assertIn("第%d行第" % i, page)
        self.assertIn("有 3 条线索", pages[0])
        self.assertIn('class="candidate">3<', pages[2])

    def test_different_claims_and_pending_reviews_stay_separate(self):
        paper = "Test accuracy was 90.0%.\n" * 2 + "Test recall was 90.0%.\nUnspecified 90.0%.\nUnspecified 90.0%."
        self.render({"paper.md": paper, "scores.json": '{"test_accuracy":0.8,"test_recall":0.8}'}, "trace")
        _, fs, _ = self.ws.merged()
        self.assertEqual(len(report.issues(fs)), 4)
        for override in [dict(stale="需重核"), dict(status="cleared", impact="none")]:
            self.assertEqual(len(report.issues([fs[0], dict(fs[1], **override)])), 2)
        self.assertEqual(len(report.issues(fs)), 4)
        self.assertEqual(len(fs[0]["where"]), 1)

    def test_locations_across_detectors(self):
        files = {"paper.md": "Batch size 16.\nBatch size 16.",
                 "config.json": '{"batch_size":32}',
                 "train.py": "batch_size=32\n" + "model.fit(x,y,validation_data=(X_test,y_test))\n" * 46,
                 "data.csv": "n_events,n_total\n" + "3,2\n" * 46}
        pages = self.render(files, "code,data")
        method = next(f for f in self.ws.load_run()["findings"] if f["check"] == "method_batch_size")
        previous = core.finding("code", "method_batch_size", "", ["paper.md:2", "config.json:1"], "", "")
        self.assertEqual(method["id"], previous["id"])
        for page in pages:
            for location in ("paper.md:1", "paper.md:2", "config.json:1", "train.py:1", "L47:", "第47行"):
                self.assertIn(location, page)

    def test_manual_records_keep_locations_and_escape_html(self):
        self.render({"paper.md": "No metrics."}, "stats")
        for i in range(5):
            tiger("add", "--title", "重复基线", "--where", "图<%d>" % i, "--observed", "A=B",
                  "--why", "排名可能翻转", cwd=self.root)
        tiger("roar", cwd=self.root)
        for name in ("report.md", "report_full.md", "report.html"):
            page = (self.ws.root / name).read_text()
            self.assertEqual(page.count("重复基线"), 1)
            for i in range(5):
                self.assertIn(("图&lt;%d&gt;" if name.endswith("html") else "图<%d>") % i, page)

    def test_repeated_statistics_retain_both_occurrences(self):
        text = "First   p=0.000.\n\n   Again p=0.000.\n3/10 (40.0%)\n3/10 (40.0%)"
        for page in self.render({"paper.md": text}, "stats"):
            self.assertEqual(page.count("p 值写成了 0"), 1)
            for position in ("第1行第9列", "第3行第10列", "第4行第1列", "第5行第1列"):
                self.assertIn(position, page)

    def test_judged_occurrences_can_be_reopened_independently(self):
        self.render({"paper.md": "Test accuracy was 90%.\n" * 2, "scores.json": '{"test_accuracy":0.8}'}, "trace")
        ids = [f["id"] for f in self.ws.load_run()["findings"]]
        for i, fid in enumerate(ids):
            (self.root / ("proof%d.txt" % i)).write_text("Observed 80%")
            tiger("judge", fid, "--status", "confirmed", "--impact", "core" if i else "supporting",
                  "--why", "错列", "--refute", "核对分母", "--evidence", "proof%d.txt" % i, cwd=self.root)
        text = tiger("roar", cwd=self.root).stdout
        self.assertEqual(text.count("论文数字与候选记录不符"), 1)
        self.assertIn("动摇核心结论", text)
        for i, fid in enumerate(ids):
            self.assertIn(fid, text)
            self.assertIn("proof%d.txt" % i, text)
        (self.root / "proof1.txt").write_text("Updated")
        text = tiger("roar", cwd=self.root).stdout
        self.assertIn("需重核", text)
        self.assertEqual(text.count("论文数字与候选记录不符"), 2)
        self.ws.check_archive()

    def test_report_language_selection(self):
        self.render({"paper.md": "Test accuracy was 90.0%.", "scores.json": '{"test_accuracy":0.8}'}, "trace")
        zh_md = (self.ws.root / "report.md").read_text(encoding="utf-8")
        zh_html = (self.ws.root / "report.html").read_text(encoding="utf-8")
        self.assertIn("# 纸老虎报告", zh_md)
        self.assertIn("<html lang='zh'>", zh_html)
        en_out = tiger("roar", "--lang", "en", cwd=self.root).stdout
        en_full = (self.ws.root / "report_full.md").read_text(encoding="utf-8")
        en_html = (self.ws.root / "report.html").read_text(encoding="utf-8")
        self.assertIn("# Paper Tiger Report · Run 1", en_out)
        self.assertIn("## Summary", en_out)
        self.assertIn("## Audit scope", en_out)
        self.assertIn("Full details:", en_out)
        self.assertIn("# Paper Tiger Full Details · Run 1", en_full)
        self.assertIn("<html lang='en'>", en_html)
        self.assertIn("<title>Paper Tiger Report</title>", en_html)
        self.assertIn("Anomalous leads do not establish misconduct.", en_html)
        # Judged English cards should omit redundant raw Chinese detector boilerplate
        fid = self.ws.load_run()["findings"][0]["id"]
        (self.root / "proof.txt").write_text("Actual 80%", encoding="utf-8")
        tiger("judge", fid, "--status", "confirmed", "--impact", "core", "--why", "English assessment",
              "--refute", "Rounding ruled out", "--evidence", "proof.txt", cwd=self.root)
        tiger("roar", "--lang", "en", cwd=self.root)
        en_judged_html = (self.ws.root / "report.html").read_text(encoding="utf-8")
        self.assertIn("English assessment", en_judged_html)
        self.assertNotIn("<dt>Why flagged</dt>", en_judged_html)
        self.assertNotIn('class="route"', zh_html)
        bad = tiger("roar", "--lang", "fr", cwd=self.root, ok=False)
        self.assertNotEqual(bad.returncode, 0)
