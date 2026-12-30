#!/usr/bin/env python3
"""Build synthetic projects with planted errors, innocent look-alikes and a clean twin.

    python tests/make_cases.py OUT_DIR

All numbers are invented. PLANTED maps case -> finding kinds that must be reported; TRAPS lists look-alikes
that must not come back as strong leads.
"""
import csv
import json
import math
import random
import sys
from pathlib import Path

PLANTED = {
    "ai_paper": {"trace/near_miss", "code/leak_fit", "code/test_select", "code/fallback", "code/random_result", "stats/f1", "refs/ai_trace", "refs/undefined"},
    "biomed_paper": {"data/reuse", "data/rng_fingerprint", "stats/p_recompute"},
    "clinical_paper": {"stats/table_percent", "stats/ci_p", "stats/n_sum", "stats/p_recompute", "data/row_copy"},
}
NOISE = 918273                                              # not a seed the fingerprint index knows


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def table(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)


def mean(v):
    return sum(v) / len(v)


def sd(v):
    m = mean(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


FILL = "We describe the method, the data and the evaluation protocol in enough detail for others to repeat the study. " * 16


def ai_paper(root, clean):
    r = random.Random(NOISE)
    rows, acc = [["model", "seed", "accuracy", "latency_ms"]], {}
    for model, base in (("baseline", 0.8312), ("ours", 0.8671)):
        for s in range(5):
            v = round(base + r.gauss(0, 0.004), 5)
            acc.setdefault(model, []).append(v)
            rows.append([model, s, v, round(12 + r.random() * 3, 3)])
    table(root / "results/runs.csv", rows)
    ours, base = (100 * mean(acc[k]) for k in ("ours", "baseline"))
    shown = "%.1f" % ours
    if not clean:                                            # transpose two digits, as in 86.8 -> 88.6
        shown = shown[0] + shown[3] + "." + shown[1]
    p, q = 0.8812, 0.8420
    write(root / "results/detect.json", json.dumps({"precision": p, "recall": q, "f1": 2 * p * q / (p + q)}))
    f1 = "%.2f" % (200 * p * q / (p + q) + (0 if clean else 2.4))
    write(root / "paper.tex", r"""\documentclass{article}\begin{document}
\begin{abstract}We propose a transformer for tabular benchmark tasks. """ + "It outperforms the baseline across the dataset split and the ablation. " * 4 + r"""Our model reaches """ + shown + r"""\% accuracy.\end{abstract}
\section{Introduction} """ + FILL + r""" Prior deep learning work \cite{known""" + ("" if clean else ",ghost2024") + r"""} studied attention.
\section{Results} Our model obtains """ + shown + r"""\% accuracy against """ + "%.1f" % base + r"""\% for the baseline on the test set.
\begin{tabular}{lccc} \toprule Model & Precision & Recall & F1 \\ \midrule Ours & """ + "%.2f & %.2f & %s" % (100 * p, 100 * q, f1) + r""" \\ \bottomrule \end{tabular}
""" + ("" if clean else r"See \url{https://example.org/survey?utm_source=chatgpt.com} for details.") + r"""
\section{Conclusion} """ + FILL + r"""\end{document}""")
    write(root / "refs.bib", "@article{known, title={A study of attention in tabular learning}, author={Doe, Jane}, year={2021}, journal={Journal of Examples}}\n")
    write(root / "src/train.py", '''import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

rng = np.random.default_rng(7)
weights_init = rng.normal(size=16)            # trap: random initialisation is fine


def prepare(X, y):
''' + ('''    X_train, X_test, y_train, y_test = train_test_split(X, y, random_state=7)
    scaler = StandardScaler()
    X_train = scaler.fit_transform(X_train)
    X_test = scaler.transform(X_test)
''' if clean else '''    scaler = StandardScaler()
    X = scaler.fit_transform(X)
    X_train, X_test, y_train, y_test = train_test_split(X, y, random_state=7)
''') + '''    return X_train, X_test, y_train, y_test


def fit(model, loader, X_val, X_test, epochs=10):
    best_acc = 0
    for _ in range(epochs):
        model.step(loader)
''' + ('''        val_acc = model.score(X_val)
        if val_acc > best_acc:
            best_acc = val_acc
''' if clean else '''        test_acc = model.score(X_test)
        if test_acc > best_acc:
            best_acc = test_acc
''') + '''            model.save("best.pt")
    return best_acc


def evaluate(model, X):
''' + ('''    return model.score(X)
''' if clean else '''    try:
        accuracy = model.score(X)
    except Exception:
        accuracy = 0.85 + np.random.rand() * 0.05
    return accuracy


def ablation():
    ablation_scores = np.random.normal(0.84, 0.01, 5)
    np.savetxt("ablation.csv", ablation_scores)
'''))
    write(root / "src/plot.py", '''import numpy as np
import matplotlib.pyplot as plt

np.random.seed(0)
x_jitter = np.random.normal(0, 0.05, 10)      # trap: jitter for a strip plot
plt.savefig("fig.png")
''')


def biomed_paper(root, clean):
    r = random.Random(NOISE + 1)
    g = lambda m, s, n=24: [round(r.gauss(m, s), 3) for _ in range(n)]
    shnc, sh1, sh2, wt = g(1.02, 0.11), g(0.48, 0.09), g(0.55, 0.08), g(1.00, 0.10)
    rescue, dose = g(0.93, 0.12), [round(0.05 * 2 ** (i / 3), 3) for i in range(24)]
    if not clean:
        sh2 = [round(v + 0.12, 3) for v in sh1]
        sh2[7] = round(sh2[7] + 0.05, 3)
        n = random.Random(42)
        rescue = [round(n.gauss(0.93, 0.12), 3) for _ in range(24)]
    rows = [["Fig. 2b", "", "", "", "", "", "", ""],
            ["Dose (μM)", "shNC", "shGENE1 #1", "shGENE1 #2", "Rescue", "WT", "WT (% of mean)", "Fig. 3a shNC"]]
    m = mean(wt)
    for i in range(24):                                     # traps: a derived percentage column, and a disclosed shared control
        rows.append([dose[i], shnc[i], sh1[i], sh2[i], rescue[i], wt[i], round(100 * wt[i] / m, 6), shnc[i]])
    table(root / "source_data/fig2.csv", rows)
    t = 3.41 if clean else 1.41
    write(root / "manuscript.md", """# GENE1 controls repair in cell lines

## Abstract
Knockdown of GENE1 by shRNA reduced signal on western blot and immunofluorescence in transfected cell lines.

## Introduction
%s

## Methods
Cells were transfected with plasmid and stained with antibody. qPCR used three technical replicates. The shNC control in Fig. 3a is the same dataset as in Fig. 2b.

## Results
shGENE1 #1 lowered expression to %.2f ± %.2f of control (n = 24). The rescue reached %.2f ± %.2f. The migration assay changed as well (t(46) = %.2f, p = 0.001).

## Discussion
%s
""" % (FILL, mean(sh1), sd(sh1), mean(rescue), sd(rescue), t, FILL))


def clinical_paper(root, clean):
    r = random.Random(NOISE + 2)
    rows = [["patient_id", "arm", "age", "bmi", "sbp", "ldl", "hba1c"]]
    for i in range(120):
        rows.append(["P%03d" % (i + 1), "drug" if i % 2 else "placebo", round(r.gauss(61.3, 9.1), 1), round(r.gauss(26.2, 3.3), 2), round(r.gauss(138.2, 14.3), 1), round(r.gauss(3.21, 0.71), 2), round(r.gauss(7.12, 0.83), 2)])
    if not clean:
        for a, b in ((14, 77), (15, 78), (16, 79)):
            rows[b] = rows[b][:2] + rows[a][2:]
    table(root / "data/patients.csv", rows)
    pct = "46.7" if clean else "49.7"
    write(root / "manuscript.md", """# A randomized placebo-controlled trial

## Abstract
In this randomized clinical trial, patients gave informed consent and the ethics committee approved the protocol.

## Introduction
%s

## Methods
Analyses followed the intention-to-treat principle. In total 120 patients entered from four sites: north (n = 34), south (n = 29), east (n = 31) and west (n = %d).

## Results
The primary endpoint favoured the drug (hazard ratio 0.71, 95%% CI 0.52–0.97, p = %s). Blood pressure fell (t(118) = 2.31, p = %s).

Table 1. Baseline characteristics, n (%%)

| Characteristic | Placebo (n = 60) | Drug (n = 60) |
|---|---|---|
| Male | 31 (51.7) | 28 (%s) |
| Smoker | 14 (23.3) | 17 (28.3) |
| Diabetes | 22 (36.7) | 20 (33.3) |

## Conclusion
%s
""" % (FILL, 26 if clean else 31, "0.03" if clean else "0.21", "0.023" if clean else "0.23", pct, FILL))


BUILD = {"ai_paper": ai_paper, "biomed_paper": biomed_paper, "clinical_paper": clinical_paper}


def main(out):
    for name, fn in BUILD.items():
        for clean in (False, True):
            root = Path(out) / (name + ("_clean" if clean else ""))
            (root / "results").mkdir(parents=True, exist_ok=True) if name == "ai_paper" else root.mkdir(parents=True, exist_ok=True)
            fn(root, clean)
    return Path(out)


if __name__ == "__main__":
    print(main(sys.argv[1]))
