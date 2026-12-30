"""Number provenance: where does each figure printed in the paper come from? Only the author can run this one."""
import json
import math
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from . import design, mathx as mx, tables
from .core import finding, rel, walk

EXT = {".csv", ".tsv", ".xlsx", ".xlsm", ".json", ".jsonl", ".log", ".txt", ".out", ".ipynb"}
STAT = re.compile(r"(?:\b[tFrzpP]|χ2|χ²|CI|df)\s*(?:\([^)]*\))?\s*[=<>≤≥:]?\s*\[?$|[–,-]\s*$|\d\s*\(\s*$")
PAPER_NUM = re.compile(r"(?<![a-zA-Z0-9.\-/])[-−]?(?:\d+\.\d+(?:\s*\\?%)?|\d+\s*\\?%)(?![\d.]*\d)")
SKIP_CTX = re.compile(r"(fig(ure|\.)?|table|section|sec\.|eq\.?|version|v|python|cuda|pytorch|numpy|图|表|节|第)\s*$|https?://\S*$|doi\S*$|arxiv\S*$", re.I)
MAX_FILE = 40 << 20


METRICS = {
    "accuracy": r"\b(?:acc|accuracy)\b|准确率|正确率",
    "latency": r"\b(?:latency|runtime|inference time)\b|延迟|耗时",
    "precision": r"\bprecision\b|精确率|查准率",
    "recall": r"\brecall\b|召回率|查全率",
    "f1": r"\bf[- ]?1\b",
    "auc": r"\b(?:roc[- ]?)?auc\b|\bauroc\b|\bauprc\b",
    "loss": r"\bloss\b|损失",
    "rmse": r"\brmse\b",
    "mae": r"\bmae\b",
    "sensitivity": r"\bsensitivity\b|灵敏度|敏感度",
    "specificity": r"\bspecificity\b|特异度|特异性",
    "viability": r"\bviability\b|存活率|细胞活力",
    "yield": r"\byield\b|产率|收率",
    "pce": r"\bpce\b|光电转换效率",
    "mortality": r"\bmortality\b|死亡率|病死率",
    "survival": r"\bsurvival\b|生存率",
    "bleu": r"\bbleu\b",
    "rouge": r"\brouge(?:-[12l])?\b",
    "psnr": r"\bpsnr\b",
    "ssim": r"\bssim\b",
    "iou": r"\bm?iou\b",
}
RATIOS = {"accuracy", "precision", "recall", "f1", "auc", "sensitivity", "specificity", "viability", "yield", "pce", "mortality", "survival", "iou"}
DIM = re.compile(r"^(model|method|dataset|split|version|run|aggregation|unit|metric|arm|group|condition|treatment|cohort|device)$", re.I)
GROUP_DIMS = {"arm", "group", "condition", "treatment", "cohort", "device"}
GENERIC_KEYS = {
    "value", "val", "values", "data", "item", "items", "num", "number", "count", "total", "sum",
    "mean", "avg", "average", "median", "min", "max", "sd", "std", "sem", "se", "ci", "n",
    "id", "index", "idx", "row", "col", "column", "key", "name", "label", "target", "type", "status",
    "note", "notes", "seed", "fold", "run", "split", "subset", "partition", "model", "method",
    "dataset", "version", "unit", "metric", "group", "arm", "condition", "treatment", "cohort",
    "device", "batch", "replicate", "sample", "subject", "patient", "time", "date", "year", "month",
    "day", "hour", "step", "epoch", "iter", "other", "all", "none", "true", "false", "train", "test", "dev",
    "score", "scores", "result", "results", "output", "input", "weight", "weights", "error", "errors",
}
UNIT_TAIL = re.compile(r"\s*(?:\([^)]*\)|\[[^\]]*\]|（[^）]*）|\b(?:pct|percent|ms|sec|seconds?|mg|ug|ng|nm|um|mm|cm|mv|mv|kv|hz|khz|mhz|mmhg)\b)\s*$", re.I)


def _dynamic_stem(name):
    """Turn a domain-specific column or JSON key (e.g. HbA1c (%), overpotential_mV) into a normalized metric key."""
    if not name:
        return None
    s = re.sub(r"[_\-]+", " ", str(name)).strip().lower()
    s = UNIT_TAIL.sub("", s).strip()
    s = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", " ", s)).strip()
    if not s or s in GENERIC_KEYS or s.isdigit():
        return None
    words = s.split()
    if len(words) > 3 or all(w in GENERIC_KEYS or w.isdigit() for w in words):
        return None
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]{2,}", s))
    has_alpha = len(re.sub(r"[^a-z]", "", s)) >= 3
    if not (has_cjk or has_alpha):
        return None
    return s


def _compile_term(term):
    parts = [re.escape(p) for p in term.split()]
    body = r"[\s_\-]+".join(parts)
    if re.search(r"[\u4e00-\u9fff]", term):
        return re.compile(body, re.I)
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])", re.I)


@lru_cache(maxsize=4096)
def context(label):
    """Record explicit descriptors only. Missing or competing labels are not a match."""
    t = label.lower().replace("_", " ")
    t = re.sub(r"\b(?:external|internal) validation\b(?! (?:set|cohort|split))", "", t)
    result = {}
    metrics = [k for k, pattern in METRICS.items() if re.search(pattern, t)]
    if metrics:
        result["metric"] = metrics[0] if len(metrics) == 1 else "?"
    for key, pat in (
        ("model", r"\b(?:model|method)\s*[=: ]\s*([a-z0-9-]+)|\b(model[a-z0-9])\b|\b(ours?|baseline|proposed|other|resnet-?\d+|bert)\b|(本方法|我们|基线)"),
        ("group", r"\b(?:arm|group|condition|treatment|cohort|device)\s*[=:]\s*([a-z0-9\u4e00-\u9fff-]+)"),
        ("dataset", r"\bdataset[ =:]+([a-z0-9-]+)|\b(cifar-?\d+|imagenet\w*|mnist|coco|sst-?2)\b"),
        ("version", r"\b(?:version|run|v)\s*[=:]?\s*v?(\d+(?:\.\d+)*)\b"),
        ("split", r"\b(train|test|val|validation|dev)\b|(测试集|验证集|训练集)"),
        ("aggregation", r"\b(mean|average|avg|median|best|max|min|sd|std|sem|sd pop|single)\b|(均值|平均|最佳|最优|中位数|标准差)"),
        ("unit", r"(%|百分比|毫秒)|\b(ms|seconds?|s|pct|percent|fraction|ratio)\b"),
    ):
        matches = {next(x for x in m.groups() if x) for m in re.finditer(pat, t)}
        aliases = {"our": "ours", "我们": "ours", "本方法": "ours", "基线": "baseline", "proposed": "ours",
                   "val": "validation", "验证集": "validation", "训练集": "train", "测试集": "test",
                   "avg": "mean", "average": "mean", "均值": "mean", "平均": "mean", "best": "max", "最优": "max",
                   "最佳": "max", "中位数": "median", "标准差": "sd", "std": "sd", "毫秒": "ms", "seconds": "s",
                   "second": "s", "pct": "%", "percent": "%", "百分比": "%", "ratio": "fraction"}
        values = {aliases.get(x, x).replace("-", "") for x in matches if x not in {"achieves", "reaches", "obtains", "achieved", "reached", "also", "is", "on", "has", "was", "split"}}
        if values:
            result[key] = values.pop() if len(values) == 1 else "?"
    if result.get("model", "").startswith("model"):
        result["model"] = result["model"][5:]
    return result


class Pool:
    def __init__(self):
        self.items = []
        self.metrics = defaultdict(list)
        self.dynamic_metrics = {}
        self.dynamic_dims = {"group": {}, "model": {}, "dataset": {}}

    def register_metric(self, raw_name):
        stem = _dynamic_stem(raw_name)
        if stem and stem not in METRICS and stem not in self.dynamic_metrics:
            self.dynamic_metrics[stem] = _compile_term(stem)
        return stem

    def register_dim(self, kind, raw_val):
        stem = _dynamic_stem(raw_val)
        if stem and stem not in self.dynamic_dims[kind]:
            self.dynamic_dims[kind][stem] = _compile_term(stem)
        return stem

    def enrich(self, label, info):
        """Fill metric/group/model/dataset from project-local headers only when static rules left them unset."""
        out = dict(info)
        t = label.lower().replace("_", " ")
        if "metric" not in out and self.dynamic_metrics:
            hits = [k for k, pat in self.dynamic_metrics.items() if pat.search(t)]
            if hits:
                best = [h for h in hits if not any(h != o and h in o for o in hits)]
                out["metric"] = best[0] if len(best) == 1 else "?"
        for kind in ("model", "group", "dataset"):
            if kind in out or not self.dynamic_dims[kind]:
                continue
            if kind == "group" and "model" in out:
                continue
            hits = [k for k, pat in self.dynamic_dims[kind].items() if pat.search(t)]
            if hits:
                best = [h for h in hits if not any(h != o and h in o for o in hits)]
                out[kind] = best[0].replace(" ", "") if len(best) == 1 else "?"
        return out

    def add(self, v, src, label=None, metric_hint=None):
        if math.isfinite(v):
            self.items.append((v, src))
            if label:
                info = dict(context(label))
                if "metric" not in info and metric_hint:
                    stem = self.register_metric(metric_hint)
                    if stem:
                        info["metric"] = stem
                metric = info.get("metric")
                if metric and metric != "?":
                    self.metrics[metric].append((v, src, info))

    def freeze(self):
        self.items.sort(key=lambda x: x[0])
        self.keys = [x[0] for x in self.items]

    def near(self, lo, hi):
        return self.items[bisect_left(self.keys, lo):bisect_right(self.keys, hi)]


def _stats(vals):
    n = len(vals)
    m = math.fsum(vals) / n
    s = sorted(vals)
    out = {"mean": m, "median": (s[(n - 1) // 2] + s[n // 2]) / 2, "min": s[0], "max": s[-1], "n": n}
    if n > 1:
        v = math.fsum((x - m) ** 2 for x in vals)
        out.update(sd=math.sqrt(v / (n - 1)), sd_pop=math.sqrt(v / n), sem=math.sqrt(v / (n - 1) / n))
    return out


def _dim_token(key, val):
    return "%s=%s" % (key, re.sub(r"\s+", "-", str(val).strip()))


def _register_dim_value(pool, key, val):
    k = key.lower()
    if k in GROUP_DIMS:
        pool.register_dim("group", val)
    elif k in ("model", "method"):
        pool.register_dim("model", val)
    elif k == "dataset":
        pool.register_dim("dataset", val)


def _table(pool, rows, src):
    """Raw cells plus the summaries people usually report: overall and by one or two grouping columns."""
    head = next((i for i, r in enumerate(rows) if sum(bool(c) and not tables.is_num(c) for c in r) >= max(1, len([c for c in r if c]) * 0.6)), None)
    names = rows[head] if head is not None else []
    body = rows[(head + 1) if head is not None else 0:]
    width = max(map(len, rows), default=0)
    num, cat = {}, {}
    for c in range(width):
        col = [r[c] if c < len(r) else "" for r in body]
        filled = [x for x in col if x]
        title = names[c] if c < len(names) and names[c] else tables.col_name(c)
        if filled and sum(map(tables.is_num, filled)) >= 0.8 * len(filled):
            num[title] = col
            if len(set(filled)) <= 12 and all("." not in x for x in filled):
                cat[title] = col
        elif filled and len(set(filled)) <= 40:
            cat[title] = col
    cat = {k: v for k, v in cat.items() if k.lower() not in design.IDS}
    dims = [k for k in cat if DIM.match(k)]
    for k in dims:
        for val in set(cat[k]):
            if val:
                _register_dim_value(pool, k, val)
    individual = any(k.lower() in ("seed", "fold", "replicate") for k in names)
    for title, col in num.items():
        for i, x in enumerate(col):
            if tables.is_num(x) and i < 20000:
                tag = " ".join(_dim_token(k, cat[k][i]) for k in dims if cat[k][i])
                pool.add(float(x), "%s!%s 第%d行" % (src, title, (head + 1 if head is not None else 0) + i + 1),
                         label=title + " " + tag + (" single" if individual else ""), metric_hint=title)
    if not body:
        return
    keys = [()] + [(k,) for k in cat] + ([(a, b) for i, a in enumerate(cat) for b in list(cat)[i + 1:]] if len(cat) <= 5 else [])
    if dims and tuple(dims) not in keys:
        keys.append(tuple(dims))
    for ks in keys:
        groups = defaultdict(lambda: defaultdict(list))
        for i in range(len(body)):
            g = tuple(cat[k][i] for k in ks)
            for title, col in num.items():
                if title not in ks and tables.is_num(col[i]):
                    groups[g][title].append(float(col[i]))
        if len(groups) > 400:
            continue
        for g, cols in groups.items():
            tag = " 且 ".join(_dim_token(k, v) for k, v in zip(ks, g) if v)
            for title, vals in cols.items():
                if len(vals) > 1:
                    for st, v in _stats(vals).items():
                        label = st + " " + title + " " + tag if set(dims) == set(ks) and st != "n" else None
                        pool.add(v, "%s：%s(%s)%s" % (src, st, title, " 当 " + tag if tag else ""), label, metric_hint=title if label else None)


def _json_leaf(path):
    return path.split(".")[-1].split("[")[0] if path else ""


def _json(pool, obj, src, path="", tag=""):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        pool.add(float(obj), "%s:%s" % (src, path or "$"), path + tag, metric_hint=_json_leaf(path))
    elif isinstance(obj, str) and tables.is_num(obj.strip()):
        pool.add(float(obj), "%s:%s" % (src, path), label=path + tag, metric_hint=_json_leaf(path))
    elif isinstance(obj, dict):
        parts = []
        for k, v in obj.items():
            if DIM.match(k) and isinstance(v, (str, int)):
                _register_dim_value(pool, k, v)
                parts.append(" " + _dim_token(k, v))
        tag += "".join(parts)
        for k, v in obj.items():
            _json(pool, v, src, "%s.%s" % (path, k) if path else str(k), tag)
    elif isinstance(obj, list):
        nums = [x for x in obj if isinstance(x, (int, float)) and not isinstance(x, bool)]
        if len(nums) > 1 and len(nums) == len(obj):
            for st, v in _stats(nums).items():
                label = st + " " + path + tag if st != "n" else None
                pool.add(v, "%s:%s(%s)" % (src, st, path), label, metric_hint=_json_leaf(path) if label else None)
        for i, v in enumerate(obj[:20000]):
            _json(pool, v, src, "%s[%d]" % (path, i), tag + (" single" if nums else ""))


def build(paths, root, exclude=(), incomplete=()):
    pool, used, skipped = Pool(), [], []
    exclude = {Path(x).resolve() for x in exclude}
    for base in paths:
        for f in walk(base):
            ext = f.suffix.lower()
            if ext not in EXT or f.resolve() in exclude:
                continue
            name = rel(f, root)
            if f.stat().st_size > MAX_FILE:
                skipped.append(name + "（过大）")
                continue
            before = len(pool.items)
            counts = {key: len(rows) for key, rows in pool.metrics.items()}
            dyn_m = set(pool.dynamic_metrics)
            dyn_d = {k: set(v) for k, v in pool.dynamic_dims.items()}
            try:
                if ext in tables.SHEET_EXT:
                    for sh in tables.load_sheets(f, name):
                        if sh.label() in incomplete:
                            skipped.append(sh.label() + "（预测与测试清单不一致，未用表内准确率核实文稿）")
                        else:
                            design.predictions(sh, pool, skipped)
                        _table(pool, sh.rows, sh.label())
                elif ext == ".json":
                    _json(pool, json.loads(tables.read_text_file(f)), name)
                else:
                    text = tables.read_text_file(f)
                    if ext == ".ipynb":
                        text = "\n".join("".join(o.get("text", []) or o.get("data", {}).get("text/plain", [])) for c in tables.notebook_cells(f) for o in c.get("outputs", []))
                    lines = text.splitlines()
                    if len(lines) > 200000:
                        skipped.append(name + "（仅检查前 200000 行）")
                    for i, line in enumerate(lines[:200000], 1):
                        if ext == ".jsonl":
                            _json(pool, json.loads(line), "%s:%d" % (name, i))
                            continue
                        for x in re.findall(r"(?<![\w.])[-+]?\d+\.\d+(?:[eE][-+]?\d+)?", line):
                            pool.add(float(x), "%s:%d" % (name, i), label=line if line.count(".") == 1 else None)
            except Exception as e:                          # one broken file must not hide the rest
                del pool.items[before:]
                for k, rows in pool.metrics.items():
                    del rows[counts.get(k, 0):]
                for k in list(pool.dynamic_metrics):
                    if k not in dyn_m:
                        del pool.dynamic_metrics[k]
                for kind, seen in dyn_d.items():
                    for k in list(pool.dynamic_dims[kind]):
                        if k not in seen:
                            del pool.dynamic_dims[kind][k]
                skipped.append("%s（%s）" % (name, str(e)[:60]))
                continue
            if len(pool.items) > before:
                used.append(name)
    pool.freeze()
    return pool, used, skipped


def paper_numbers(text, pool=None):
    text = re.split(r"(?im)^\s*#*\s*(?:references|bibliography|参考文献)\s*$", text)[0]
    headers = []
    for line, original in enumerate(text.splitlines(), 1):
        delim = "&" if "&" in original else "|" if "|" in original else None
        if delim:
            cells = original.strip().strip("|").split(delim)
            if delim == "&" and r"\\" in original:
                parts = original.split(r"\\")
                headers = parts[0].split("&")
                cells = parts[1].split("&")
            def has_metric(cell):
                info = context(cell)
                return bool((pool.enrich(cell, info) if pool else info).get("metric"))
            if not PAPER_NUM.search(original) and any(has_metric(x) for x in cells):
                headers = cells
        else:
            headers = []
        flat = re.sub(r"\\(?:cite\w*|ref|label|url|href|includegraphics|vspace|hspace|begin|end)\s*(?:\[[^\]]*\])?\{[^}]*\}", lambda m: " " * len(m[0]), original)
        for m in PAPER_NUM.finditer(flat):
            before = flat[max(0, m.start()-100):m.start()]
            if SKIP_CTX.search(before.rstrip("~ {")):
                continue
            raw = "".join(m[0].replace("−", "-").replace("\\", "").split())
            if raw.endswith("%") and re.match(r"\s*(?:CI\b|confidence interval|置信区间)", flat[m.end():], re.I):
                continue
            left = re.split(r"(?<!\d)\.\s|\.\s+(?=[A-Z\u4e00-\u9fff])|[。；;,，&|]|\bagainst\b|\bversus\b", before)[-1]
            right = re.split(r"\.\s|[。；;,，&|]|\bagainst\b|\bversus\b|\d+\.\d+", flat[m.end():m.end()+55])[0]
            ctx = (left + raw + right).strip()
            if delim and headers and len(cells) == len(headers):
                prefix = original[:m.start()].split(r"\\")[-1]
                c = prefix.lstrip().lstrip("|").count(delim)
                if 0 < c < len(headers):
                    name = prefix.split(delim)[0] if delim == "&" else cells[0]
                    ctx = "%s %s %s" % (name.strip(), headers[c].strip(), raw)
            yield raw, ctx, bool(STAT.search(before)), line, m.start()+1


def _swap(a, b):
    """Same digits, two neighbours exchanged (87.6 / 86.7): the classic transcription slip."""
    if len(a) != len(b) or a == b:
        return False
    s, t = a.replace(".", ""), b.replace(".", "")
    e = [i for i in range(len(s)) if i < len(t) and s[i] != t[i]]
    return len(s) == len(t) and len(e) == 2 and e[1] == e[0] + 1 and s[e[0]] == t[e[1]] and s[e[1]] == t[e[0]]


def compare(raw, claim, pool):
    s = raw.rstrip("%")
    v, h = float(s), mx.half(s)
    metric = claim.get("metric")
    exact, conflicts, hints = [], [], []
    for x, where, info in pool.metrics.get(metric, ()):
        if any(claim[k] != info[k] for k in (claim.keys() & info.keys()) - {"unit"}):
            continue
        if not claim.get("aggregation") and info.get("aggregation") not in (None, "mean"):
            continue
        src_unit, dest = info.get("unit"), claim.get("unit")
        if metric in RATIOS:
            src_unit = src_unit or ("fraction" if 0 <= x <= 1 else None)
            dest = dest or ("fraction" if 0 <= v <= 1 else None)
        y = x
        if src_unit == "fraction" and dest == "%" and metric in RATIOS:
            y *= 100
        elif src_unit == "%" and dest == "fraction" and metric in RATIOS:
            y /= 100
        elif src_unit and dest and src_unit != dest:
            continue
        claim_keys = set(claim) - {"unit"}
        info_keys = set(info) - {"unit"}
        if "aggregation" not in claim_keys and info.get("aggregation") == "mean":
            info_keys = info_keys - {"aggregation"}
        complete = (claim_keys == info_keys
                    and bool(src_unit) == bool(dest) and (dest or metric not in RATIOS | {"latency"}))
        label = "%g ← %s" % (y, where)
        if "?" in info.values() or "?" in claim.values():
            continue
        if abs(y - v) <= h + 1e-12:
            (exact if complete else hints).append(label)
        elif complete or _swap(s, "%.*f" % (mx.decimals(s), y)):
            conflicts.append((complete, label))
    strong = [x for complete, x in conflicts if complete]
    if len(exact) == 1 and not conflicts and not hints:
        return "traced", exact, []
    if strong or conflicts and not exact and not hints:
        return "conflict", (strong or [x for _, x in conflicts])[:5], (exact + hints)[:3]
    if exact or hints:
        return "candidate", (exact + hints)[:5], [x for _, x in conflicts[:3]]
    numeric = [x[1] for x in pool.near(v-h, v+h)[:3]]
    return ("candidate", [], numeric) if numeric else ("orphan", [], [])


def check(text, src, pool, used):
    out, rows = [], []
    for raw, ctx, stat, line, col in paper_numbers(text, pool):
        claim = pool.enrich(ctx, context(ctx))
        status, sources, other = compare(raw, claim, pool) if not stat else ("statistic", [], [])
        rows.append({"document": src, "line": line, "column": col, "paper": raw, "context": ctx,
                     "claim": claim, "status": status, "source": sources, "unverified": other})
        if status in ("traced", "statistic"):
            continue
        conflict = status == "conflict"
        position = "第%d行第%d列 %s（%s）" % (line, col, raw, ctx)
        obs = position
        if sources:
            obs += "；候选：" + " | ".join(sources[:3])
        if other:
            obs += "；其他待核候选：" + " | ".join(other)
        out.append(finding("trace", "near_miss" if conflict else "orphan",
                           "论文数字与候选记录不符" if conflict else "论文数字缺少唯一可核对的来源", src, obs,
                           "可能存在抄录、版本或汇总口径差异；同值不能证明同源",
                           ["其他实验或引用值", "聚合方式、单位或舍入不同"],
                           "核对模型、数据集、分组、单位和版本，按原始记录独立重算",
                           "medium" if conflict else "weak", key="%s:%d:%d" % (src, line, col)))
        if conflict and len(sources) == 1 and not other and "?" not in claim.values():
            out[-1]["match"] = dict(value=raw, claim=claim, source=sources[0], position=position)
    return out, rows
