"""Arithmetic, generators, readers and the ledger."""
import json
import random
import statistics as st
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pt import core, mathx, refs, rng, stats, tables, trace  # noqa: E402


def tiger(*args, cwd=None, ok=True):
    r = subprocess.run([sys.executable, str(ROOT / "scripts/tiger.py"), *map(str, args)], capture_output=True, text=True, encoding="utf-8", cwd=cwd)
    if ok and r.returncode:
        raise AssertionError(r.stdout + r.stderr)
    return r


class Maths(unittest.TestCase):
    def test_tails(self):                                   # reference values from SciPy
        for got, want in ((mathx.p_t(2.2, 28), 0.0362254848), (mathx.p_f(3.4, 2, 57), 0.0402757877), (mathx.p_chi2(3.2, 1), 0.0736382701), (mathx.p_r(0.3, 48), 0.03428618), (mathx.p_z(1.96), 0.0499957903)):
            self.assertAlmostEqual(got, want, places=8)

    def test_grim(self):
        self.assertFalse(mathx.grim("2.13", 5)[0])
        self.assertTrue(mathx.grim("2.20", 5)[0])
        self.assertFalse(mathx.grim("3.45", 20 - 1)[0])     # 65/19 = 3.42, 66/19 = 3.47
        self.assertTrue(mathx.grim("3.45", 10, items=2)[0])

    def test_grimmer_never_rejects_real_data(self):
        r = random.Random(3)
        for _ in range(300):
            v = [r.randint(1, 9) for _ in range(r.randint(3, 40))]
            self.assertTrue(mathx.grimmer("%.2f" % st.mean(v), "%.2f" % st.stdev(v), len(v)), v)

    def test_two_group_invalid_sample_size(self):
        with self.assertRaises(ValueError):
            mathx.two_group("1.0", "0.2", 1, "2.0", "0.2", 1)


class Generators(unittest.TestCase):
    def near(self, got, want):
        for a, b in zip(got, want):
            self.assertAlmostEqual(a, b, places=7)

    def test_published_first_draws(self):
        self.near(rng.numpy_uniform(42, 3), [0.37454012, 0.95071431, 0.73199394])
        self.near(rng.numpy_normal(42, 4), [0.49671415, -0.1382643, 0.64768854, 1.52302986])
        self.near(rng.r_runif(42, 3), [0.914806043, 0.937075413, 0.286139535])
        self.near(rng.r_rnorm(123, 3), [-0.560475647, -0.230177489, 1.558708314])

    def test_no_match_on_unseeded_noise(self):
        r, idx = random.Random(987654321), rng.index()
        self.assertFalse([1 for _ in range(120) if idx.best([round(r.gauss(3, 1), 3) for _ in range(20)], 3)])


class Readers(unittest.TestCase):
    def test_xlsx_with_formula_and_shared_strings(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.xlsx"
            ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("xl/workbook.xml", '<workbook %s xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="S" sheetId="1" r:id="r1"/></sheets></workbook>' % ns)
                z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>')
                z.writestr("xl/sharedStrings.xml", "<sst %s><si><t>dose</t></si></sst>" % ns)
                z.writestr("xl/worksheets/sheet1.xml", '<worksheet %s><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c></row><row r="2"><c r="A2"><v>1.5</v></c><c r="C2"><f>A2*2</f><v>3</v></c></row></sheetData></worksheet>' % ns)
            s = tables.load_sheets(p)[0]
            self.assertEqual(s.rows, [["dose"], ["1.5", "", "3"]])
            self.assertEqual(s.formulas, {(1, 2)})

    def test_latex_table(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.tex"
            p.write_text(r"\begin{tabular}{lc}\toprule A & B \\ \midrule \textbf{x} & $1.2 \pm 0.1$ \\ % note" + "\n" + r"\end{tabular}")
            self.assertEqual(tables.read_document(p)[1][0][1], [["A", "B"], ["x", "1.2 ± 0.1"]])


class Text(unittest.TestCase):
    def kinds(self, text):
        return {f["check"] for f in stats.check_text(text, "x")}

    def test_p_values(self):
        self.assertEqual(self.kinds("t(28) = 2.20, p = .036"), set())
        self.assertEqual(self.kinds("t(28) = 2.20, p = .018"), set())          # one-sided
        self.assertEqual(self.kinds("F(2, 57) = 1.10, p = .003"), {"p_recompute"})
        self.assertEqual(self.kinds("χ2(1, N = 90) = 3.20, p < .05"), {"p_recompute"})

    def test_intervals(self):
        self.assertEqual(self.kinds("OR 1.45 (95% CI 1.02–2.06), p = 0.04"), set())
        self.assertEqual(self.kinds("OR 1.45 (95% CI 1.52–2.06), p = 0.04"), {"ci_estimate"})

    def test_swap(self):
        self.assertTrue(trace._swap("87.6", "86.7"))
        self.assertFalse(trace._swap("87.6", "87.7"))

    def test_bib(self):
        e = refs.parse_bib('@article{a, title={The {BERT} model}, author="Doe, J", year=2020}')[0]
        self.assertEqual((e["title"], e["author"], e["year"]), ("The BERT model", "Doe, J", "2020"))


class Ledger(unittest.TestCase):
    def test_judging_needs_evidence_and_edits_are_visible(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            r = random.Random(918273)
            v = [r.gauss(1, 0.1) for _ in range(20)]
            rows = "\n".join("%.3f,%.3f" % (round(x, 3), round(x, 3) + 0.2) for x in v)
            (d / "fig.csv").write_text("Fig. 1a KO1,KO2\n" + rows)
            tiger("poke", "fig.csv", "--only", "data", cwd=d)
            run = json.loads((d / ".paper-tiger/runs/0001.json").read_text(encoding="utf-8"))
            fid = next(f["id"] for f in run["findings"] if f["check"] == "reuse")
            base = ["judge", fid, "--status", "confirmed", "--impact", "core", "--why", "粘贴错列"]
            self.assertNotEqual(tiger(*base, cwd=d, ok=False).returncode, 0)                                  # no evidence
            self.assertNotEqual(tiger(*base, "--evidence", "fig.csv", cwd=d, ok=False).returncode, 0)         # no refutation
            self.assertNotEqual(tiger(*base, "--evidence", "nope.csv", "--refute", "x", cwd=d, ok=False).returncode, 0)
            tiger(*base, "--evidence", "fig.csv:2", "--refute", "不是共享对照", cwd=d)
            self.assertIn("一戳就破", tiger("roar", cwd=d).stdout)
            tiger("verify", cwd=d)
            (d / "fig.csv").write_text("Fig. 1a KO1,KO2\n" + rows + "\n1.111,1.222")
            self.assertEqual(tiger("verify", cwd=d, ok=False).returncode, 1)                                  # evidence moved
            led = d / ".paper-tiger/ledger.jsonl"
            led.write_text(led.read_text(encoding="utf-8").replace("粘贴错列", "没有问题"), encoding="utf-8")
            self.assertEqual(core.Workspace(d / ".paper-tiger").check_chain(), [2])                           # ledger edited


if __name__ == "__main__":
    unittest.main()
