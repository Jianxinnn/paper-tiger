"""Planted errors are found, clean twins stay quiet, and the retracted public case is reproduced."""
import json
import shutil
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_cases import BUILD, PLANTED, main as make  # noqa: E402
from test_core import ROOT, tiger  # noqa: E402

PIZZA = ROOT / "tests/fixtures/pizza_retracted.md"


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        make(cls.tmp)
        shutil.copy(PIZZA, cls.tmp)
        names = [n + s for n in BUILD for s in ("", "_clean")] + ["pizza_retracted.md"]

        def run(n):
            tiger("--out", cls.tmp / ("o_" + n), "poke", cls.tmp / n)
            return json.loads((cls.tmp / ("o_" + n) / "runs/0001.json").read_text(encoding="utf-8"))
        with ThreadPoolExecutor(4) as ex:
            cls.runs = dict(zip(names, ex.map(run, names)))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def kinds(self, name, *strengths):
        return {f["lane"] + "/" + f["check"] for f in self.runs[name]["findings"] if not strengths or f["strength"] in strengths}

    def test_planted_errors_are_reported(self):
        for name, want in PLANTED.items():
            self.assertLessEqual(want, self.kinds(name, "strong", "medium"), name)

    def test_clean_twins_have_no_strong_lead(self):
        for name in BUILD:
            self.assertEqual(self.kinds(name + "_clean", "strong"), set(), name)

    def test_field_hints(self):
        for name, field in (("ai_paper", "cs-ai"), ("biomed_paper", "biomed-wetlab"), ("clinical_paper", "clinical")):
            self.assertEqual(self.runs[name]["field_hints"][0]["field"], field)

    def test_retracted_public_paper(self):
        fs = {f["check"]: f for f in self.runs["pizza_retracted.md"]["findings"]}
        self.assertLessEqual({"grim", "group_test", "n_conflict", "n_sum"}, set(fs))
        self.assertTrue(any("133" in o for o in fs["n_sum"]["observed"]) or "133" in fs["n_sum"]["why"])

    def test_recheck_reports_what_changed(self):
        out = self.tmp / "recheck"
        shutil.copytree(self.tmp / "ai_paper", self.tmp / "proj")
        tiger("--out", out, "poke", self.tmp / "proj")
        shutil.copy(self.tmp / "ai_paper_clean/src/train.py", self.tmp / "proj/src/train.py")
        tiger("--out", out, "poke", self.tmp / "proj")
        text = tiger("--out", out, "roar").stdout
        self.assertIn("消失 4", text)
        self.assertIn("新增 0", text)

    def test_judge_figure_embeds_and_detects_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "paper.md").write_text("# Demo\nWe report accuracy 91.2% on n=10.\n", encoding="utf-8")
            (d / "note.txt").write_text("evidence check\n", encoding="utf-8")
            (d / "chart.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40"><script>alert(1)</script><rect width="80" height="20"/></svg>', encoding="utf-8")
            tiger("--out", d / "o", "poke", d / "paper.md")
            fid = tiger("--out", d / "o", "add", "--title", "自定义核对项", "--where", "paper.md:2", "--observed", "示例现象", "--why", "示例理由").stdout.strip()
            tiger("--out", d / "o", "judge", fid, "--status", "confirmed", "--impact", "supporting", "--why", "已核实", "--refute", "已排除正当解释",
                  "--evidence", "note.txt", "--figure", "chart.svg::独立复算对比图", "--base", d)
            tiger("--out", d / "o", "roar")
            html_out = (d / "o/report.html").read_text(encoding="utf-8")
            self.assertIn("独立复算对比图", html_out)
            self.assertIn('<rect width="80" height="20"/>', html_out)
            self.assertNotIn("<script>", html_out)
            tiger("--out", d / "o", "verify")
            (d / "chart.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>', encoding="utf-8")
            res = tiger("--out", d / "o", "verify", ok=False)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("需重核", tiger("--out", d / "o", "roar").stdout)


try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None


@unittest.skipUnless(np, "needs numpy and pillow")
class Pictures(unittest.TestCase):
    def test_copies_found_and_lookalikes_ignored(self):
        r = np.random.default_rng(918273)

        def cells(s=420):
            a = np.full((s, s), 30.0)
            yy, xx = np.mgrid[:s, :s]
            for _ in range(55):
                y, x = r.uniform(0, s, 2)
                h, w, t = r.uniform(8, 24), r.uniform(8, 24), r.uniform(0, 3.14)
                u, v = ((xx - x) * np.cos(t) + (yy - y) * np.sin(t)) / w, (-(xx - x) * np.sin(t) + (yy - y) * np.cos(t)) / h
                a += r.uniform(60, 190) * np.exp(-(u * u + v * v) * 1.5)
            return np.clip(a + r.normal(0, 5, (s, s)), 0, 255).astype(np.uint8)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b, c = cells(), cells(), cells()
            Image.fromarray(a).save(d / "a.png")
            Image.fromarray(b).save(d / "b.png")
            Image.fromarray(np.rot90(a).copy()).save(d / "a_rot.jpg", quality=80)
            c[20:220, 180:400] = b[180:380, 20:240]
            Image.fromarray(c).save(d / "splice.jpg", quality=85)
            tiger("--out", d / "o", "poke", d, "--only", "images")
            fs = json.loads((d / "o/runs/0001.json").read_text(encoding="utf-8"))["findings"]
            self.assertEqual({tuple(f["where"]) for f in fs if f["strength"] == "strong"}, {("a.png", "a_rot.jpg"), ("b.png", "splice.jpg")})
            self.assertTrue(all(f.get("visual", {}).get("kind") == "image_match" for f in fs if f["strength"] == "strong"))
            tiger("--out", d / "o", "roar")
            html_out = (d / "o/report.html").read_text(encoding="utf-8")
            self.assertIn("data:image/jpeg;base64,", html_out)

    def test_vector_curves_shift_and_below_zero_with_clean_controls(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("needs pymupdf")
        rng = np.random.default_rng(7)
        xs = np.linspace(0, 5, 40)
        y_base = 200 + 45 * xs + rng.normal(0, 35, len(xs))
        y_shift = y_base - 20.0
        y_neg = np.concatenate([[-18.0, -12.0], np.linspace(10, 400, len(xs) - 2)])
        y_flat1, y_flat2 = np.full(len(xs), 400.0), np.full(len(xs), 350.0)
        y_line1, y_line2 = np.linspace(50, 500, len(xs)), np.linspace(30, 480, len(xs))

        def draw_panel(pg, x0, y0, w, h, title, yticks, curves):
            pg.draw_rect(pymupdf.Rect(x0, y0, x0 + w, y0 + h), color=(0, 0, 0), fill=(1, 1, 1), width=0.5)
            pg.insert_text((x0 + 10, y0 - 2), title, fontsize=7)
            ylo, yhi = min(yticks), max(yticks)
            py = lambda v: y0 + h - (v - ylo) / (yhi - ylo) * h
            px = lambda v: x0 + v / 5.0 * w
            for yt in yticks:
                yy = py(yt)
                pg.draw_line((x0 - 3, yy), (x0, yy), color=(0, 0, 0), width=0.5)
                pg.insert_text((x0 - 22, yy + 2), str(yt), fontsize=6)
            for xt in (0, 1, 2, 3, 4, 5):
                xx = px(xt)
                pg.draw_line((xx, y0 + h), (xx, y0 + h + 3), color=(0, 0, 0), width=0.5)
                pg.insert_text((xx - 2, y0 + h + 8), str(xt), fontsize=6)
            for col, ys in curves:
                sh = pg.new_shape()
                sh.draw_polyline([pymupdf.Point(px(x), py(y)) for x, y in zip(xs, ys)])
                sh.finish(color=col, width=0.8, closePath=False)
                sh.commit()

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            doc = pymupdf.open()
            p1 = doc.new_page(width=600, height=500)
            draw_panel(p1, 50, 50, 180, 120, "TaskA", [0, 200, 400, 600], [((0.1, 0.4, 0.8), y_base), ((0.2, 0.2, 0.2), y_flat1), ((0.5, 0.5, 0.1), y_line1)])
            draw_panel(p1, 300, 50, 180, 120, "TaskA-Abl", [0, 200, 400, 600], [((0.6, 0.2, 0.7), y_shift), ((0.1, 0.4, 0.8), y_base), ((0.8, 0.2, 0.2), y_neg)])
            draw_panel(p1, 50, 240, 180, 120, "Control-Linear", [0, 200, 400, 600], [((0.2, 0.2, 0.2), y_flat2), ((0.5, 0.5, 0.1), y_line2)])
            draw_panel(p1, 300, 240, 180, 120, "Control-Signed", [-100, 0, 100, 200], [((0.1, 0.6, 0.2), np.linspace(-25, 150, len(xs)))])
            doc.save(d / "vec.pdf")
            doc.close()
            tiger("--out", d / "o", "poke", d, "--only", "images")
            fs = json.loads((d / "o/runs/0001.json").read_text(encoding="utf-8"))["findings"]
            shifts = [f for f in fs if f["check"] == "vector_curve_shift"]
            negs = [f for f in fs if f["check"] == "vector_curve_below_zero"]
            self.assertEqual(len(shifts), 1)
            self.assertEqual(shifts[0]["where"], ["vec.pdf›p1(TaskA)", "vec.pdf›p1(TaskA-Abl)"])
            self.assertIn("-20.00", shifts[0]["observed"][0])
            self.assertEqual(shifts[0]["visual"]["kind"], "vector_shift")
            self.assertEqual(len(negs), 1)
            self.assertEqual(negs[0]["where"], ["vec.pdf›p1(TaskA-Abl)"])
            self.assertEqual(negs[0]["visual"]["kind"], "vector_below_zero")
            same = [f for f in fs if f["check"] == "vector_curve_same"]
            self.assertEqual([(f["strength"], f["where"]) for f in same], [("weak", ["vec.pdf›p1(TaskA)", "vec.pdf›p1(TaskA-Abl)"])])
            tiger("--out", d / "o", "roar")
            html_zh = (d / "o/report.html").read_text(encoding="utf-8")
            self.assertIn('<svg class="vis-svg"', html_zh)
            self.assertIn("PDF 矢量曲线叠加与逐点差值核对", html_zh)
            self.assertIn("逐点差值（曲线 B − 曲线 A）", html_zh)
            self.assertIn("PDF 矢量曲线跌破 0 刻度线核对", html_zh)
            tiger("--out", d / "o", "roar", "--lang", "en")
            html_en = (d / "o/report.html").read_text(encoding="utf-8")
            self.assertIn("PDF Vector Curve Overlay &amp; Pointwise Difference", html_en)

    def test_unit_changes_are_not_strong_leads(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("needs pymupdf")
        sys.path.insert(0, str(ROOT / "scripts"))
        from pt import images
        xs = np.linspace(0, 5, 40)
        y = 300 + 12 * xs + np.random.default_rng(3).normal(0, 9, len(xs))
        for other, strength in ((y - 273.15, "medium"), (y / 1000, "medium"), (y - 60, "strong")):
            panels = [{"title": t, "rect": pymupdf.Rect(0, 0, 9, 9), "y_min_tick": float(v.min()), "y_span": float(np.ptp(v)), "y0_px": 0.0, "bands": [],
                       "curves": [{"x": xs, "y": v, "raw_y": v, "rgb": (0, 0, 1)}]} for t, v in (("A", y), ("B", other))]
            with tempfile.TemporaryDirectory() as d, mock.patch.object(images, "_vec_panels", return_value=panels), mock.patch.object(images, "_crop_panel", return_value=None):
                doc = pymupdf.open()
                doc.new_page()
                doc.save(Path(d) / "unit.pdf")
                doc.close()
                out = images._check_vectors([Path(d)], Path(d))[0]
            self.assertEqual([(f["check"], f["strength"]) for f in out], [("vector_curve_shift", strength)])
        self.assertFalse(images._textured(np.zeros((2, 10), np.float32), np.zeros((2, 10), np.float32)))


if __name__ == "__main__":
    unittest.main()
