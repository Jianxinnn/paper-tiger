"""Unweighted, single-event counts. Missing outcomes are unknown, not observed failures."""
import math
import re
from fractions import Fraction

from . import design, mathx
from .core import finding


def counts(events, total, missing):
    if not all(str(x).isdecimal() for x in (events, total, missing)):
        raise ValueError("计数必须是非负整数")
    k, n, m = map(int, (events, total, missing))
    if not 0 <= k <= n-m or m >= n:
        raise ValueError("须有 0 ≤ 事件数 ≤ 总数−缺失数，且至少一条已观测")
    return (Fraction(100*k, n-m), Fraction(100*k, n), Fraction(100*(k+m), n))


def describe(v):
    rate, low, high = counts(*v)
    k, n, m = map(int, v)
    return "%d/%d = %.8g%%，全体界 [%.8g%%, %.8g%%]" % (k, n-m, rate, low, high)


def compare(v):
    if len(v) == 3:
        return describe(v)
    if len(v) != 6:
        raise ValueError("rates 每组给 事件数 总数 缺失数，限一或两组")
    a, b = v[:3], v[3:]
    x, lo, hi = counts(*a)
    y, l, h = counts(*b)
    order = "稳定" if lo > h or hi < l else "可逆" if lo < h and hi > l else "可能并列"
    return "%s | %s | A−B %.8g 个百分点，界 [%.8g, %.8g]，排序%s" % (
        describe(a), describe(b), x-y, lo-h, hi-l, order)


def rounded(v):
    """Conservative intervals, including both half-unit ties. No distributional assumptions."""
    if len(v) not in (2, 3):
        raise ValueError("rounded 显示值 [显示分母] 阈值")
    def interval(s):
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", s):
            raise ValueError("显示值需保留原小数位")
        x, h = Fraction(s), Fraction(1, 2*10**mathx.decimals(s))
        return x-h, x+h
    lo, hi = interval(v[0])
    if len(v) == 3:
        bot, top = interval(v[1])
        if bot <= 0 <= top:
            raise ValueError("分母的舍入范围包含零，不能断言倍数")
        ratios = [x/y for x in (lo, hi) for y in (bot, top)]
        lo, hi = min(ratios), max(ratios)
    return "舍入范围 [%.10g, %.10g]，%s" % (lo, hi, "可能跨阈值" if lo <= Fraction(v[-1]) <= hi else "方向稳定")


def compute(op, values):
    if not values or not all(math.isfinite(float(x)) for x in values):
        raise ValueError("需要有限数值")
    if op == "rate" and len(values) == 3:
        return float(counts(*values)[0])
    if op in ("ratio", "gap") and len(values) == 4:
        a, b, c, d = map(Fraction, values)
        if b <= 0 or d <= 0 or (op == "ratio" and c == 0):
            raise ValueError("两组分母须为正，不能除以零")
        return float((a/b)/(c/d) if op == "ratio" else 100*(a/b-c/d))
    xs = list(map(float, values))
    if op in ("mean", "sum"):
        return math.fsum(xs) / (len(xs) if op == "mean" else 1)
    if op == "F" and len(xs) == 3 and xs[0] >= 0 and min(xs[1:]) > 0:
        return mathx.p_f(*xs)
    if op == "z" and len(xs) == 1:
        return mathx.p_z(xs[0])
    if len(xs) == 2:
        a, b = xs
        if op == "chi2" and a >= 0 and b > 0:
            return mathx.p_chi2(a, b)
        if op == "r" and abs(a) <= 1 and b > 0:
            return mathx.p_r(a, b)
        if op == "t" and b > 0:
            return mathx.p_t(a, b)
        if op == "f1" and min(xs) >= 0 and a+b > 0:
            return 2*a*b/(a+b)
        if op == "diff":
            return a-b
        if op == "product":
            return a*b
        if op == "divide" and b:
            return a/b
    raise ValueError("无效复算，核对方法、输入数量与分母")


def check(sheet):
    out, notes, gaps = [], [], []
    if not sheet.rows:
        return out, notes, gaps
    cols = design.header(sheet.rows[0])
    fields = ("n_events", "n_total", "n_missing")
    if not set(fields) <= cols.keys():
        return out, notes, gaps
    if {"weight", "person_time", "sample_weight", "weights", "权重"} & cols.keys():
        return [], [], [sheet.label() + "：含权重或人时，未按单次事件率核算"]
    for i, row in enumerate(sheet.rows[1:], 2):
        if not any(row):
            continue
        loc = "%s 第%d行" % (sheet.label(), i)
        v = [design.value(row, cols[k]) for k in fields]
        try:
            options = counts(*v)
        except ValueError:
            gaps.append(loc + "：计数缺失或不符合单次事件假设，核对重复事件与分母")
            continue
        text = describe(v)
        pct = design.value(row, cols.get("reported_pct")).rstrip("%")
        if pct and re.fullmatch(r"\d+(?:\.\d+)?", pct):
            labels = ("已观测", "缺失均无事件", "缺失均有事件")
            matches = [label for p, label in zip(options, labels) if abs(p-float(pct)) <= mathx.half(pct)]
            if not matches:
                out.append(finding("stats", "rate_basis", "报告比例未匹配已检验的分母口径", loc,
                    text + "，报告 %s%%" % pct, "按未加权单次事件复算，已考虑显示精度",
                    ["不同分析集、插补、加权或重复事件"], "核对事件定义和纳入清单，不凭敏感性情景判错"))
            else:
                text += "，可匹配 " + "/".join(matches)
        elif "reported_pct" in cols:
            gaps.append(loc + "：报告百分比不可读")
        notes.append(loc + " " + text)
    return out, notes, gaps


def verify_inputs(records):
    """Check numerical provenance, not the scientific interpretation of the operands."""
    quoted, computed = [], []
    for item in records:
        for x in re.findall(r"(?<![a-zA-Z0-9.])[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?", item.get("quote", "").replace("−", "-")):
            quoted.append(float(x))

    def grounded(tok):
        v = float(tok)
        if any(math.isclose(v, q, rel_tol=0.0, abs_tol=1e-9) for q in quoted):
            return True
        return any(math.isclose(v, c, rel_tol=1e-4, abs_tol=max(1e-9, mathx.half(tok))) for c in computed)

    scale_const = {"100", "1", "2"}
    for item in records:
        if "result" not in item:
            continue
        op, *args = item["ref"].split()
        if op == "recompute:rate" and args[-1] == "0":
            args.pop()
        allow_scale = op in ("recompute:product", "recompute:divide", "recompute:diff")
        seen_grounded = False
        for tok in args:
            if grounded(tok):
                seen_grounded = True
            elif not (allow_scale and tok in scale_const):
                raise ValueError("复算输入未见于回查摘录或此前复算结果：" + item["ref"])
        if not seen_grounded:
            raise ValueError("复算输入未见于回查摘录或此前复算结果：" + item["ref"])
        computed.append(item["result"])
    # A reproduced point estimate cannot itself substantiate a reported discrepancy.
    first = next(item["quote"] for item in records if "quote" in item)
    final = next(item for item in reversed(records) if "result" in item)
    if final["ref"].startswith("recompute:rate ") and not re.search(r"[<>≥≤]|超过|低于|至少|至多", first):
        printed = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*\\?%", first)
        if len(printed) == 1 and abs(float(printed[0])-final["result"]) <= mathx.half(printed[0]):
            raise ValueError("复算率与原文在显示精度内一致，不能据此确认差错")


# Review cues only. Printed percentages do not prove the underlying counts.
MULTIPLE = re.compile(r"\d+(?:\.\d+)?\s*(?:times\s+(?:that|as|more|less|higher|lower|greater)|[- ]?fold\b|倍|percentage points?|个百分点)", re.I)


def claims(text, src):
    cues = []
    for page, part in enumerate(text.split("\f"), 1):
        for m in MULTIPLE.finditer(part):
            if not re.match(r"\s*(?:cross[- ]validation|CV\b)", part[m.end():], re.I):
                cues.append("p.%d %s" % (page, m[0]))
    return [src + " 按未舍入量复核阈值和倍数：" + "、".join(cues)] if cues else []


def layout(text, src):
    """Read only aligned numeric tails after explicit N, missing count and final rate headings."""
    notes = []
    for page, part in enumerate(text.split("\f"), 1):
        missing = {"missing", "lost", "undetected", "n_missing", "缺失数", "失访数", "未检出数"}
        missing.update(re.findall(r"\b(\w+)\s*=\s*(?:missing|lost|undetected|unobserved) count\b", part.lower()))
        width = 0
        rows = []
        for line, raw in enumerate(part.splitlines(), 1):
            cells = re.split(r"\s{2,}", raw.strip().lower())
            if len(cells) >= 3 and "%" in cells[-1] and re.search(r"[a-z\u4e00-\u9fff]", cells[-1]):
                width = 0
                if re.search(r"weight|adjust|加权|校正", raw, re.I):
                    continue
                for i, name in enumerate(cells[:-2]):
                    if name in ("n", "total", "n_total", "总数") and cells[i+1] in missing:
                        width = len(cells)-i
                continue
            if not width:
                continue
            parts = raw.split()
            tail = parts[-width:]
            if len(tail) != width or not all(x.isdecimal() for x in tail[:2]) or not all(re.fullmatch(r"\d+(?:\.\d+)?%?", x) for x in tail[2:]):
                width = 0
                continue
            n, lost = map(int, tail[:2])
            pct = tail[-1].rstrip("%")
            if n <= lost or not 0 <= float(pct) <= 100:
                continue
            k = round(Fraction(pct)*(n-lost)/100)
            if n-lost < 100*10**mathx.decimals(pct) and abs(100*k/(n-lost)-float(pct)) <= mathx.half(pct):
                rows.append("L%d %d/%d 缺%d" % (line, k, n-lost, lost))
        if rows:
            notes.append("%s p.%d %s" % (src, page, "；".join(rows)))
    return ["末列按单次事件率反推候选 k/(n−缺失)，先核对原表、续行与分组，不得直接合计"] + notes if notes else []
