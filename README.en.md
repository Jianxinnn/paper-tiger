<p align="center"><img src="assets/banner.en.svg" alt="Paper Tiger: everyone is after your paper, including your AI" width="100%"></p>

<p align="center">
<img alt="Agent Skill" src="https://img.shields.io/badge/Agent_Skill-Claude_Code_·_Codex_·_Cursor-c8421a">
<img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9+-2a1b10">
<img alt="Scripts offline by default" src="https://img.shields.io/badge/scripts-offline_by_default-2f7d4f">
<img alt="MIT" src="https://img.shields.io/badge/license-MIT-7b6b5b">
</p>

<p align="center"><a href="README.md">中文</a> · English</p>

*Five minutes after you post your preprint, the lab next door has cloned your repo, Reddit is taking apart Figure 2, and your former coauthor has replied with a single 🍿.*

**You** — You wrote the code. Please tell me we didn’t get 100% accuracy by training on the test set.

**AI** — Of course not.

**You** — I knew I could count on you.

**AI** — I tested on the training set.

**The lab next door (on GitHub)** — Any plans to use the test set?

## 🐯 Before you post that preprint

First you worry the lab next door will scoop you. Then you publish first and they start digging through your repo. Worst of all? You had no idea your AI introduced a bug, and they’ve already sent you the line number.

**Paper Tiger** is an AI skill that helps you check your paper before you submit. It starts with the questions a reviewer might ask, then digs through your code, raw data, and experiment logs for answers. Did the model ace the test because it had already seen the questions? Do the numbers in your figures and tables match the raw data?

The report shows you what to check first and where to find the evidence in your files.

<p align="center"><img src="assets/report.en.png" alt="Sample report: progress, counts for five verdicts, and the top issues" width="760"></p>

<p align="center">Output from a synthetic paper: 3 confirmed errors, 8 with insufficient evidence, 1 false alarm cleared. · <a href="examples/report.en.md">Full sample</a></p>

<p align="center"><b>Case reports in Chinese</b> · <a href="https://github.com/Jianxinnn/paper-tiger/raw/refs/heads/main/cases/gender-shades.html?download=1">Gender Shades (PMLR 2018)</a> · <a href="https://github.com/Jianxinnn/paper-tiger/raw/refs/heads/main/cases/idm-neurips2021.html?download=1">IDM (NeurIPS 2021)</a><br><sub>Right-click either link, save it as an .html file, and open it in your browser to read offline.</sub></p>

It can misjudge things and miss things, so check the originals before you change anything.

## How to use it

**1. Install.** Put this folder at `~/.claude/skills/paper-tiger` (Codex: `~/.codex/skills/paper-tiger`).

**2. Start a new chat in your paper's folder.** Keep it separate from the chat where you wrote the code.

**3. Tell it where the paper, code and data are:**

```text
I'm submitting next week. Check my paper for problems a reviewer might catch.
Paper: paper/main.tex
Code: src/
Data: data/raw/, results/
```

Use your own paths, and write "none" for anything you don't have. Add supplements, original images and logs if you have them.

Did an AI just hand you results that look too good? You can check the experiments alone:

```text
An AI ran these experiments and the results look too good. Check everything from code to data.
Code: src/, configs/
Data: data/raw/
Results: results/, logs/
```

To check images and PDF curves, install three packages inside the skill folder:

```bash
python3 -m venv .venv && .venv/bin/pip install numpy pillow pymupdf
```

> [!WARNING]
> The scripts run locally and never change your files. Your AI assistant still sends what it reads to its provider, so check first whether you may share patient or confidential data. Leave `.paper-tiger/` out of your submission package.

<details><summary><b>By field: what it checks and what to prepare</b></summary>

| Field | Script checks | Review against originals | Useful records |
|---|---|---|---|
| [AI / computer science](references/fields/cs-ai.md) | Split overlap, leakage, test-set selection, single/multi-fold accuracy & F1, PDF vector-curve shifts | Code vs. method, working ablations, fair baselines | Splits, code, configs, predictions, logs |
| [Biomedical experiments](references/fields/biomed-wetlab.md) | Bitmap reuse (rotations/flips/splices), repeated data, replicate counts | Lanes & loading controls, shared-control disclosure, independent units | Uncropped images, sample IDs, raw tables |
| [Clinical / epidemiology](references/fields/clinical.md) | Group counts, rates, missingness bounds, intervals, p-values, dynamic metric provenance | Registered endpoints, full cohort vs. subgroups | Protocol, de-identified follow-up, exclusions |
| [Omics / bioinformatics](references/fields/omics-bioinfo.md) | Batch confounding, donor overlap, label conflicts | Pre-split normalization, pseudoreplication, multiple testing | Count matrix, metadata, QC & scripts |
| [Chemistry / materials](references/fields/chem-materials.md) | Repeated spectra, constant offsets, PV efficiency (fraction & % FF), metric provenance | Same device & conditions, baseline subtraction, normalization | Instrument exports, batch IDs, lab notes |
| [Social sciences / economics](references/fields/social-econ.md) | Scale means & SDs, sample size changes, regression t-stats & significance | Coding, exclusions, causal identification & external validity | Survey, codebook, cleaning & regression logs |
| [Physics / engineering](references/fields/physics-eng.md) | Expanded uncertainty, repeated series, ratios & thresholds | Dimensions, boundary conditions, simulation vs. measurement | Calibration logs, raw signals, sim inputs |
| [Mathematics / theory](references/fields/math-theory.md) | Text, references & revision diffs | Missing hypotheses, quantifier order, boundary cases & counterexamples | Theorems, derivations, cited lemmas |

</details>

<details><summary><b>Benchmarks and limitations</b></summary>

| Target | What it found |
|---|---|
| A battery paper Nature has flagged for data reliability | One random seed replays all 12,005 efficiency values; about 8,000 capacity rows look filled in between neighbours |
| A retracted Nature paper | 9 of the 11 numeric panels named in the retraction notice |
| 297 public datasets | 5 with a strong lead, each still needing human review |
| 3 synthetic papers with planted errors | All expected problems flagged; 0 strong leads in the clean versions |

<sub>We checked the battery paper after Nature's note and changed the detection rules because of it, so it is not a blind test. The investigation is still open; these are numerical patterns, not a finding of misconduct. Rows two and three were measured before the rule change. See [cases and benchmarks](cases/README.md) (in Chinese).</sub>

</details>

---

[Workflow](references/workflow.md) · [Command line](references/cli.md) · [Verdicts](references/verdicts.md) *(docs in Chinese)* · [MIT License](LICENSE)
