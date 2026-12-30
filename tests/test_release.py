"""Offline regressions for the author workflow. No calls to live reference services."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

from test_core import ROOT, core, mathx, refs, tiger, trace
from pt import intake, stats


class Claims(unittest.TestCase):
    def compare(self, text, obj):
        pool = trace.Pool()
        trace._json(pool, obj, "scores.json")
        pool.freeze()
        return trace.check(text, "paper.md", pool, ["scores.json"])[1]

    def test_equal_values_in_different_contexts(self):
        rows = self.compare("Our test accuracy is 88.6%. Latency is 88.6 ms.",
                            {"our_test_accuracy": .868, "latency_in_ms": 88.6})
        self.assertEqual([r["status"] for r in rows], ["conflict", "traced"])
        self.assertIn("86.8", rows[0]["source"][0])
        self.assertNotIn("latency", str(rows[0]["source"]))
        self.assertNotEqual(rows[0]["column"], rows[1]["column"])

    def test_metric_model_dataset_split_version_aggregation_and_unit(self):
        paper = "Model A mean test accuracy on dataset D1 v2 was 88.6%."
        truth = dict(model="A", dataset="D1", version="v2", split="test", aggregation="mean", accuracy=.886)
        self.assertEqual(self.compare(paper, truth)[0]["status"], "traced")
        for key, wrong in dict(model="B", dataset="D2", version="v1", split="val", aggregation="max", unit="ms").items():
            with self.subTest(key=key):
                bad = dict(truth, **{key: wrong})
                self.assertNotEqual(self.compare(paper, bad)[0]["status"], "traced")
                both = [bad, dict(truth, accuracy=.868)]
                row = self.compare(paper, both)[0]
                self.assertEqual(row["status"], "conflict")
                self.assertIn("86.8", row["source"][0])

    def test_conflicting_runs_and_only_numeric_coincidence(self):
        r = self.compare("Accuracy was 88.6%.", [{"accuracy": .886}, {"accuracy": .868}])[0]
        self.assertEqual(r["status"], "conflict")
        self.assertIn("88.6", str(r["unverified"]))
        for item in ({"x": 88.6}, {"latency_ms": .886}, {"accuracy": 88.6}, {"baseline_accuracy": .886}):
            self.assertNotEqual(self.compare("准确率为88.6%。", item)[0]["status"], "traced")

    def test_three_seed_mean_not_best(self):
        pool = trace.Pool()
        trace._table(pool, [["model", "seed", "accuracy"], ["ours", "1", ".69"],
                            ["ours", "2", ".73"], ["ours", "3", ".89"]], "results.csv")
        pool.freeze()
        rows = trace.check("Our mean accuracy was 89.0%. Our mean accuracy was 77.0%.", "x", pool, [])[1]
        self.assertEqual([r["status"] for r in rows], ["conflict", "traced"])
        self.assertIn("77", rows[0]["source"][0])
        implicit = trace.check("Our accuracy was 89.0%. Our accuracy was 77.0%.", "x", pool, [])[1]
        self.assertEqual([r["status"] for r in implicit], ["conflict", "traced"])

    def test_cross_field_dynamic_metrics_and_groups(self):
        pool = trace.Pool()
        trace._table(pool, [["arm", "hba1c", "sbp"],
                            ["drug", "7.10", "130.0"], ["drug", "7.14", "132.0"],
                            ["placebo", "8.20", "140.0"], ["placebo", "8.24", "142.0"]], "patients.csv")
        trace._json(pool, {"device": "perovskite", "overpotential_mV": 240.0}, "devices.json")
        pool.freeze()
        paper = ("Mean HbA1c in the drug arm was 7.12. Mean HbA1c in the drug arm was 8.12. "
                 "Mean HbA1c in the placebo arm was 7.12. "
                 "Overpotential of perovskite reached 240.0 mV. Overpotential of perovskite reached 260.0 mV.")
        rows = trace.check(paper, "paper.md", pool, ["patients.csv", "devices.json"])[1]
        self.assertEqual([r["status"] for r in rows], ["traced", "conflict", "conflict", "traced", "conflict"])
        self.assertIn("7.12", rows[1]["source"][0])
        self.assertIn("8.22", rows[2]["source"][0])
        self.assertIn("240", rows[4]["source"][0])


class Audit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "audit"
        self.ws = core.Workspace(self.out)
        self.paper = self.root / "main.tex"
        self.paper.write_text(r"\documentclass{article} Our test accuracy is 88.6\%.", encoding="utf-8")
        self.data = self.root / "scores.json"
        self.data.write_text('{"our_test_accuracy":0.868,"latency_ms":88.6}', encoding="utf-8")

    def cli(self, *args, ok=True):
        r = tiger("--out", self.out, *args, cwd=self.root, ok=ok)
        if not ok:
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("Traceback", r.stderr)
        return r.stdout

    def scan(self):
        self.cli("poke", ".", "--only", "trace")
        return self.ws.load_run()["findings"][0]["id"]

    def test_isolation_including_tex_and_stale_transcription(self):
        self.paper.write_text(self.paper.read_text() + r"\input{hidden}", encoding="utf-8")
        (self.root / "hidden.tex").write_text("PRIVATE utm_source=chatgpt.com A 2.417305582913 B 5.417305582913")
        (self.out / "text").mkdir(parents=True)
        (self.out / "text/extra.md").write_text("PRIVATE utm_source=chatgpt.com")
        (self.root / "private.py").write_text("import numpy as np\naccuracy = np.random.rand()")
        self.cli("poke", ".", "--stage", "internal", ok=False)
        self.cli("poke", ".", "--stage", "public", ok=False)
        self.cli("poke", ".", "--stage", "public", "--paper", "main.tex", "--evidence", ".", ok=False)
        self.cli("poke", ".", "--stage", "public", "--paper", "main.tex")
        public = self.ws.load_run()
        self.assertEqual(len(public["public_files"]), 1)
        self.assertNotIn("trace", public["lanes"])
        self.assertNotIn("code", public["lanes"])
        self.assertFalse(public["findings"])
        self.assertIn("TeX", str(public["unchecked"]))
        self.cli("add", "--title", "公开问题", "--where", "摘要", "--why", "可能翻转", "--observed", "88.6%")
        self.cli("poke", ".", "--stage", "internal", "--evidence", ".")
        inside = self.ws.load_run()
        self.assertEqual(inside["frozen_through"], 2)
        self.assertTrue({"trace", "code"} <= set(inside["lanes"]))
        self.assertIn("86.8", str(inside["findings"]))
        self.paper.write_text(r"\documentclass{article} Our test accuracy is 86.8\%.")
        self.cli("poke", ".", "--stage", "internal", ok=False)
        self.cli("poke", ".", "--stage", "recheck", "--paper", "main.tex")
        self.assertNotIn("private.py", str(self.ws.load_run()))
        self.assertEqual(json.loads((self.out / "provenance.json").read_text()), [])
        self.assertIn("86.8", (self.out / "provenance/0002.json").read_text())
        text = self.cli("roar")
        self.assertIn("需重核", text)
        self.assertIn("公开问题", text)
        self.assertIn("内部扫描", text)
        page = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertEqual(page.count('<li class="done">'), 3)
        for name in ("先偷袭自己", "逐条守住", "再偷袭一次"):
            self.assertIn(name, page)

    def test_gone_remains_open_and_workspaces_do_not_mix(self):
        fid = self.scan()
        self.cli("judge", fid, "--status", "confirmed", "--impact", "core", "--why", "转录错误",
                 "--refute", "超出舍入范围", "--evidence", "scores.json:1")
        self.data.unlink()
        for lane in ("trace", "stats", "refs"):
            self.cli("poke", ".", "--only", lane)
            self.assertIn(fid, self.cli("roar"))
            self.assertIn("需重核", (self.out / "report.html").read_text())
        self.cli("judge", fid, "--status", "cleared", "--why", "现已修正", "--evidence", "main.tex", ok=False)
        other = self.root / "other"
        other.mkdir()
        self.cli("poke", other, ok=False)
        self.cli("seal", other, ok=False)
        self.cli("seal", "main.tex", "no-such-file", ok=False)

    def test_changed_evidence_invalidates_without_rescan(self):
        fid = self.scan()
        self.cli("judge", fid, "--status", "cleared", "--why", "该记录为旧版", "--evidence", "scores.json")
        self.assertEqual(self.ws.merged()[1][0]["status"], "cleared")
        self.data.write_text("{}")
        self.assertIn("需重核", self.cli("roar"))
        self.assertEqual(self.ws.merged()[1][0]["status"], "candidate")
        self.cli("verify", ok=False)

    def test_invalid_judgements_and_atomic_batch(self):
        fid = self.scan()
        (self.root / "sheet.csv").write_text("v,w\n0.1,\n")
        valid = dict(id=fid, status="confirmed", impact="core", why="transcription", refute="not rounding", evidence=["sheet.csv!A2"])
        path = self.root / "jobs.json"
        for bad in (dict(why=" "), dict(refute="\t"), *[dict(evidence=[s]) for s in (
                "person:author", "text:", "text:ok", "url:", "recompute:", "recompute:t nan 24",
                "sheet.csv!B2", "sheet.csv!C3", "sheet.csv:0", "scores.json:99")]):
            with self.subTest(bad=bad):
                path.write_text(json.dumps([dict(valid, **bad)]))
                self.cli("judge", "--file", path, ok=False)
        path.write_text(json.dumps([valid, dict(valid, id="T-missing")]))
        self.cli("judge", "--file", path, ok=False)
        self.assertEqual(len(self.ws.events()), 1)
        self.cli("judge", fid, "--why", "复核", "--status", "cleared", "--evidence", "sheet.csv!A2",
                 "--evidence", "recompute:mean 0.61 0.62 0.63")
        self.assertAlmostEqual(self.ws.events()[-1]["payload"]["evidence"][1]["result"], .62)

    def test_no_coverage_and_no_silent_drops(self):
        (self.root / "supp.tex").write_text(r"\documentclass{article} Another result is 0.818.")
        (self.root / "broken.json").write_text("{")
        self.scan()
        self.assertEqual({f["where"][0] for f in self.ws.load_run()["findings"]}, {"main.tex", "supp.tex"})
        self.assertIn("broken.json", self.cli("roar"))
        self.cli("poke", ".", "--only", "images")
        self.assertFalse(self.ws.load_run()["lanes"])
        self.assertNotIn("没有待处理的问题", self.cli("roar"))
        (self.out / "provenance/0001.json").write_text("[]")
        self.cli("roar", ok=False)
        self.cli("verify", ok=False)

    def test_no_inputs_means_no_coverage(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.cli("poke", empty)
        self.assertFalse(self.ws.load_run()["lanes"])
        self.assertIn("未完成检查", self.cli("roar"))

    def test_identical_public_package_distinct_private_evidence(self):
        # Script checks the frozen observations and recomputes. Verdict selection is an author decision.
        self.paper.write_text(r"\documentclass{article} A and B baseline: 0.61, 0.62, 0.63. B method: 0.66, 0.67, 0.68.")
        observations = []
        for name, values, status in (("shared", [.61, .62, .63], "disclosure"),
                                     ("misplaced", [.71, .72, .73], "confirmed"), ("unknown", [], "insufficient")):
            self.out = self.root / name
            ws = core.Workspace(self.out)
            self.cli("poke", ".", "--stage", "public", "--paper", "main.tex")
            i = self.cli("add", "--title", "共享基线？", "--where", "Panel B", "--observed", "A=B", "--why", "排名可能翻转").strip()
            observations.append((ws.load_run()["public_digest"], i))
            self.data.write_text(json.dumps({"baseline": values, "shared": name == "shared"}))
            self.cli("poke", ".", "--stage", "internal", "--evidence", "scores.json")
            ev = ["--evidence", "scores.json", "--evidence", "recompute:mean " + " ".join(map(str, values))] if values else []
            if status == "confirmed":
                ev += ["--review", "main.tex:1", "B baseline", "B baseline: 0.61, 0.62, 0.63",
                       "--review", "scores.json:1", "B baseline", json.dumps(values)]
            self.cli("judge", i, "--status", status, "--impact", "core" if name != "shared" else "supporting",
                     "--why", name, "--refute", "B 独立运行", *ev)
            j = next(f for f in ws.merged()[1] if f["id"] == i)["judgement"]
            self.assertEqual(j["status"], status)
            if values:
                self.assertAlmostEqual(.67 - j["evidence"][1]["result"], .05 if name == "shared" else -.05)
        self.assertEqual(len(set(observations)), 1)

    def test_direct_recheck_relative_paths_and_rebind(self):
        parent = self.root.parent
        # Relative --paper works even when invoked outside the target directory.
        r = tiger("--out", self.out, "poke", self.root, "--stage", "public", "--paper", "main.tex", cwd=parent)
        self.assertEqual(r.returncode, 0)
        # Manuscript-only projects can move directly from public to recheck.
        self.paper.write_text(r"\documentclass{article} Our test accuracy is 86.8\%.", encoding="utf-8")
        self.cli("poke", ".", "--stage", "recheck", "--paper", "main.tex")
        self.assertEqual(self.ws.load_run()["stage"], "recheck")
        # Renaming the project directory requires explicit --rebind.
        moved = self.root / "renamed_project"
        moved.mkdir()
        (moved / "main.tex").write_text(r"\documentclass{article} Our test accuracy is 86.8\%.", encoding="utf-8")
        self.cli("poke", moved, "--stage", "recheck", "--paper", "main.tex", ok=False)
        self.cli("poke", moved, "--stage", "recheck", "--paper", "main.tex", "--rebind")
        self.cli("verify")


class Boundary(unittest.TestCase):
    def test_only_explicit_cited_public_items_leave(self):
        bib = [("refs.bib", "".join('@%s{%s,title={%s},author={Sensitive, Author}}\n' % (kind, key, key)
                    for key, kind in (("Published", "article"), ("Comment", "article"), ("Uncited", "article"),
                                      ("Draft", "unpublished"), ("Duplicate", "article"), ("Duplicate", "article"))))]
        text = r"\cite{Published,Draft,Duplicate} \nocite{Uncited} % \cite{Comment}"
        with patch.object(refs, "_get", return_value={"message": {"items": []}}) as call:
            refs.check(text, bib, "main.tex", preview=True)
            refs.check("10.1234/secret", [], "draft.md", online=True)
            refs.check(r"\nocite{*}", bib, "main.tex", online=True)
            call.assert_not_called()
            refs.check(text, bib, "main.tex", online=True)
            call.assert_called_once()
            url = unquote(call.call_args[0][0])
            self.assertTrue(url.endswith("=Published"))
            self.assertNotIn("Sensitive", url)

    def test_doi_and_cap_preview_match_network_requests(self):
        bib = [("refs.bib", "@article{a,doi={10.1234/public?draft=private},author={Secret},title={Metadata}}")]
        with patch.object(refs, "_get", return_value={"message": {}}) as http:
            refs.check(r"\cite{a}", bib, "x", online=True)
            http.assert_not_called()
            bib = [("refs.bib", "@article{a,doi={10.1234/public?utm_source=tracking},author={Secret},title={Metadata}}")]
            _, notes = refs.check(r"\cite{a}", bib, "x", preview=True)
            http.assert_not_called()
            self.assertIn("10.1234/public", str(notes))
            refs.check(r"\cite{a}", bib, "x", online=True)
            http.assert_called_once_with("https://api.crossref.org/works/10.1234/public")
        records = ["@article{c%d,title={Paper-%d},author={Secret}}" % (i, i) for i in range(600)]
        doc = r"\cite{" + ",".join("c%d" % i for i in range(420)) + "}"
        with patch.object(refs, "_get", return_value={"message": {"items": []}}) as http:
            _, notes = refs.check(doc, [("a.bib", "\n".join(records))], "x", online=True)
            self.assertEqual(http.call_count, 400)
            self.assertIn("20 条未查", str(notes))
            self.assertFalse(any("Secret" in c.args[0] for c in http.call_args_list))

    def test_paired_example_and_field_routing(self):
        self.assertAlmostEqual(mathx.p_t(.5 / (1 / 25**.5), 24), .01965, places=5)
        self.assertFalse(stats.check_text("t(24) = 2.50, p = 0.01965", "x"))
        cases = {"clinical": "patients placebo", "biomed-wetlab": "western blot antibody", "cs-ai": "benchmark transformer",
                 "omics-bioinfo": "RNA-seq GSEA", "chem-materials": "NMR catalyst", "physics-eng": "sensor calibration",
                 "social-econ": "Likert questionnaire", "math-theory": "theorem proof"}
        self.assertEqual(set(cases), set(intake.FIELDS))
        for field, text in cases.items():
            self.assertEqual(intake.classify(text)[0]["field"], field)
            self.assertTrue((ROOT / "references/fields" / (field + ".md")).is_file())
