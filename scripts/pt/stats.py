"""Recompute what the paper itself prints: p values, GRIM, percentages, group tests, intervals, F1, counts."""
import math
import re
from bisect import bisect_right
from itertools import product

from . import design, mathx as mx
from .core import finding

N = r"[-−–]?\d*\.?\d+(?:[eE][-−]?\d+)?"
REPORT = re.compile(r"(?P<k>[tFr]|χ2|χ²|chi2|X2|[zZ])\s*(?:\(\s*(?P<d1>\d+\.?\d*)\s*(?:,\s*(?:N\s*=\s*)?(?P<d2>\d+\.?\d*))?\s*\))?\s*=\s*(?P<v>%s)"
                    r"\s*[,;，；]\s*(?:[^.;()]{0,40}?[,;，；]\s*)?[pP]\s*(?P<op>[=<>≤≥])\s*(?P<p>\d*\.\d+(?:[eE][-−]\d+)?)" % N)
RATIO = re.compile(r"\b(?P<k>OR|HR|RR|aOR|aHR|odds ratio|hazard ratio|risk ratio)\b[^\d]{0,12}(?P<e>\d+\.\d+)[^\d]{0,30}(?:95\s*%%?\s*(?:CI|confidence interval|置信区间))[^\d]{0,6}"
                   r"(?P<l>\d+\.\d+)\s*(?:-|–|—|,|to|至|~)\s*(?P<u>\d+\.\d+)(?:[^\d]{0,12}?[pP]\s*(?P<op>[=<>])\s*(?P<p>\d*\.\d+))?" .replace("%%", "%"), re.I)
FRAC = re.compile(r"(?<![\d.])(\d{1,6})\s*(?:/|of|out of)\s*(\d{1,6})\s*(?:[^\d()]{0,25})\(\s*(\d+\.\d+)\s*%\s*\)")
MSD = re.compile(r"^\s*([-−]?\d+\.\d+)\s*(?:\(|±|\+/-|\\pm)\s*(\d+\.\d+)\s*\)?\s*([*†‡]*)\s*$")
KPCT = re.compile(r"^\s*(\d{1,6})\s*\(\s*(\d+(?:\.\d+)?)\s*%?\s*\)\s*$")
HEAD_N = re.compile(r"\b[nN]\s*=\s*(\d+)")
SCALE = re.compile(r"likert|scale|score|rating|questionnaire|number of|count|items?\b|量表|评分|计分|问卷|个数|次数", re.I)
STAT_HEAD = re.compile(r"^\s*(t|f|f-?\s*tests?|t-?\s*tests?|t值|f值|f-?statistics?)\s*$", re.I)


DIRECTION = re.compile(
    r"\b(?P<verb>increased|decreased|rose|fell|dropped|grew)\s+from\s+(?P<a>-?\d+(?:\.\d+)?)\s*(?P<u>%?)\s+to\s+(?P<b>-?\d+(?:\.\d+)?)(?P<v>%?)"
    r"|(?:从|由)\s*(?P<c>-?\d+(?:\.\d+)?)\s*(?P<w>%?)\s*(?P<change>上升|下降|增[长加]|降低|提高|减少)[到至]\s*(?P<d>-?\d+(?:\.\d+)?)(?P<x>%?)", re.I)
EQUIVALENCE = re.compile(
    r"(?:(?P<reason>\b(?:since|because)\b|由于|因为)[^.。;；]{0,80}?)?"
    r"(?:no (?:statistically )?significant difference|not (?:statistically )?significant|差异(?:无统计学意义|不显著)|无显著差异)"
    r"[^.。;；\n]{0,60}?(?(reason)[,，]|(?:therefore|hence|thus|证明|故|说明|因此))\s*(?:the \w+ (?:are|were) |两组|二者|是|为)*"
    r"(?:clinically )?(?:equivalent\b|non[- ]?inferior\b|等效|非劣效)", re.I)


def fnum(s):
    return float(s.replace("−", "-").replace("–", "-"))


def check_text(text, src):
    """Findings from running text."""
    out = []
    # Keep offsets in the parsed manuscript even after whitespace and TeX normalization.
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    collapsed, removed = [], [0]
    for gap in re.finditer(r"\s{2,}", text):
        collapsed.append(gap.start() + 1 - removed[-1])
        removed.append(removed[-1] + len(gap[0]) - 1)
    flat = re.sub(r"\s+", " ", text)
    plain = flat.replace(r"\%", "%")
    escapes = [m.start() - i for i, m in enumerate(re.finditer(r"\\%", flat))]

    def location(pos):
        offset = pos + removed[bisect_right(collapsed, pos)]
        line = bisect_right(starts, offset)
        return "第%d行第%d列 " % (line, offset - starts[line - 1] + 1)

    def ctx(m, w=60):
        return location(m.start()) + "…" + flat[max(0, m.start() - w):m.end() + 20].strip() + "…"

    for m in DIRECTION.finditer(plain):
        if re.search(r"\b(?:not|never)\s*$|(?:没有|并未|并非|未)$", plain[max(0, m.start()-12):m.start()], re.I):
            continue
        a, b = float(m["a"] or m["c"]), float(m["b"] or m["d"])
        up = (m["verb"] or m["change"]).lower() in ("increased", "rose", "grew", "上升", "增长", "增加", "提高")
        if bool(m["u"] or m["w"]) != bool(m["v"] or m["x"]) or a == b or up == (b > a):
            continue
        out.append(finding("stats", "direction", "文字描述与数值变化方向相反", src,
                           location(m.start() + bisect_right(escapes, m.start())) + m[0],
                           "按原顺序，后值减前值为 %g" % (b-a), ["比较对象或单位切换", "否定句或引用原文"],
                           "核对时间顺序、比较方向和指标优劣，重算摘要中的差值", key=m[0]))
    for m in EQUIVALENCE.finditer(flat):
        if re.search(r"不能|不可|并非|不足以|无法|does not|cannot", m[0], re.I):
            continue
        out.append(finding("stats", "equivalence", "从差异不显著推断等效或非劣", src, ctx(m),
                           "常规差异检验不显著本身不足以支持等效或非劣",
                           ["另有预设界值和相应区间分析", "讨论他人推断的局限"],
                           "对照预设界值、效应区间和分析集，证据不足时收窄结论", key=m[0]))
    for m in REPORT.finditer(flat):
        k, v, op, p = m["k"], fnum(m["v"]), m["op"], float(m["p"])
        d1, d2 = (float(m[x]) if m[x] else None for x in ("d1", "d2"))
        h = mx.half(m["v"].replace("−", "-"))
        fn = None
        if k == "t" and d1 and not d2:
            fn = lambda x: mx.p_t(x, d1)
        elif k == "F" and d1 and d2:
            fn = lambda x: mx.p_f(x, d1, d2)
        elif k == "r" and d1 and not d2 and abs(v) <= 1:
            fn = lambda x: mx.p_r(x, d1)
        elif k in ("χ2", "χ²", "chi2", "X2") and d1:
            fn = lambda x: mx.p_chi2(x, d1)
        elif k in "zZ":
            fn = mx.p_z
        if not fn:
            continue
        hi, lo = fn(max(0.0, abs(v) - h)), fn(abs(v) + h)
        hp = mx.half(m["p"])
        ok = {"=": lo - hp <= p <= hi + hp, "<": lo < p, "≤": lo <= p, ">": hi > p, "≥": hi >= p}[op]
        one = k in "tzZr" and op == "=" and lo / 2 - hp <= p <= hi / 2 + hp
        if ok or one:
            continue
        real = (lo + hi) / 2 <= 0.05
        flip = real != (p <= 0.05) if op == "=" else (not real and p <= 0.05) if op in "<≤" else real
        out.append(finding("stats", "p_recompute", "检验统计量与 p 值对不上" + ("，显著性结论翻转" if flip else ""), src, ctx(m),
                           "按文中统计量和自由度重算，p 应在 %.3g–%.3g" % (min(lo, hi), max(lo, hi)),
                           ["单侧检验或多重比较校正未写明", "统计量、自由度或 p 值抄写错误"], "找到统计软件的原始输出核对；校正方法写进 Methods",
                           "strong" if flip else "medium", key=re.sub(r"\s", "", m.group(0))))
    for m in RATIO.finditer(flat):
        e, l, u = (float(m[x]) for x in "elu")
        w = max(mx.half(m[x]) for x in "elu")
        where = dict(src=src, key=re.sub(r"\s", "", m.group(0)))
        if not l <= e <= u:
            out.append(finding("stats", "ci_estimate", "点估计在所报区间外，需核对区间构造方法", where["src"], ctx(m), "%.3g 不在 [%.3g, %.3g] 内" % (e, l, u), ["非中心区间或重抽样区间", "抄写错误"], "核对模型输出", "strong", key=where["key"]))
            continue
        if l > 0 and m["p"]:
            p = float(m["p"])
            ps = [mx.p_z(math.log(ee) / ((math.log(uu) - math.log(ll)) / 3.92)) for ee in (e - w, e + w) for ll in (max(1e-6, l - w), l + w) for uu in (u - w, u + w) if uu > ll and ee > 0]
            lo, hi = min(ps), max(ps)
            hp = mx.half(m["p"])
            bad = (m["op"] == "=" and not (lo * 0.6 - hp <= p <= hi * 1.6 + hp)) or (m["op"] == "<" and lo > p) or (m["op"] == ">" and hi < p)
            if bad:
                flip = (l > 1 or u < 1) != ((p <= 0.05) if m["op"] != ">" else False)
                out.append(finding("stats", "ci_p", "按对数 Wald 假设核算的区间与 p 值不符", src, ctx(m), "假设同一模型及双侧检验，由区间反推 p 约为 %.3g–%.3g" % (lo, hi), ["精确检验/似然比检验与 Wald 区间混用", "抄写错误"],
                                   "核对模型输出，并写明 p 与 CI 各自的方法", "strong" if flip else "medium", key=where["key"]))
    for m in FRAC.finditer(flat):
        a, b, pc = int(m[1]), int(m[2]), float(m[3])
        if b and a <= b and abs(100 * a / b - pc) > mx.half(m[3]) * 2:
            out.append(finding("stats", "percent", "分数与百分比对不上", src, ctx(m), "%d/%d = %.4g%%，文中为 %s%%" % (a, b, 100 * a / b, m[3]), ["分母换成了另一个子集"], "核对分母定义", "medium", key=re.sub(r"\s", "", m.group(0))))
    cursor = 0
    for sent in re.split(r"(?<=[.。;；])\s+(?=[A-Z\u4e00-\u9fff])", flat):
        start = flat.index(sent, cursor)
        cursor = start + len(sent)
        parts = [int(x) for x in re.findall(r"\(\s*[nN]\s*=\s*(\d+)\s*\)", sent)]
        tot = re.search(r"(?:^|[^\d.])(\d{2,6})\s+(?:total|participants|patients|subjects|individuals|samples|例|名|人)", sent)
        if len(parts) >= 3 and tot and sum(parts) != int(tot[1]) and 0.7 * int(tot[1]) < sum(parts) < 1.3 * int(tot[1]) and int(tot[1]) not in parts:
            out.append(finding("stats", "n_sum", "分组人数相加不等于总数", src, location(start + tot.start(1)) + "…" + sent[max(0, tot.start() - 10):tot.start() + 200].strip() + "…", "%s = %d，文中总数 %s" % (" + ".join(map(str, parts)), sum(parts), tot[1]),
                               ["有人缺失分组信息或被排除，但未说明", "分组可重叠"], "补上流程图或逐步排除人数", "medium", key="nsum" + "-".join(map(str, parts))))
    for m in re.finditer(r"[pP]\s*=\s*0?\.0+(?!\d)", flat):
        out.append(finding("stats", "p_zero", "p 值写成了 0", src, ctx(m), "应区分实际计算值、下溢和显示精度", ["软件把很小的 p 显示为 0.000"], "改写为 p < 0.001 或给出精确值", "weak", key="pzero"))
    return out


def abstract_gaps(text, src):
    """Precise numbers in the abstract that never reappear in the body."""
    m = re.search(r"(?is)(?:\\begin\{abstract\}|\babstract\b|摘\s*要)(.{200,3500}?)(?:\\end\{abstract\}|\n\s*(?:#+\s*)?(?:\d\.?\s*)?(?:introduction|keywords?|关键词|引言|前言)\b)", text)
    if not m:
        return []
    body = text[m.end():]
    have = {x for x in re.findall(r"\d+\.\d+", body)}
    vals = [float(x) for x in have]
    miss = []
    for x in dict.fromkeys(re.findall(r"(?<![\d.])\d+\.\d+(?![\d.])", m[1])):
        if x not in have and not any(abs(v - float(x)) <= mx.half(x) or abs(v * 100 - float(x)) <= mx.half(x) for v in vals):
            miss.append(x)
    if len(body) < 3000 or not miss:
        return []
    return [finding("stats", "abstract_gap", "摘要里的数字在正文找不到", src, miss, "摘要常在最后修改，数字最容易与正文脱节",
                    ["由正文数字换算得到", "数字只出现在图或补充材料里"], "逐个指出它在正文、表或图中的出处", "medium", key="abstract")]


def _header(rows):
    """(index of first data row, per-column n, per-column title)."""
    width = max(map(len, rows))
    first = next((i for i, r in enumerate(rows) if sum(bool(MSD.match(c) or KPCT.match(c) or re.match(r"^\s*-?\d+(\.\d+)?\s*%?\s*[*†‡]*\s*$", c)) for c in r[1:]) >= 2), len(rows))
    ns, titles = [None] * width, [""] * width
    for r in rows[:first]:
        for c, cell in enumerate(r):
            m = HEAD_N.search(cell)
            if m:
                ns[c] = int(m[1])
            if cell.strip():
                titles[c] = (titles[c] + " " + cell).strip()
    return first, ns, titles


def check_tables(tabs, src, integer=None):
    """Findings from tables: GRIM/GRIMMER, n (%), two-group tests, star levels, F1, same statistic with another n."""
    out, seen = [], {}
    for name, rows in tabs:
        rows = [r for r in rows if any(c.strip() for c in r)]
        if len(rows) < 2:
            continue
        loc = "%s %s" % (src, name) if name else src
        first, ns, titles = _header(rows)
        whole = " ".join(" ".join(r) for r in rows)
        scale = integer if integer is not None else bool(SCALE.search(whole))
        bad_grim, bad_sd, bad_pct, bad_test, worst, tested, pct_ok = [], [], [], [], 0, 0, 0
        for r in rows[first:]:
            label = r[0].strip()
            cells = [(c, MSD.match(v), KPCT.match(v)) for c, v in enumerate(r)]
            for c, ms, kp in cells:
                n = ns[c] if c < len(ns) else None
                if ms and n:
                    seen.setdefault((label.lower(), ms[1], ms[2]), []).append((n, "%s / %s" % (loc, titles[c][:40])))
                    if scale and mx.grim_testable(ms[1], n):
                        tested += 1
                        ok, near = mx.grim(ms[1], n)
                        if not ok:
                            bad_grim.append("%s [%s]：均值 %s，n=%d，最近的可能值 %.4f" % (label[:50], titles[c][:30], ms[1], n, near))
                        elif not mx.grimmer(ms[1], ms[2], n):
                            bad_sd.append("%s [%s]：均值 %s、SD %s 无法由 %d 个整数产生" % (label[:50], titles[c][:30], ms[1], ms[2], n))
                if kp and n and int(kp[1]) <= n:
                    want = 100 * int(kp[1]) / n
                    if abs(want - float(kp[2])) <= mx.half(kp[2]) * 1.2:
                        pct_ok += 1
                    else:
                        bad_pct.append("%s [%s]：%s，应为 %.4g%%" % (label[:50], titles[c][:30], r[c], want))
            for c in range(2, len(r)):                      # two groups followed by their test
                a, b = MSD.match(r[c - 2]), MSD.match(r[c - 1])
                s = re.match(r"^\s*([-−]?\d+\.\d+)\s*(\**)\s*$", r[c])
                if not (a and b and s and c < len(titles) and STAT_HEAD.match(titles[c]) and ns[c - 2] and ns[c - 1]):
                    continue
                n1, n2 = ns[c - 2], ns[c - 1]
                lo, hi = mx.two_group(a[1], a[2], n1, b[1], b[2], n2)
                is_f = titles[c].strip().lower().startswith("f")
                lo, hi = (lo * lo, hi * hi) if is_f else (lo, hi)
                v, h = abs(fnum(s[1])), mx.half(s[1])
                p = mx.p_f(v, 1, n1 + n2 - 2) if is_f else mx.p_t(v, n1 + n2 - 2)
                claim = {1: 0.05, 2: 0.01, 3: 0.001}.get(len(s[2]))
                if claim and p > claim * 1.05:
                    worst = 2
                    bad_test.append("%s：%s 的星号声称 p<%g，但该统计量（df=%d）对应 p=%.3g" % (label[:50], r[c], claim, n1 + n2 - 2, p))
                if not lo * 0.97 - h <= v <= hi * 1.03 + h:
                    ratio = max(v, 1e-9) / max((lo + hi) / 2, 1e-9)
                    worst = max(worst, 2 if ratio > 2 or ratio < 0.5 else 1)
                    bad_test.append("%s：%s vs %s（n=%d, %d），文中 %s=%s，重算范围 %.3g–%.3g" % (label[:50], r[c - 2], r[c - 1], n1, n2, "F" if is_f else "t", r[c], lo, hi))
        if bad_test:
            out.append(finding("stats", "group_test", "组间检验与表中均值、SD、n 对不上", loc, bad_test, "读者只用表里的数字就能复算这些行", ["检验用了协变量、配对或转换后的数据", "某个数字抄写错误"],
                               "重跑这些检验；若用了其他模型，在表注写明", "strong" if worst == 2 else "medium", key=name + "group"))
        if bad_grim or bad_sd:
            out.append(finding("stats", "grim", "按单项整数假设，均值或 SD 与给定样本量不符", loc, bad_grim + bad_sd, "整数评分的均值只能取有限个值；可检 %d 格，不符 %d 格" % (tested, len(bad_grim) + len(bad_sd)),
                               ["有缺失值，实际 n 小于表头 n", "量表由多个条目平均而来（条目数会放宽限制）", "允许填半分"], "用原始数据重算；若 n 因缺失而变化，逐格标注 n",
                               "strong" if len(bad_grim) + len(bad_sd) >= 3 else "medium", key=name + "grim"))
        if bad_pct and (pct_ok >= len(bad_pct) or "%" in whole):
            out.append(finding("stats", "table_percent", "表中 n (%) 与分母对不上", loc, bad_pct, "另有 %d 格吻合表头 n，须逐行核对分析集" % pct_ok, ["该行有缺失，分母不同"], "核对每行分母并在表注说明", "medium", key=name + "pct"))
        out += _f1(rows, first, titles, loc, name)
    for (label, m, s), hits in seen.items():
        if label and len({n for n, _ in hits}) > 1:
            out.append(finding("stats", "n_conflict", "同一统计量在不同表里样本量不同", [w for _, w in hits],
                               "%s：%s (%s) 的 n 分别为 %s" % (label, m, s, " / ".join(str(n) for n, _ in hits)), "均值和标准差完全相同，却来自不同人数",
                               ["总体与子集、不同时间窗或缺失处理", "独立估计碰巧舍入同值"], "对照表题、组别与入组清单，确认同一分析集再重算", "medium", key="n|%s|%s|%s" % (label, m, s)))
    conflicts = [f for f in out if f["check"] == "n_conflict"]
    if len(conflicts) > 1:                                   # one wrong header explains them all
        out = [f for f in out if f["check"] != "n_conflict"]
        out.append(finding("stats", "n_conflict", "同一批统计量在不同表里样本量不同", sorted({w for f in conflicts for w in f["where"]}), [o for f in conflicts for o in f["observed"]],
                           conflicts[0]["why"], conflicts[0]["benign"], conflicts[0]["verify"], "medium", key="n_conflict"))
    return out


def _f1(rows, first, titles, loc, name):
    col = {}
    for i, t in enumerate(titles):
        t = t.lower()
        for k, pat in (("p", r"\bprec(ision)?\b|精确率|查准"), ("r", r"\brec(all)?\b|召回|查全"), ("f", r"\bf-?1\b|\bf1[- ]?score\b")):
            if re.search(pat, t):
                col.setdefault(k, i)
    if len(col) < 3:
        return []
    bad = []
    for r in rows[first:]:
        try:
            v = {k: float(re.match(r"^\s*(\d+(?:\.\d+)?)", r[i])[1]) for k, i in col.items()}
        except (TypeError, IndexError):
            continue
        h = max(mx.half(re.match(r"^\s*(\d+(?:\.\d+)?)", r[i])[1]) for i in col.values())
        if v["p"] + v["r"] == 0:
            continue
        f1 = 2 * v["p"] * v["r"] / (v["p"] + v["r"])
        if abs(f1 - v["f"]) > 2.5 * h:
            bad.append("%s：P=%s R=%s → F1 应为 %.4g，表中 %s%s" % (r[0][:40], r[col["p"]], r[col["r"]], f1, r[col["f"]], "（超出 P 与 R 之间）" if not min(v["p"], v["r"]) - h <= v["f"] <= max(v["p"], v["r"]) + h else ""))
    if not bad:
        return []
    return [finding("stats", "f1", "F1 与精确率、召回率对不上", loc, bad, "同一混淆矩阵下，F1 是 P 与 R 的调和平均", ["宏平均 F1 不满足该恒等式（表注需写明 macro）"], "用评测脚本重算，并写明 micro/macro", "medium", key=name + "f1")]


# Only use explicitly named columns with known units and conventions.
EQUATIONS = {
    "pce": (("voc_v", "jsc_ma_cm2", "ff", "pin_mw_cm2", "pce_pct"), "光伏效率", "100 × Voc × Jsc × FF / Pin",
            lambda v, j, ff, p: 100 * v * j * ff / p, "参数取自不同工作点，或 FF 按百分数记录"),
    "pce_pct_ff": (("voc_v", "jsc_ma_cm2", "ff_pct", "pin_mw_cm2", "pce_pct"), "光伏效率", "Voc × Jsc × FF(%) / Pin",
                   lambda v, j, ff, p: v * j * ff / p, "参数取自不同工作点或单位不同"),
    "uncertainty": (("combined_standard_uncertainty", "coverage_factor", "expanded_uncertainty"),
                    "扩展不确定度", "U = k × u_c", lambda u, k: u * k, "单位不同或区间由其他方法构造"),
    "regression_t": (("estimate", "std_error", "t_stat"), "回归 t 统计量", "t = 估计值 / 标准误",
                     lambda b, se: b / se, "检验的零假设值非零，或报告绝对 t 值"),
}


def check_equations(sheet):
    """Check the interval allowed by the printed precision of each input."""
    found, notes, gaps = [], [], []
    if not sheet.rows:
        return found, notes, gaps
    cols = design.header(sheet.rows[0])
    if {"voc_v", "jsc_ma_cm2", "pce_pct"} <= cols.keys() and ({"ff", "ff_pct"} & cols.keys()) and "pin_mw_cm2" not in cols:
        gaps.append(sheet.label() + "：缺入射光强列 Pin_mW_cm2，未自动复算光伏效率（若为 AM 1.5G 100 mW/cm² 请人工复核）")
    for key, (names, title, formula, compute, benign) in EQUATIONS.items():
        if not set(names) <= cols.keys():
            continue
        bad, tested, skipped = [], 0, 0
        for i, row in enumerate(sheet.rows[1:], 2):
            raw = [design.value(row, cols[k]) for k in names]
            if not all(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", x) for x in raw):
                skipped += 1
                continue
            *inputs, reported = map(float, raw)
            *errors, margin = map(mx.half, raw)
            if key == "uncertainty":
                errors[1] = 0  # k is the stated multiplier
            if (inputs[-1] <= errors[-1]
                    or (key == "pce" and not 0 < inputs[2] <= 1)
                    or (key == "pce_pct_ff" and not 0 < inputs[2] <= 100)):
                skipped += 1
                continue
            tested += 1
            bounds = [compute(*point) for point in product(*[(x-h, x+h) for x, h in zip(inputs, errors)])]
            if not min(bounds)-margin <= reported <= max(bounds)+margin:
                bad.append("第%d行：重算 %.6g，报告 %s" % (i, compute(*inputs), raw[-1]))
        if tested:
            notes.append("%s：按 %s 复算 %d 行" % (sheet.label(), formula, tested))
        if skipped:
            gaps.append("%s：%s 有 %d 行输入不完整或口径不明" % (sheet.label(), title, skipped))
        if bad:
            found.append(finding("stats", "pce" if key == "pce_pct_ff" else key, title + "超出舍入允许范围", sheet.label(), bad, formula,
                                 [benign], "确认行、单位与公式适用条件，用未舍入的原始量复算"))
    return found, notes, gaps
