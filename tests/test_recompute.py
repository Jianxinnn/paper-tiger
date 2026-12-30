"""Cross-domain controls for counted rates, reported precision and source checks."""
import json
import tempfile
import unittest
from pathlib import Path

from test_core import core, tiger
from pt import rates, tables, stats


class Arithmetic(unittest.TestCase):
    def test_missing_bounds_and_rank(self):
        # Clinical response: missing outcomes could reverse the order.
        result = tiger("calc", "rates", 6, 12, 4, 7, 10, 0).stdout
        self.assertIn("75%", result)
        self.assertIn("50%", result)
        self.assertIn("83.333", result)
        self.assertIn("可逆", result)
        self.assertIn("稳定", tiger("calc", "rates", 8, 10, 1, 2, 10, 1).stdout)
        for bad in [(3, 4, 2), (-1, 20, 0), (0, 0, 0), (1.5, 9, 1), (0, 5, 5)]:
            self.assertNotEqual(tiger("calc", "rates", *bad, ok=False).returncode, 0)

    def test_raw_ratio_and_rounded_threshold(self):
        self.assertIn("2.5", tiger("calc", "ratio", 2, 20, 1, 25).stdout)
        # 2.5 / 0.8 displayed vs exact 1/40 divided by 1/120.
        self.assertIn("跨阈值", tiger("calc", "rounded", "2.5", "0.8", "3").stdout)
        self.assertIn("稳定", tiger("calc", "rounded", "2.50", "0.80", "3").stdout)
        self.assertIn("跨阈值", tiger("calc", "rounded", "0.050", "0.05").stdout)
        self.assertNotEqual(tiger("calc", "ratio", 1, 5, 0, 3, ok=False).returncode, 0)
        self.assertNotEqual(tiger("calc", "rounded", "3.0", "0.0", "2", ok=False).returncode, 0)

    def test_counts_and_hypotheses(self):
        # Production rejects and survey response use the same partition convention.
        data = [["n_events","n_total","n_missing","reported_pct"],
                ["8","20","4","50.0"],["8","20","4","40.0"],["8","20","4","60.0"],["8","20","4","65.0"]]
        hits, notes, gaps = rates.check(tables.Sheet("counts.csv","", data))
        self.assertEqual(len(hits), 1)
        self.assertIn("第5行", str(hits))
        self.assertIn("8/16", str(notes))
        self.assertFalse(gaps)
        data[1][2] = ""
        self.assertTrue(rates.check(tables.Sheet("counts.csv","",data))[2])

    def test_layout_is_conditional_and_does_not_pool_subsets(self):
        text = "Group   n   Missing   Response (%)\nSite A   15   3   25.0\nSubset   10   0   30.0\n"
        notes = rates.layout(text,"study.pdf")
        self.assertIn("3/12", str(notes))
        self.assertIn("3/10", str(notes))
        self.assertNotIn("6/22", str(notes))
        self.assertFalse(rates.layout(text.replace("Missing","SE"),"study.pdf"))
        self.assertFalse(rates.layout(text.replace("Response","Weighted Response"),"study.pdf"))
        self.assertFalse(rates.layout(text.replace("15   3","4000   3").replace("10   0","4000   0"),"study.pdf"))

    def test_thresholds_are_prompts_not_errors(self):
        text = "Exposure was more than 12 times that of controls. 产量提高到原来的1.8倍。"
        self.assertIn("12 times", str(rates.claims(text,"m")))
        self.assertIn("1.8倍", str(rates.claims(text,"m")))
        self.assertFalse(rates.claims("Samples were washed three times. We trained for 12 epochs.","m"))


    def test_source_numbers_and_rounded_match(self):
        quotes = [{"quote": "rate 33.3%"}, {"quote": "1/3"}]
        for expr, result in (("rate 1 3 0", 100/3), ("rate 1 4 0", 25)):
            with self.assertRaises(ValueError):
                rates.verify_inputs(quotes + [dict(ref="recompute:" + expr, result=result)])
        rates.verify_inputs([{"quote":"failure 12%"}, {"quote":"N=44 missing=4 events=6"},
                             dict(ref="recompute:diff 44 4",result=40),
                             dict(ref="recompute:rate 6 40 0",result=15)])
        # Float drift tolerance and unit-scale constants (100 / 1 / 2) in chained arithmetic.
        rates.verify_inputs([{"quote": "0.1 and 0.2 vs 0.5"}, {"quote": "0.868"},
                             dict(ref="recompute:sum 0.1 0.2", result=0.1 + 0.2),
                             dict(ref="recompute:diff 0.5 0.3", result=0.2),
                             dict(ref="recompute:product 0.868 100", result=86.8)])
        with self.assertRaises(ValueError):
            rates.verify_inputs([{"quote": "0.868"}, dict(ref="recompute:product 100 1", result=100.0)])
        with self.assertRaises(ValueError):
            rates.verify_inputs([{"quote": "rate 24%"}, {"quote": "5 cases"}, dict(ref="recompute:rate 5 100 0", result=5.0)])

    def test_same_means_are_not_proof_of_identical_samples(self):
        def table(n):
            return [["Measure","Group (n=%d)" % n,"B (n=8)"],
                    ["Height","1.50 (0.30)","2.13 (0.10)"]]
        fs = stats.check_tables([("All",table(60)),("Subset",table(22))],"study")
        signal = next(f for f in fs if f["check"] == "n_conflict")
        self.assertNotEqual(signal["strength"], "strong")
        self.assertIn("子集", str(signal["benign"]))

    def test_chinese_and_english_headers_and_ties(self):
        self.assertTrue(rates.layout("组别   总数   失访数   治愈率（%）\n甲   7   2   20.0%", "a.pdf"))
        self.assertTrue(rates.layout("Region   n   NA   Rejects (%)\nA   6   1   20.0\nNA = Missing Count", "b.pdf"))
        self.assertIn("可能并列", rates.compare([3,6,0,5,10,0]))
        table = tables.Sheet("s.csv", "", [["n_events","n_total","n_missing","weight"],["1","5","2","3"]])
        hits, notes, gaps = rates.check(table)
        self.assertFalse(hits or notes)
        self.assertTrue(gaps)


class Review(unittest.TestCase):
    def test_staged_confirmation_checks_both_sources_and_recalculation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"paper.md").write_text("Trial A outcome was 24%.\nTrial A: 5/20 cases.\n")
            def cli(*args, ok=True):
                return tiger(*args,cwd=root,ok=ok)
            cli("poke",".","--stage","public","--paper","paper.md")
            fid = cli("add","--title","数值不符","--where","正文","--observed","24%","--why","分母").stdout.strip()
            cli("poke",".","--stage","internal")
            review = [["paper.md:1","A outcome","outcome was 24%"],["paper.md:2","A outcome","5/20 cases"]]
            good = dict(id=fid,status="confirmed",impact="supporting",why="25% 与 24% 不符",
                        refute="核对同一终点和舍入",review=review,evidence=["paper.md","recompute:rate 5 20 0"])
            ws = core.Workspace(root/".paper-tiger")
            for change in [dict(review=[]),dict(review=[review[0]]*2),dict(evidence=["paper.md"]),
                           dict(review=[review[0],["paper.md:2","subset","5/20 cases"]]),
                           dict(review=[review[0],["paper.md:2","A outcome","6/20 cases"]]),
                           dict(review=[["paper.md:1","A outcome","4%"],review[1]]),
                           dict(evidence=["paper.md","recompute:rate 5 22 0"]),
                           dict(evidence=["paper.md","recompute:rate 5 0 0"])]:
                (root/"j.json").write_text(json.dumps([dict(good,**change)]))
                r = cli("judge","--file","j.json",ok=False)
                self.assertNotEqual(r.returncode,0)
                self.assertNotIn("Traceback", r.stderr)
                self.assertFalse(any(e["kind"]=="judge" for e in ws.events()))
            (root/"j.json").write_text(json.dumps([good]))
            cli("judge","--file","j.json")
            self.assertIn("A outcome",cli("roar").stdout)
            self.assertIn("5/20 cases",(ws.root/"report.html").read_text())
            self.assertEqual(ws.events()[-1]["payload"]["evidence"][1]["result"],25)
            (root/"paper.md").write_text("Changed")
            self.assertIn("需重核",cli("roar").stdout)


    def test_cell_reread_changes_and_undeclared_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"paper.md").write_text("Failure 7%")
            (root/"batch.csv").write_text("events,total\n8,100\n")
            (root/"other.csv").write_text("events,total\n8,100\n")
            tiger("poke",".","--stage","public","--paper","paper.md",cwd=root)
            fid = tiger("add","--title","Failure","--where","Table","--observed","7%","--why","counts",cwd=root).stdout.strip()
            tiger("poke",".","--stage","internal","--evidence","batch.csv",cwd=root)
            args = ["judge",fid,"--status","confirmed","--impact","supporting","--why","8%","--refute","Same lot",
                    "--evidence","recompute:rate 8 100 0","--review","paper.md:1","Lot A","Failure 7%",
                    "--review","batch.csv!A2","Lot A","8","--review"]
            bad = tiger(*args,"other.csv!B2","Lot A","100",cwd=root,ok=False)
            self.assertNotEqual(bad.returncode,0)
            self.assertNotIn("Traceback",bad.stderr)
            tiger(*args,"batch.csv!B2","Lot A","100",cwd=root)
            (root/"batch.csv").write_text("events,total\n7,100\n")
            self.assertIn("需重核",tiger("roar",cwd=root).stdout)

    def test_multiline_review_span_and_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lines = ["Our wrapped sentence claims", "accuracy of 88.6% on test.", "Observed 86.8%."] + ["filler"] * 25
            (root / "paper.md").write_text("\n".join(lines) + "\n")
            tiger("poke", ".", "--stage", "public", "--paper", "paper.md", cwd=root)
            fid = tiger("add", "--title", "跨行核验", "--where", "正文", "--observed", "88.6%", "--why", "差错", cwd=root).stdout.strip()
            tiger("poke", ".", "--stage", "internal", cwd=root)
            base = ["judge", fid, "--status", "confirmed", "--impact", "supporting", "--why", "差 1.8 个百分点",
                    "--refute", "同口径", "--evidence", "recompute:diff 88.6 86.8"]
            # Span exceeding 20 lines is rejected.
            bad = tiger(*base, "--review", "paper.md:1-25", "test acc", "claims accuracy of 88.6%",
                        "--review", "paper.md:3", "test acc", "Observed 86.8%", cwd=root, ok=False)
            self.assertNotEqual(bad.returncode, 0)
            # Tight 2-line span accepts wrapped text.
            tiger(*base, "--review", "paper.md:1-2", "test acc", "claims accuracy of 88.6%",
                  "--review", "paper.md:3", "test acc", "Observed 86.8%", cwd=root)
