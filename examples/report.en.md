# Paper Tiger Report · Run 2

**🔍 Main claim unverified** — Key comparisons lack sufficient evidence. Verify sources and scope before submission.

ai_paper | Field: cs-ai | L3 Data + code/logs | 2026-12-30

## Top 3 priority items

### 1. [Insufficient evidence | Potential: Core claim affected] Epoch selection uses X_test; verify which split it actually receives

- Location: src/train.py
- Observed: L21: if test_acc > best_acc:
- Assessment: fit() evaluates X_test every epoch to pick the best checkpoint. Without the caller script, we cannot tell which split was actually passed in.
- Refutation checked: The function accepts X_val as a parameter but ignores it. Variable names alone do not rule out passing a validation split; check the split IDs.
- Evidence: 
  - src/train.py:20 (sha256 b274ca259d05…)
  - src/train.py:21 (sha256 b274ca259d05…)
- Suggested fix: Select epochs on a held-out validation set and evaluate the test set once.
- ID: `T-541ca1c3`

### 2. [Insufficient evidence | Potential: Core claim affected] Abstract and Results report 88.6%, while the five-run mean is 86.8%

- Location: 
  - T-4e3f94d3 · paper.tex · line 2, col 373: 88.6% (Our model reaches 88.6% accuracy) · Potential: Core claim affected
  - T-e269b314 · paper.tex · line 4, col 37: 88.6% (\section{Results} Our model obtains 88.6% accuracy) · Potential: Supporting result affected
- Observed: Manuscript 88.6%, candidate 86.7994 ← results/runs.csv: mean(accuracy) where model=ours
- Assessment: The five-run mean is 86.7994% vs. 83.1472% for the baseline (still +3.6522 pp ahead). No official run ID is recorded, so it is unclear which batch produced the manuscript figure.
- Refutation checked: Not the best seed (max 87.2%) and not rounding; no single run reaches 88.6%.
- Evidence: 
  - T-4e3f94d3 · paper.tex:2 (sha256 9bfd1838b48e…)
  - T-4e3f94d3 · results/runs.csv (sha256 03c70abd2229…)
  - T-4e3f94d3 · recompute:mean 86.602 87.227 86.853 86.285 87.030 = 86.7994

<details><summary>Show 2 more (Evidence)</summary>

- T-e269b314 · paper.tex:4 (sha256 9bfd1838b48e…)
- T-e269b314 · results/runs.csv (sha256 03c70abd2229…)

</details>

- Suggested fix: Verify the final run ID, test split, and aggregation rule. If these five runs are final, update both places to 86.8%.

### 3. [Confirmed error | Supporting result affected] prepare() fits the scaler before splitting the data

- Location: src/train.py
- Observed: L11: X = scaler.fit_transform(X)  ← split at L12
- Assessment: prepare() fits the scaler on all of X before train_test_split(), leaking test-set statistics if used during training. Actual call logs are missing, so final metric impact cannot be quantified.
- Refutation checked: Lines 11-13 do not refit on the training split; this verifies the function definition itself.
- Evidence: 
  - src/train.py:11 (sha256 b274ca259d05…)
  - src/train.py:12 (sha256 b274ca259d05…)
- Suggested fix: Split first, fit the scaler on the training split only, and rerun all metrics.
- ID: `T-903b250c`

## Summary

| Confirmed error | Needs disclosure | Insufficient evidence | Cleared | Pending review |
|:-:|:-:|:-:|:-:|:-:|
| 3 | 0 | 8 | 1 | 0 |

See [full details](report_full.md) for the remaining 8 items.

## Changes since previous run

By raw finding ID: 0 no longer detected (not proof of fix) | 3 persisting | 10 new

## Audit scope

- Stage: Internal verification (author report retains history)
- Public review run 1 · Internal scan run 2 · Recheck not run
- Manual review: follow the cs-ai field guide
- Public file list reused from run 1; 4 internal files added
- Data: 1 numeric sheets
- RNG fingerprints: 1 columns × 1653520 seed positions (8 generators)
- Statistics: 1 manuscripts, 1 tables
- Tracing: 0/6 numbers matched in context, 2 evidence files; nothing was rerun, see provenance.json
- Code: 2 files checked statically, 0 empty or test files skipped
- References: 2 cited keys, 1 can be looked up; uncited, unpublished or unmapped entries are never sent
- References: existence and retraction status not checked online
- ⬜ Not checked: Images (no readable images or vector curves)

---
Anomalous leads do not establish misconduct. For author self-audit only; not for accusations or proof of integrity.
