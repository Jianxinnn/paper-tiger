"""Paired controls for cross-checks that need more than a suspicious number."""
import json
import random
import tempfile
import unittest
from pathlib import Path

from test_core import ROOT, stats, tiger
from pt import code, data, revise, rng, tables


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def scan(self, files, *args, ok=True):
        for name, contents in files.items():
            (self.root / name).write_text(contents, encoding="utf-8")
        result = tiger("poke", ".", *args, cwd=self.root, ok=ok)
        if not ok:
            return result
        out = self.root / ".paper-tiger"
        run = json.loads(sorted((out / "runs").glob("*.json"))[-1].read_text(encoding="utf-8"))
        self.assertNotIn("检查器出错", str(run["unchecked"]))
        self.notes, self.gaps = str(run["notes"]), str(run["unchecked"])
        self.prov = json.loads((out / "provenance.json").read_text(encoding="utf-8"))
        return {f["check"]: f for f in run["findings"]}

    def test_overlap_scope_and_privacy(self):
        files = {"paper.md": "Patients were split at the patient level.",
                 "manifest.csv": "dataset,fold,patient_id,split\nA,1,PRIVATE27,train\nA,2,PRIVATE27,test\nB,1,PRIVATE27,test\n"}
        self.assertNotIn("split_overlap", self.scan(files, "--only", "data"))
        files["manifest.csv"] += "A,1,PRIVATE27,test\n"
        f = self.scan(files, "--only", "data")["split_overlap"]
        self.assertIn("patient_id", str(f))
        self.assertNotIn("PRIVATE27", str(f))
        self.assertIn("5", str(f["observed"]))

    def test_public_then_internal_separate_files(self):
        self.scan({"paper.md": "A test set was held out.", "train.csv": "sample_id\na\nb\n",
                   "test.csv": "sample_id\nb\nc\n"}, "--stage", "public", "--paper", "paper.md", "--field", "cs-ai")
        self.assertNotIn("train.csv", self.notes)
        self.assertIn("split_overlap", self.scan({}, "--stage", "internal", "--evidence", "train.csv", "--evidence", "test.csv"))
        self.assertNotIn("split_overlap", self.scan({}, "--stage", "recheck", "--paper", "paper.md"))

    def test_future_features_and_label_conflict(self):
        csv = ("sample_id,split,label,feature_available_at,prediction_time\n"
               "p1,train,0,2024-01-01T10:30:00+08:00,2024-01-01T03:00:00Z\n"
               "p1,train,1,2024-02-02,2024-02-01\n")
        f = self.scan({"data.csv": csv}, "--only", "data")
        self.assertTrue({"future_feature", "label_conflict"} <= set(f))
        self.assertNotIn("future_feature", self.scan({"data.csv": csv.replace("2024-02-02", "2024-01-01")}, "--only", "data"))
        slash = ("sample_id,split,label,feature_available_at,prediction_time\n"
                 "p1,train,0,2024/02/02,2024/02/01\n"
                 "p2,train,1,2024-01-01T10:00:00Z,2024-01-01T10:00:00\n")
        f = self.scan({"data.csv": slash}, "--only", "data")
        self.assertIn("future_feature", f)
        self.assertIn("缺失或无法解析", self.gaps)

    def test_batch_and_denominator(self):
        csv = "condition,batch,n_events,n_total\nA,1,3,2\nA,1,1,2\nB,2,1,2\nB,2,1,2\n"
        f = self.scan({"metadata.csv": csv}, "--only", "data")
        self.assertTrue({"batch_confounded", "event_count"} <= set(f))
        balanced = csv.replace("A,1,3", "A,2,1").replace("B,2,1", "B,1,1", 1)
        self.assertFalse({"batch_confounded", "event_count"} & self.scan({"metadata.csv": balanced}, "--only", "data").keys())

    def test_prediction_recomputation(self):
        csv = "sample_id,split,y_true,y_pred\ns0,train,A,A\ns1,test,A,A\ns2,test,B,A\n"
        self.scan({"paper.md": "Test accuracy was 90.0%.", "predictions.csv": csv}, "--only", "trace")
        self.assertEqual(self.prov[0]["status"], "conflict")
        self.assertIn("1/2", str(self.prov[0]["source"]))
        self.scan({"paper.md": "Test accuracy was 50.0%."}, "--only", "trace")
        self.assertEqual(self.prov[0]["status"], "traced")
        for bad in (csv + "s2,test,B,B\n", csv.replace("B,A", "B,"), csv.replace("B,A", "B,0.9")):
            self.scan({"predictions.csv": bad}, "--only", "trace")
            self.assertNotIn("traced", [x["status"] for x in self.prov])
            self.assertIn("准确率", self.gaps)
        kfold = ("sample_id,fold,split,y_true,y_pred\n"
                 "s1,1,test,A,A\ns2,1,test,B,A\n"
                 "s3,2,test,A,A\ns4,2,test,B,B\n")
        self.scan({"paper.md": "Test accuracy was 90.0%.", "predictions.csv": kfold}, "--only", "trace")
        self.assertEqual(self.prov[0]["status"], "conflict")
        self.assertIn("75", str(self.prov[0]["source"]))
        self.scan({"paper.md": "Test accuracy was 75.0%.", "predictions.csv": kfold}, "--only", "trace")
        self.assertEqual(self.prov[0]["status"], "traced")

    def test_configuration_and_metric_match(self):
        paper = "We used a batch size of 32, a learning rate of 0.001 and 5-fold cross-validation. We report macro-F1."
        files = {"paper.md": paper, "config.json": '{"batch_size":64,"lr":1e-3}',
                 "eval.py": "cv = KFold(n_splits=10)\nf = f1_score(y, p, average='micro')"}
        f = self.scan(files, "--only", "code")
        self.assertTrue({"method_batch_size", "method_folds", "method_f1"} <= set(f))
        self.assertNotIn("method_lr", f)
        self.assertIn("paper.md", str(f["method_f1"]["where"]))
        self.assertIn("eval.py", str(f["method_f1"]["where"]))
        self.assertIn("config.json", str(f["method_batch_size"]["where"]))
        files.update({"config.json": '{"batch_size":32,"lr":1e-3}', "eval.py": files["eval.py"].replace("micro", "macro").replace("10", "5")})
        self.assertFalse(self.scan(files, "--only", "code"))

    def test_ambiguous_parameter_and_chinese_config(self):
        f = self.scan({"paper.md": "本方法学习率为 0.01，批大小为 16。", "train.yaml": "lr: 0.001\nbatch_size: 16\n"}, "--only", "code")
        self.assertIn("method_lr", f)
        self.assertNotIn("method_batch_size", f)
        f = self.scan({"paper.md": "学习率为 0.01。另一个模型的学习率为 0.1。"}, "--only", "code")
        self.assertNotIn("method_lr", f)
        self.assertIn("多个", self.gaps)
        self.assertIn("0.01", self.gaps)
        self.assertIn("paper.md:1", self.gaps)

    def test_python_dataflow_and_validation(self):
        bad = "z = StandardScaler().fit_transform(X)\nscores = cross_val_score(model, z, y)\nmodel.fit(X_train, y_train, validation_data=(X_test, y_test))"
        f = self.scan({"train.py": bad}, "--only", "code")
        self.assertTrue({"leak_fit", "test_validation"} <= set(f))
        clean = ("def preprocess(X):\n    return scaler.fit_transform(X)\n"
                 "def unrelated(Z):\n    return train_test_split(Z)\n"
                 "model.fit(X_train, y_train, validation_data=(X_val, y_val))")
        self.assertFalse(self.scan({"train.py": clean}, "--only", "code"))

    def test_named_scientific_quantities_and_rounding(self):
        files = {"devices.csv": "Voc_V,Jsc_mA_cm2,FF,Pin_mW_cm2,PCE_pct\n0.80,20.0,0.75,100.0,18.0\n",
                 "sensors.csv": "combined_standard_uncertainty,coverage_factor,expanded_uncertainty\n0.10,2,0.50\n",
                 "models.csv": "estimate,std_error,t_stat\n-0.300,0.100,3.0\n"}
        expected = {"pce", "uncertainty", "regression_t"}
        f = self.scan(files, "--only", "stats")
        self.assertTrue(expected <= set(f))
        self.assertIn("12", str(f["pce"]["observed"]))
        fixed = {k: v.replace(",18.0", ",12.1").replace(",0.50", ",0.20").replace(",3.0", ",-3.0") for k,v in files.items()}
        self.assertFalse(expected & set(self.scan(fixed, "--only", "stats")))
        self.assertNotIn("pce", self.scan({"devices.csv": files["devices.csv"].replace("Voc_V", "Voc_mV")}, "--only", "stats"))
        pct_ff = "Voc_V,Jsc_mA_cm2,FF_pct,Pin_mW_cm2,PCE_pct\n0.80,20.0,75.0,100.0,18.0\n"
        self.assertIn("pce", self.scan({"devices.csv": pct_ff}, "--only", "stats"))
        self.assertNotIn("pce", self.scan({"devices.csv": pct_ff.replace("18.0", "12.0")}, "--only", "stats"))
        no_pin = "Voc_V,Jsc_mA_cm2,FF_pct,PCE_pct\n0.80,20.0,75.0,18.0\n"
        self.assertNotIn("pce", self.scan({"devices.csv": no_pin}, "--only", "stats"))
        self.assertIn("Pin_mW_cm2", self.gaps)

    def test_independent_units(self):
        csv = "condition,biological_id,technical_id,reported_n\nA,m1,w1,4\nA,m1,w2,4\nA,m2,w3,4\nA,m2,w4,4\n"
        f = self.scan({"assay.csv": csv}, "--only", "data")
        self.assertIn("replicate_unit", f)
        self.assertNotIn("m1", str(f))
        self.assertNotIn("replicate_unit", self.scan({"assay.csv": csv.replace(",4", ",2")}, "--only", "data"))

    def test_incomplete_manifest_does_not_claim_coverage(self):
        f = self.scan({"manifest.csv": "patient_id,split\na,train\nb,train\n"}, "--only", "data")
        self.assertNotIn("split_overlap", f)
        self.assertIn("无法比较", self.gaps)

    def test_integer_percentages_have_provenance(self):
        self.scan({"paper.md": "Test accuracy was 90%.", "scores.json": '{"test_accuracy": 0.8}'}, "--only", "trace")
        self.assertEqual(self.prov[0]["status"], "conflict")
        self.assertIn("80", str(self.prov[0]["source"]))

    def test_missing_test_ids_do_not_leak_identity(self):
        f = self.scan({"paper.md": "Test accuracy was 100%.", "split.csv": "sample_id,split\nsecret-a,train\nsecret-b,test\nsecret-c,test\n",
                       "predictions.csv": "sample_id,split,y_true,y_pred\nsecret-b,test,1,1\n"}, "--only", "data,trace")
        self.assertNotEqual(self.prov[0]["status"], "traced")
        self.assertIn("预测与测试清单不一致", self.gaps)
        self.assertIn("prediction_coverage", f)
        self.assertNotIn("secret-", str(f))
        self.assertNotIn("prediction_coverage", self.scan({"predictions.csv": "sample_id,split,y_true,y_pred\nsecret-b,test,1,1\nsecret-c,test,0,1\n"}, "--only", "data"))

    def test_target_column_and_resampling(self):
        src = ("X = df[['age', 'outcome']]\ny = df['outcome']\n"
               "Xr, yr = SMOTE().fit_resample(X, y)\ntrain_test_split(Xr, yr)")
        f = self.scan({"train.py": src}, "--only", "code")
        self.assertTrue({"target_feature", "leak_fit"} <= set(f))
        self.assertFalse(self.scan({"train.py": "X = df[['age']]\ny = df['outcome']\ntrain_test_split(X, y)"}, "--only", "code"))

    def test_external_validation_is_not_a_validation_split(self):
        self.scan({"paper.md": "External validation yielded 90.0% test accuracy.",
                   "scores.json": '{"test_accuracy":0.8}'}, "--only", "trace")
        self.assertEqual(self.prov[0]["status"], "conflict")

    def test_field_questions_are_not_findings(self):
        for path in (ROOT / "references/fields").glob("*.md"):
            if path.name == "README.md":
                continue
            f = self.scan({"paper.md": "A study."}, "--field", path.stem, "--only", "stats")
            self.assertFalse(f)
            self.assertIn(path.stem, self.notes)
            self.assertIn("人工复核", self.notes)
        self.scan({}, "--field", "clinical,cs-ai", "--only", "stats")
        self.assertIn("clinical", self.notes)
        self.assertIn("cs-ai", self.notes)


class LongColumns(unittest.TestCase):
    """Generated relations in long columns, with ordinary columns as controls."""
    def checks(self, *cols):
        rows = [["m%d" % i for i in range(len(cols))]] + [["%.3f" % v for v in row] for row in zip(*cols)]
        return {f["check"] for f in data.check([tables.Sheet("long.csv", "", rows)])[0]}

    def setUp(self):
        r = random.Random(987654321)
        self.walk = [50.0]
        for _ in range(599):
            self.walk.append(round(self.walk[-1] + r.gauss(0, .3), 3))
        self.other = [round(30 + r.gauss(0, 2), 3) for _ in range(600)]

    def test_controls_stay_quiet(self):
        self.assertFalse(self.checks(self.walk, self.other))

    def test_interpolation_by_three(self):
        k = self.walk
        self.assertIn("interpolated", self.checks([k[i // 3] + (k[i // 3 + 1] - k[i // 3]) * (i % 3) / 3 for i in range(600)]))

    def test_linear_relation(self):
        self.assertIn("affine", self.checks(self.walk, [.83 * v + 4.1 for v in self.walk]))

    def test_shifted_block_with_edits(self):
        v = list(self.walk)
        v[350:500] = [x + 1.7 for x in v[100:250]]
        for i in range(355, 500, 20):
            v[i] += .004
        self.assertIn("reuse", self.checks(v))

    def test_long_coarse_capped_noise_replays(self):
        y = [round(min(20 + .08 * z, 20.15), 2) for z in rng.numpy_normal(7, 4000)]
        m = rng.index().best(y, 2)
        self.assertEqual((m["seed"], m["a"], m["b"]), (7, 0, 4000))
        r = random.Random(987654321)
        self.assertIsNone(rng.index().best([round(min(20 + .08 * r.gauss(0, 1), 20.15), 2) for _ in range(4000)], 2))
        fine_cap = [round(min(20 + .08 * z, 20.06), 4) for z in rng.numpy_normal(7, 4000)]
        mf = rng.index().best(fine_cap, 4)
        self.assertEqual((mf["seed"], mf["a"], mf["b"]), (7, 0, 4000))

    def test_decimal_tails(self):
        self.assertTrue(data.decimal_tails(["A 2.417305582913 B 5.417305582913"], "si.pdf"))
        self.assertFalse(data.decimal_tails(["A 2.417305582913 B 5.900000000001 C 6.100000000001"], "si.pdf"))


class Claims(unittest.TestCase):
    def test_direction_and_equivalence(self):
        for text, check in (("Since the comparison was not significant, the models are clinically equivalent.", "equivalence"),
                            ("The comparison was not statistically significant, hence the models are clinically equivalent.", "equivalence"),
                            ("Accuracy increased from 88.6% to 86.8%.", "direction"),
                            ("均值从 12.5 上升至 9.5。", "direction"),
                            ("No significant difference was found, therefore the treatments are equivalent.", "equivalence")):
            self.assertIn(check, {f["check"] for f in stats.check_text(text, "paper")})
        for text in ("差异不显著不能证明等效。", "Loss decreased from 0.8 to 0.3.", "No significant difference does not prove equivalence.",
                     "风险从 0.15 上升到 0.24。", "The estimated increase ranged from 5.0 to 2.0 across sites."):
            self.assertFalse(stats.check_text(text, "paper"))

    def test_revisions_without_changed_numbers(self):
        for old, new in (("X was associated with lower mortality.", "X caused lower mortality."),
                         ("本研究提示相关。", "本研究证明因果关系。"),
                         ("The bound holds for some inputs.", "The bound holds for all inputs.")):
            self.assertTrue(revise.compare(old, new))
        self.assertFalse(revise.compare("A study of samples.", "A study of these samples."))


class AssistantShortcuts(unittest.TestCase):
    """Common ways an assistant hides a failure, next to ordinary code that looks similar."""

    def scan(self, src):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "a.py").write_text(src, encoding="utf-8")
            return {f["check"] for f in code.check([Path(d)], Path(d))[0]}

    def test_shortcuts_and_lookalikes(self):
        for want, src in (
                ("fallback", "def evaluate(m):\n    try:\n        return m.score(X, y)\n    except Exception:\n        return 0.85\n"),
                ("fallback", "if os.path.exists('d.csv'):\n    df = pd.read_csv('d.csv')\nelse:\n    df = pd.DataFrame(np.random.randn(9, 5))\n"),
                ("fallback", "acc = results.get('accuracy', 0.873)\n"),
                ("leak_fit", "X = (X - X.mean(0)) / X.std(0)\nA, B = train_test_split(X)\n"),
                ("test_select", "best = max(ev(m, test_loader) for m in models)\n"),
                ("cache", "if os.path.exists('c.pkl'):\n    results = pickle.load(open('c.pkl', 'rb'))\nelse:\n    results = run()\n"),
                ("swallow", "for s in S:\n    try:\n        p.append(m(s))\n    except Exception as e:\n        print(e)\n"),
                ("typed_results", "ours = [0.881, 0.892, 0.874, 0.903]\nplt.plot(ours)\n"),
                (None, "w = cfg.get('score_weight', 0.5)\n"),
                (None, "def score(a, b):\n    try:\n        return a / b\n    except ZeroDivisionError:\n        return 0.0\n"),
                (None, "if noise is None:\n    noise = torch.randn(4)\n"),
                (None, "X = (X - X.mean(axis=1)) / X.std(axis=1)\nA, B = train_test_split(X)\n"),
                (None, "best = max(ev(m, val_loader) for m in models)\n")):
            with self.subTest(src=src):
                self.assertEqual(self.scan(src), {want} if want else set())
