"""Numeric forensics on source data: reuse, transforms, shared decimals, row copies, RNG fingerprints."""
import math
import re
from collections import Counter, defaultdict

from . import rng, tables
from .core import finding

AXIS = re.compile(r"(^|[\s_(/.\-])(time|day|days|hour|hours|hr|min|sec|week|month|year|date|dose|conc\w*|concentration|id|index|idx|no|num|"
                  r"number|rank|order|chr\w*|start|end|pos\w*|position|strand|x|epoch|step|iter\w*|fold|seed|temp\w*|temperature|"
                  r"subject|sample|patient|mouse|animal|participant|well|plate|replicate|wavelength|frequency|freq|angle|2theta|2θ|theta|raman shift|wavenumber|potential|voltage|lat\w*|lon\w*|depth|cycle|level|"
                  r"受试者|样本|样品|患者|时间|日期|序号|编号|浓度|剂量|温度|波长|频率|角度|年份|天数|坐标|轮次)($|[\s_)/.\-\d:：(])", re.I)
UNIT = re.compile(r"[(（\[/ ](n|u|μ|µ|m)?(M|mol|g|mg|ug|μg|µg|ng)(/\w+)?[)）\]]?\s*$")
CONTROL = re.compile(r"\b(ctrl|control|con|vehicle|mock|nc|shnc|sinc|scramble|wt|wild[- ]?type|sham|blank|dmso|pbs|untreated|baseline)\b|对照|空白", re.I)
DERIVED = re.compile(r"\b(mean|avg|average|sd|sem|std|se|ci|upper|lower|total|sum|ratio|fold|log\w*|norm\w*|percent\w*|rate|p[- ]?adj|p[- ]?val\w*|"
                     r"z[- ]?score|cum\w*|volume|area|diff\w*|delta)\b|%|均值|平均|标准差|合计|总计|比值|归一", re.I)
PANEL = re.compile(r"((?:ED|Extended Data|Supp\w*\.?|S)?\s*Fig(?:ure)?s?\.?\s*S?\d+\s*[a-z]?|Table\s*S?\d+\s*[a-z]?|图\s*S?\d+\s*[a-z]?)", re.I)
MAX_PAIR_SERIES = 500


class Series:
    __slots__ = ("sheet", "axis", "line", "start", "vals", "dec", "heads", "grid", "formula", "diffs", "info", "panel")

    def __init__(self, sheet, axis, line, start, raw, heads, formula, panel=""):
        self.sheet, self.axis, self.line, self.start, self.heads, self.formula = sheet, axis, line, start, heads, formula
        self.panel = panel
        self.vals = [float("%.12g" % float(x)) for x in raw]
        ds = [tables.decimals_of(v) for v in self.vals]
        self.dec = max(ds)
        q = sorted(self.vals)
        spread = q[int(0.9 * (len(q) - 1))] - q[int(0.1 * (len(q) - 1))] or q[-1] - q[0]
        self.grid = min(40.0, math.log2(1 + spread * 10 ** self.dec)) if spread > 0 else 0.0
        self.diffs = tuple(round(b - a, 9) for a, b in zip(self.vals, self.vals[1:]))
        self.info = min(0.75 * self.grid, _rarity(self.vals), _rarity(self.diffs))

    def cells(self, a=0, b=None):
        b = len(self.vals) if b is None else b
        if self.axis == "col":
            c = tables.col_name(self.line)
            return "%s%d:%s%d" % (c, self.start + a + 1, c, self.start + b)
        return "%s%d:%s%d" % (tables.col_name(self.start + a), self.line + 1, tables.col_name(self.start + b - 1), self.line + 1)

    def name(self):
        return " / ".join(h[:40] for h in self.heads[-3:]) or "（无表头）"

    def where(self, a=0, b=None):
        name = self.name()
        if self.panel and self.panel not in name:
            name = self.panel + " / " + name
        return "%s!%s（%s）" % (self.sheet.label(), self.cells(a, b), name)

    def is_axis(self):
        v = self.vals
        if self.regular():
            return True
        if self.named_axis() and (len(v) < 30 or self.dec == 0 or self.info < 2):
            return True                                    # settings and labels; a long irregular column was measured
        up = v == sorted(v) or v == sorted(v, reverse=True)
        return up and (self.dec == 0 and len(v) > 8 or bool(self.heads and UNIT.search(self.heads[-1])))


    def named_axis(self):
        return bool(self.heads and AXIS.search(" " + self.heads[-1] + " "))

    def regular(self):
        """Evenly spaced, or spaced as smoothly as a spectrometer grid; a measured curve is rougher."""
        d = self.diffs
        if len(set(d)) == 1:
            return True
        if len(d) < 7 or not (min(d) > 0 or max(d) < 0):
            return False
        step = sorted(map(abs, d))[len(d) // 2]
        return max(abs(b - a) for a, b in zip(d, d[1:])) <= max(3.01 * 10 ** -self.dec, 0.02 * step)


def _rarity(v):
    """Bits per value implied by how often values repeat inside the series (coarse data carries less)."""
    n = len(v)
    rep = sum(c * (c - 1) for c in Counter(v).values()) / (n * (n - 1)) if n > 1 else 1
    return -math.log2(rep) if rep > 0 else 99.0


def extract(sheet, min_len=5, rows_too=True):
    rows, out = sheet.rows, []
    width = max((len(r) for r in rows), default=0)

    def cell(r, c):
        return rows[r][c] if c < len(rows[r]) else ""

    def heads_above(r, c):
        got, k = [], r - 1
        while k >= 0 and len(got) < 3 and k >= r - 5:
            t, cc = cell(k, c), c
            while not t and cc > 0 and k < r - 1:           # merged header: borrow from the left
                cc -= 1
                t = cell(k, cc)
            if t and not tables.is_num(t):
                got.append(t)
            k -= 1
        return got[::-1]

    def panel_above(r, c):
        for k in range(r, max(-1, r - 9), -1):
            for cc in range(c, max(-1, c - 9), -1):              # panel titles sit up and to the left
                m = PANEL.search(cell(k, cc))
                if m:
                    return re.sub(r"\s+", " ", m.group(1)).strip()
        return ""

    for c in range(width):
        r = 0
        while r < len(rows):
            if not tables.is_num(cell(r, c)):
                r += 1
                continue
            s = r
            while r < len(rows) and tables.is_num(cell(r, c)):
                r += 1
            if r - s >= min_len:
                f = sum((k, c) in sheet.formulas for k in range(s, r)) > 0.5 * (r - s)
                out.append(Series(sheet, "col", c, s, [cell(k, c) for k in range(s, r)], heads_above(s, c), f, panel_above(s, c)))
    if rows_too and len(rows) <= 400:
        for r in range(len(rows)):
            c = 0
            while c < len(rows[r]):
                if not tables.is_num(cell(r, c)):
                    c += 1
                    continue
                s = c
                while c < len(rows[r]) and tables.is_num(cell(r, c)):
                    c += 1
                top = bot = r
                while top > 0 and tables.is_num(cell(top - 1, s)):
                    top -= 1
                while bot + 1 < len(rows) and tables.is_num(cell(bot + 1, s)):
                    bot += 1
                if c - s >= max(min_len, bot - top + 1):      # wider than tall: replicates run along the row
                    left = [x for x in rows[r][:s] if x][-1:]
                    f = sum((r, k) in sheet.formulas for k in range(s, c)) > 0.5 * (c - s)
                    out.append(Series(sheet, "row", r, s, rows[r][s:c], heads_above(r, s)[:1] + left, f, panel_above(r, s)))
    return out


def ordinary(a, b, off):
    """Structures that explain an exact relation without any mistake: lagged variables and tidy tables."""
    if a.sheet is not b.sheet or a.axis != b.axis:
        return 0
    if a is not b and off and len(a.vals) - abs(off) >= 0.9 * len(b.vals) and len(a.vals) >= 30:
        return 2                                             # x and x_lag1
    return 1 if tidy(a.sheet) and not a.panel else 0         # one row per subject: repeated covariates, recoded columns


def tidy(sheet):
    if not hasattr(sheet, "_tidy"):
        rows = [r for r in sheet.rows if any(r)]
        head = rows[0] if rows else []
        body = rows[1:200]
        labelled = [c for c in range(len(head)) if body and sum(not tables.is_num(r[c]) and bool(r[c]) for r in body if c < len(r)) > 0.5 * len(body)]
        named = any(AXIS.search(" " + h + " ") for h in head)
        sheet._tidy = len(rows) >= 20 and all(h and not tables.is_num(h) for h in head[1:]) and bool(labelled or named or not head[0])
    return sheet._tidy


def grade(bits, *series, cap=None):
    level = 0 if bits >= 60 else 1 if bits >= 32 else 2
    if level == 0 and all(CONTROL.search(s.name()) for s in series):
        level = 1
    if any(DERIVED.search(s.heads[-1] if s.heads else "") or s.named_axis() for s in series):
        level = max(level, 1)
    if cap:
        level = max(level, cap)
    return ("strong", "medium", "weak")[level]


def related(pool):
    """Every pair of series that shares a run of ≥5 values, exactly or shifted by one constant.

    A copied run and a constantly offset run have the same first differences, so one k-gram index over
    differences finds both in linear time, wherever they sit and whatever the two lengths are.
    """
    index, k = defaultdict(list), 4
    for i, s in enumerate(pool):
        d, long = s.diffs, len(s.vals) > 500
        for p in range(len(d) - k + 1):
            w = d[p:p + k]
            h = hash(w)
            if (long and h % 8) or len(set(w)) < 3:
                continue
            index[h].append((i, p))
    windows = sum(len(v) for v in index.values()) or 1
    corr, seen, best = 2 * math.log2(windows), set(), {}
    for hits in index.values():
        if not 2 <= len(hits) <= 60:
            continue
        for x in range(len(hits)):
            for y in range(x + 1, len(hits)):
                (i, p), (j, q) = hits[x], hits[y]
                if (i, j, p - q) in seen or (i == j and abs(p - q) <= k):
                    continue
                seen.add((i, j, p - q))
                a, b = pool[i], pool[j]
                if a.diffs[p:p + k] != b.diffs[q:q + k] or (a.axis != b.axis and a.sheet is b.sheet):
                    continue
                r = aligned(a, b, p, q, k, corr)
                if r and r[1] >= 20 and r[1] > best.get((i, j), (0, 0))[1]:
                    best[(i, j)] = r
    return best


def aligned(a, b, p, q, k, corr):
    """Score one diagonal: the longest exact run, or the whole overlap when a few rows were edited."""
    info = min(a.info, b.info)
    if info < 2:                                             # flags, small counts: agreement means nothing
        return None
    delta, s, e = round(b.vals[q] - a.vals[p], 9), p, p + k + 1
    off = q - p
    while s > 0 and s + off > 0 and round(b.vals[s - 1 + off] - a.vals[s - 1], 9) == delta:
        s -= 1
    while e < len(a.vals) and e + off < len(b.vals) and round(b.vals[e + off] - a.vals[e], 9) == delta:
        e += 1
    n = e - s
    long = _local(a, b, p, off, k, corr)
    if long and long[3] - long[2] >= 1.5 * n:
        return long
    kind = "constant_offset" if delta else "shared_run"
    text = "连续 %d 行差值恒为 %g" % (n, delta) if delta else "连续 %d 个值相同" % n
    best = (kind, (len(set(a.vals[s:e])) - 1) * info - corr, s, e, off, text)
    if a is b:
        return best
    lo, hi = max(0, -off), min(len(a.vals), len(b.vals) - off)
    m = hi - lo
    if n < m <= 20_000 and m >= 8 and m >= 0.8 * min(len(a.vals), len(b.vals)):
        hit = sum(round(b.vals[i + off] - a.vals[i], 9) == delta for i in range(lo, hi))
        bits = tail_bits(m, hit, 2 ** -info) - corr
        if hit >= 0.7 * m and bits > best[1]:
            text = "%d/%d 行差值恒为 %g" % (hit, m, delta) if delta else "%d/%d 行完全相同，仅 %d 行不同" % (hit, m, m - hit)
            best = (kind if delta else "near_copy", bits, lo, hi, off, text)
    return best


def _local(a, b, p, off, k, corr):
    """Grow a seed along its diagonal, letting a few rows disagree (rounding after a shift, small edits)."""
    x, y = a.diffs, b.diffs
    rate = min(0.5, 2 ** -min(a.info, b.info))
    if rate >= 0.5 or min(len(x), len(y)) < 30:
        return None
    win, lose = math.log2(0.8 / rate), math.log2(0.2 / (1 - rate))
    unit = 1.01 * 10 ** -max(a.dec, b.dec)

    def grow(i, step):
        best = score = 0.0
        at = i
        while 0 <= i < len(x) and 0 <= i + off < len(y):
            gap = abs(x[i] - y[i + off])
            score += win if gap < 1e-9 else lose
            if score > best:
                best, at = score, i + step
            if best - score > 25:
                break
            i += step
        return best, at
    right, e = grow(p, 1)
    left, s = grow(p - 1, -1)
    s, n = s + 1, e - (s + 1)
    if n < 30 or (a is b and n > abs(off)):                 # a block may not overlap its own copy
        return None
    gaps = sorted(round(b.vals[i + off] - a.vals[i], 9) for i in range(s, e + 1))
    delta = gaps[len(gaps) // 2]
    same, near = sum(x[i] == y[i + off] for i in range(s, e)), sum(abs(g - delta) <= unit for g in gaps)
    if near < 0.8 * len(gaps) or len(set(x[s:e])) < 6:
        return None
    text = "%d 行整段复用%s（%d/%d 行差值在末位误差内，逐行变化量 %d/%d 相同）" % (n + 1, "，整体平移 %g" % delta if abs(delta) > unit else "", near, n + 1, same, n)
    return ("constant_offset" if abs(delta) > unit else "near_copy", left + right - corr, s, e + 1, off, text)


def tail_bits(n, k, p):
    """Bits against k of n rows agreeing by chance."""
    if k == n:
        return -n * math.log2(p) if 0 < p < 1 else 0
    return -(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)) / math.log(2) - k * math.log2(p) if 0 < p < 1 else 0


def transforms(a, b, corr):
    """Shared decimals or a fixed ratio between two columns that sit side by side."""
    lo, hi = max(a.start, b.start), min(a.start + len(a.vals), b.start + len(b.vals))
    n = hi - lo
    if n < 6 or n < 0.8 * max(len(a.vals), len(b.vals)) or min(a.info, b.info) <= 0.5:
        return None
    x, y = a.vals[lo - a.start:hi - a.start], b.vals[lo - b.start:hi - b.start]
    cut = range(0, n, max(1, n // 60))                       # a sample rejects almost every pair cheaply
    dec = max(a.dec, b.dec)

    def frac(i):
        d = abs(x[i] - y[i])
        return d > 0.5 and abs(d - round(d)) < 1e-9 and x[i] != int(x[i])
    if dec >= 2 and sum(map(frac, cut)) >= 0.7 * len(cut):
        k = sum(map(frac, range(n)))
        if k >= 0.8 * n and len({round(u % 1, 9) for u in x}) >= 5:
            info = min(3.32 * min(dec, 6), a.info, b.info)
            return ("shared_decimals", tail_bits(n, k, 2 ** -info) - corr, lo - a.start, hi - a.start, a.start - b.start,
                    "%d/%d 行小数部分相同、整数部分不同" % (k, n))
    sx = sum(x)
    if not sx or min(map(abs, x)) == 0:
        return None
    r = sum(y) / sx
    tol = 0.5 * 10 ** -b.dec + abs(r) * 0.5 * 10 ** -a.dec
    if r and abs(r - 1) > 1e-9 and all(abs(y[i] - r * x[i]) <= tol for i in cut) and all(abs(v - r * u) <= tol for u, v in zip(x, y)):
        spread = max(y) - min(y)
        per = min(0.999, max(2 * tol / spread if spread else 1, 2 ** -min(a.info, b.info)))
        return ("constant_ratio", -(n - 1) * math.log2(per) - corr, lo - a.start, hi - a.start, a.start - b.start, "%d/%d 行比值恒为 %.6g" % (n, n, r))
    return _affine(a, b, x, y, lo, hi, corr)


def _affine(a, b, x, y, lo, hi, corr):
    """y = k·x + c to the printed digit, for curves rough enough that the match cannot come from smoothness."""
    n = len(x)
    if n < 12:
        return None
    order = sorted(range(n), key=x.__getitem__)
    i, j = order[n // 20], order[-1 - n // 20]                # two well separated rows fix the line; the rest must follow
    if x[i] == x[j]:
        return None
    k = (y[j] - y[i]) / (x[j] - x[i])
    if abs(k) < 1e-9 or abs(k - 1) < 1e-9:
        return None
    tol = 0.5 * 10 ** -b.dec + abs(k) * 0.5 * 10 ** -a.dec
    c = y[i] - k * x[i]
    slack = 4 * tol                                           # the two anchors carry rounding error of their own
    fit = [t for t in range(n) if abs(y[t] - k * x[t] - c) <= slack]
    if len(fit) < 0.95 * n:
        return None
    mx, my = sum(x[t] for t in fit) / len(fit), sum(y[t] for t in fit) / len(fit)
    k = sum((x[t] - mx) * (y[t] - my) for t in fit) / sum((x[t] - mx) ** 2 for t in fit)
    c = my - k * mx
    hit = sum(abs(y[t] - k * x[t] - c) <= 1.2 * tol for t in range(n))
    bend = [y[t - 1] - 2 * y[t] + y[t + 1] for t in range(1, n - 1)]
    rough = sorted(map(abs, bend))[len(bend) // 2]            # typical bend: zero for a line, large for measured data
    if hit < 0.95 * n or rough < 3 * tol or abs(c) <= 5 * tol:
        return None
    bits = tail_bits(n, hit, min(0.9, 2.4 * tol / (2.5 * rough))) - corr
    return ("affine", bits, lo - a.start, hi - a.start, a.start - b.start, "%d/%d 行满足 B = %.6g × A %+.4g" % (hit, n, k, c))


def _ranks(v):
    order, out = sorted(range(len(v)), key=v.__getitem__), [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2
        i = j + 1
    return out


def _pearson(x, y):
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    d = math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))
    return sxy / d if d else 0.0


def coupled(pool, done):
    """Replicates of separate groups should not rise and fall together row by row.

    Only meaningful in figure source data (one column per group). In a samples × features table rows do
    share an identity, so series without a figure panel label are left alone.
    """
    ids = [i for i, s in enumerate(pool) if s.panel and s.axis == "col" and len(s.vals) >= 20
           and s.vals != sorted(s.vals) and s.vals != sorted(s.vals, reverse=True)][:MAX_PAIR_SERIES]
    rank = {i: _ranks(pool[i].diffs) for i in ids}
    out, n_pairs = {}, max(1, len(ids) * (len(ids) - 1) // 2)
    for x in range(len(ids)):
        for y in range(x + 1, len(ids)):
            i, j = ids[x], ids[y]
            n = min(len(rank[i]), len(rank[j]))
            if (i, j) in done or n < 0.8 * max(len(rank[i]), len(rank[j])):
                continue
            if _pearson(rank[i][:15], rank[j][:15]) < 0.4:           # cheap reject
                continue
            r = _pearson(rank[i][:n], rank[j][:n])
            if r >= 0.7:
                # differencing halves the effective sample size, hence n/2
                bits = -math.log2(max(1e-300, math.erfc(math.atanh(min(r, 0.999999)) * math.sqrt(n / 2) / math.sqrt(2)))) - math.log2(n_pairs)
                if bits >= 20:
                    out[(i, j)] = ("row_coupling", bits, 0, n + 1, 0, "%d 行中起伏同步，差分秩相关 %.2f" % (n + 1, r))
    return out


KIND = {
    "reuse": ("多组“独立”数据来自同一串数", "独立测量不可能整段逐位相同，也不可能每一行都恰好相差同一个常数；这是外部质疑者最先抓的模式"),
    "row_coupling": ("多组“独立”重复逐行同步起伏", "不同组的细胞/视野/动物没有配对关系，行与行不应一起高、一起低"),
    "shared_decimals": ("两组数据小数部分逐行相同、整数部分不同", "常被解读为只改了整数位"),
    "constant_ratio": ("两组数据逐行成固定比例", "若二者声称独立测量，固定比例无法自然出现"),
    "affine": ("两组数据只差缩放和平移", "若二者声称独立测量，连逐行波动都一致就需要解释"),
}
BENIGN = ["同一对照组/同一样本在多处复用（图注是否写明？）", "同一数据的重绘或合并表", "单位换算、归一化、背景扣除等公式派生列",
          "技术重复或同一读数重复导出", "整理源数据时粘贴错列（真实数据仍在原始记录里）"]


def _group(pairs, pool):
    """Connected components of related series, so one copied panel is one finding."""
    parent = {}

    def root(i):
        parent.setdefault(i, i)
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, j in pairs:
        parent[root(i)] = root(j)
    comp = defaultdict(list)
    for p in pairs:
        comp[root(p[0])].append(p)
    merged = defaultdict(list)                       # same panels, several genes: still one question
    for ps in comp.values():
        panels = tuple(sorted({pool[i].panel for p in ps for i in p}))
        merged[panels if all(panels) and len(panels) > 1 else ("", min(ps))].extend(ps)
    return merged.values()


def check(sheets, extra_seeds=(), log=None):
    """Return (findings, notes) for a list of Sheets taken from one project."""
    out, notes, pool, formula_n = [], [], [], 0
    for sh in sheets:
        for s in extract(sh):
            if s.formula:
                formula_n += 1
            elif s.grid > 0 and not s.is_axis():
                pool.append(s)
    if formula_n:
        notes.append("%d 列由表内公式生成，已按派生列排除" % formula_n)
    hits = defaultdict(dict)

    def record(i, j, r):
        kind, bits, s, e, off, text = r
        a, b = pool[i], pool[j]
        ex = "；".join("%g→%g" % (a.vals[x], b.vals[x + off]) for x in range(s, min(e, s + 4)))
        exact = kind in ("shared_run", "near_copy", "constant_offset")
        kind = "reuse" if exact or kind == "row_coupling" else kind
        hits[kind][(i, j)] = (bits, a.where(s, e), b.where(s + off, e + off), "%s（例：%s）" % (text, ex), exact, ordinary(a, b, off + b.start - a.start))
    done = related(pool)
    for (i, j), r in done.items():
        record(i, j, r)
    beside = defaultdict(list)
    for i, s in enumerate(pool):
        beside[(id(s.sheet), s.axis)].append(i)
    n_pairs = sum(len(v) * (len(v) - 1) // 2 for v in beside.values())
    for ids in beside.values():
        if len(ids) > MAX_PAIR_SERIES:
            notes.append("%s 有 %d 列，比例/小数检查只覆盖前 %d 列" % (pool[ids[0]].sheet.label(), len(ids), MAX_PAIR_SERIES))
            ids = ids[:MAX_PAIR_SERIES]
        for x in range(len(ids)):
            for y in range(x + 1, len(ids)):
                if (ids[x], ids[y]) not in done:
                    r = transforms(pool[ids[x]], pool[ids[y]], math.log2(max(2, n_pairs)))
                    if r and r[1] >= 20:
                        record(ids[x], ids[y], r)
                        done[(ids[x], ids[y])] = r
    for (i, j), r in coupled(pool, done).items():
        record(i, j, r)
    for family, pairs in hits.items():
        for comp in _group(pairs, pool):
            kind = "row_coupling" if family == "reuse" and not any(pairs[p][4] for p in comp) else family
            comp = sorted(comp, key=lambda p: (not pairs[p][4], -pairs[p][0]))   # exact relations first
            top = comp[0]
            members = sorted({i for p in comp for i in p})
            where = [pool[i].where() for i in members]
            cap = {"constant_ratio": 1, "row_coupling": 1, "affine": 1}.get(kind)
            cap = max(cap or 0, min(pairs[p][5] for p in comp)) or None
            if kind in ("constant_ratio", "affine") and any(DERIVED.search(pool[i].heads[-1]) for i in members if pool[i].heads):
                cap = 2                                      # the header already says it is derived
            title, why = KIND[kind]
            obs = ["%s ↔ %s：%s" % (pairs[p][1], pairs[p][2], pairs[p][3]) for p in comp]
            if kind == "row_coupling":
                benign = ["行有共同身份（同一样本/同一时间点的多个指标）", "数据按同一规则排过序", "配对设计"]
            else:
                benign = BENIGN
            panels = sorted({pool[i].panel for i in members} - {""})
            out.append(finding("data", kind, title + ("（%s）" % "、".join(panels[:12]) if panels else ""), where, obs, why, benign,
                               "回到原始仪器导出或实验记录，逐组核对这些单元格；若确属同一数据，图注必须写明",
                               grade(pairs[top][0], *(pool[i] for i in top), cap=cap),
                               key="|".join(sorted({"%s:%s:%s" % (pool[i].sheet.label(), pool[i].cells(), kind) for i in members})[:1]), bits=pairs[top][0]))
    out += interpolated(pool)
    out += row_copies(sheets)
    out += fingerprints(pool, extra_seeds, notes)
    return out, notes


def interpolated(pool):
    """Rows filled in on straight lines between every k-th row: k - 1 of k rows equal the mean of their neighbours, the knots do not."""
    by_sheet = defaultdict(list)
    for s in pool:
        v, n, block = s.vals, len(s.vals), 60
        if s.axis != "col" or n < 2 * block or s.dec < 1:
            continue
        tol = 1.01 * 10 ** -s.dec                            # knots and filled rows are rounded separately
        flat = [abs(v[i - 1] - 2 * v[i] + v[i + 1]) / 2 <= tol for i in range(1, n - 1)]
        runs, bits = [], 0.0
        for lo in range(0, n - block + 1, block):
            hi = lo + block if n - lo >= 2 * block else n
            idx = range(max(lo, 1), min(hi, n - 1))
            best = None
            for k in range(2, 7):
                for p in range(k):
                    knots, rest = [flat[i - 1] for i in idx if i % k == p], [flat[i - 1] for i in idx if i % k != p]
                    on, off = sum(rest) / len(rest), sum(knots) / len(knots)
                    if on >= 0.9 and off <= 0.5 and (best is None or on - off > best[0]):
                        best = (on - off, k, p, tail_bits(len(rest), sum(rest), max(0.05, min(0.9, (sum(flat[i - 1] for i in idx) - sum(rest) + 1) / (len(knots) + 1)))))
            if not best:
                continue
            bits += best[3]
            if runs and runs[-1][1] == lo and runs[-1][2:] == [best[1], best[2]]:
                runs[-1][1] = hi
            else:
                runs.append([lo, hi, best[1], best[2]])
        rows = sum(b - a for a, b, *_ in runs)
        bits -= math.log2(max(2, len(pool)) * n)
        if rows >= 2 * block and bits >= 32:
            by_sheet[s.sheet.label()].append((bits, s, runs, rows))
    out = []
    for label, found in by_sheet.items():
        obs = []
        for _, s, runs, rows in found:
            spans = "、".join("%d–%d" % (s.start + a + 1, s.start + b) for a, b, *_ in runs[:6]) + (" 等" if len(runs) > 6 else "")
            obs.append("%s：约 %d 行符合每 %s 行一个原始点、中间按直线补齐（工作表第 %s 行）" % (
                s.where(), rows, "/".join(map(str, sorted({k for _, _, k, _ in runs}))), spans))
        bits, rows = max(f[0] for f in found), max(f[3] for f in found)
        out.append(finding("data", "interpolated", "部分行像是由相邻行插值得到", [f[1].where() for f in found], obs,
                           "若每一行都写成独立测量，读者会问哪些点是测的、哪些是补的，真实测量次数是多少",
                           ["仪器或软件隔点记录，导出时自动补点", "作图前做过插值或重采样（方法部分是否写明？）"],
                           "回到仪器原始导出，核对真实记录条数和时间戳；做过插值就在图注和方法里写明",
                           "strong" if bits >= 60 and rows >= 200 else "medium", key=label + "interp", bits=bits))
    return out


TAIL = re.compile(r"(?<![\w.])([-−–]?\d{1,4}\.(\d{9,17}))(?![\w.])")


def decimal_tails(pages, label):
    """Different long decimals ending in the same digits: x and x + 1 printed to 14 places share a tail."""
    groups = defaultdict(dict)
    for pno, text in enumerate(pages, 1):
        for m in TAIL.finditer(text):
            digits = m.group(2)[-8:]
            if len(set(digits)) >= 4 and not re.search(r"0{5}|9{5}", digits):      # not floating-point residue
                groups[digits].setdefault(m.group(1).replace("−", "-").replace("–", "-"), pno)
    hits = {d: v for d, v in groups.items() if len(v) > 1}
    if not hits:
        return []
    obs = ["第 %s 页：%s，末 8 位相同，相差 %g" % ("/".join(map(str, sorted(set(v.values())))), "、".join(v), round(max(map(float, v)) - min(map(float, v)), 9)) for v in hits.values()]
    return [finding("data", "decimal_tail", "不同条目的长小数尾数相同", sorted({"%s›p%d" % (label, p) for v in hits.values() for p in v.values()}), obs,
                    "独立计算的结果很难在小数点后十几位还一致，读者会怀疑其中一个由另一个加减得来",
                    ["同一数值换了参考电位或零点", "其中一列由另一列加常数得到（是否写明？）"],
                    "找到每个条目的原始计算输出，逐个核对", "strong" if len(hits) > 1 else "medium", key=label + "tail", bits=20.0 * len(hits))]


def row_copies(sheets):
    out = []
    for sh in sheets:
        index, numeric = defaultdict(list), 0
        for r, row in enumerate(sh.rows):
            v = [float(c) for c in row if tables.is_num(c)]
            frac = {x for x in v if x != int(x)}
            if len(v) >= 4:
                numeric += 1
            if len(frac) >= 3 and len(set(v)) >= 4:
                index[tuple(v)].append(r)
        dup = {k: v for k, v in index.items() if len(v) > 1}
        if not dup:
            continue
        rows = sorted(x + 1 for v in dup.values() for x in v)
        bulk = len(rows) > 0.05 * numeric and numeric > 200
        bits = sum((len(v) - 1) * (sum(tables.decimals_of(x) for x in set(k)) * 3.3 - 2 * math.log2(max(2, numeric))) for k, v in dup.items())
        if bits < 20:
            continue
        out.append(finding("data", "row_copy", "整行数值被重复到另一样本", "%s 第 %s 行" % (sh.label(), ", ".join(map(str, rows))),
                           ["第 %s 行相同：%s" % ("/".join(str(x + 1) for x in v), ", ".join("%g" % x for x in k[:6])) for k, v in dup.items()],
                           "不同样本的多个连续指标不应全部逐位相同", ["同一受试者的重复记录", "组学/模型批量输出中本就相同的行", "合并数据表时重复追加"],
                           "用样本编号回查原始记录；若是重复录入，去重后重跑统计", "weak" if bulk else "strong" if bits >= 60 else "medium", key=sh.label() + "row"))
    return out


def fingerprints(pool, extra_seeds, notes):
    cand = [s for s in pool if len(s.vals) >= 8 and s.dec > 0]
    if not cand:
        return []
    blocks = defaultdict(list)
    for s in cand:
        if s.axis == "col":
            blocks[(id(s.sheet), s.start, len(s.vals))].append(s)
    jobs = [([s], s.vals, s.dec) for s in cand]
    for b in blocks.values():                                # size=(n, k) fills a matrix row by row
        for w in {len(b), *range(2, min(6, len(b)))} if 2 <= len(b) <= 12 else ():
            for i in range(0, len(b) - w + 1):
                if all(b[i + k].line == b[i].line + k for k in range(w)):
                    jobs.append((b[i:i + w], [v for row in zip(*(s.vals for s in b[i:i + w])) for v in row], max(s.dec for s in b[i:i + w])))
    out, idx, used = [], rng.index(tuple(sorted(extra_seeds))), set()
    idx.coarse = idx.skipped = 0
    for group, vals, dec in jobs:
        if any(id(s) in used for s in group):
            continue
        tries = [("", vals, dec)]
        if min(vals) > 0:                                    # log-normal data; propagate the rounding error
            d = int(math.floor(-math.log10(0.5 * 10 ** -dec / min(vals)) - 0.3010))
            if d >= 1:
                tries.append(("ln ", [math.log(v) for v in vals], d))
        for trans, v, d in tries:
            m = idx.best(v, d, len(jobs))
            if not m:
                continue
            used |= {id(s) for s in group}
            n, whole = m["b"] - m["a"], len(group) == 1
            out.append(finding("data", "rng_fingerprint", "数值可由固定随机种子逐位重放", group[0].where(m["a"], m["b"]) if whole else [s.where() for s in group],
                               ["%s%s%s，从第 %d 个随机数起，×%.6g + %.6g%s，%d 个值全部吻合" % ("按行读取，" if not whole else "", trans, m["call"], m["offset"] + 1, m["scale"], m["shift"],
                                                                         "，并在 %s 处截断" % "、".join("%g" % c for c in m["capped"]) if m.get("capped") else "", n),
                                "重放：%s；文件：%s" % (", ".join("%g" % x for x in m["replayed"]), ", ".join("%g" % x for x in v[m["a"]:m["a"] + 6]))],
                               "2026 年 12 月起已有团队用这一方法批量扫描公开论文。若此列在文中是实测数据，这是最严重的一类发现",
                               ["模拟数据，且正文已写明", "作图用的抖动（jitter）坐标", "占位数据忘记替换成真实数据"],
                               "在项目代码里搜这个种子，找到生成语句；真实数据存在就替换并重跑，确为模拟就在图注写明",
                               "strong", key=group[0].sheet.label() + group[0].cells() + "rng", bits=m["bits"]))
            break
    notes.append("RNG 指纹：%d 列 × %d 个种子位点（%d 种生成器）%s" % (len(cand), idx.size, len(rng.GENERATORS), "；另有 %d 次粗精度检索因数量过多未做" % idx.skipped if idx.skipped else ""))
    return out
