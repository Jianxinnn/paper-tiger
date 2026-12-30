"""Align revisions and flag changes in numbers or claim wording."""
import difflib
import re

NUM = re.compile(r"[-−]?\d+(?:\.\d+)?%?")


TERMS = re.compile(
    r"\b(?:associated with|correlated with|causes?|caused|leads? to|may|suggests?|proves?|all|some|only|"
    r"not|no|never|increased|decreased|significant(?:ly)?|equivalent|non[- ]?inferior|primary|secondary|"
    r"exploratory|confirmatory|mean|best|median)\b|"
    r"相关|因果关系|导致|提示|可能|证明|所有|任意|存在|仅|未|不|无|显著|上升|下降|等效|非劣|主要终点|次要终点|探索性|均值|最佳", re.I)


def sentences(text):
    text = re.sub(r"\s+", " ", re.sub(r"\\(?:cite\w*|ref|label)\{[^}]*\}", "", text))
    return [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+|\\\\|(?<=[。！？])", text) if s.strip() and (len(s.strip()) > 15 or NUM.search(s) or TERMS.search(s))]


def compare(old, new):
    a, b, out = sentences(old), sentences(new), []
    shape = lambda s: re.sub(r"\s+", " ", TERMS.sub("@", NUM.sub("#", s))).strip()
    words = lambda s: [t.lower() for t in TERMS.findall(s)]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        left = list(b[j1:j2])
        for s in a[i1:i2]:
            m = max(left, key=lambda x: difflib.SequenceMatcher(None, shape(s), shape(x)).ratio(), default=None)
            if m and difflib.SequenceMatcher(None, shape(s), shape(m)).ratio() > 0.75:
                left.remove(m)
                x, y = NUM.findall(s), NUM.findall(m)
                changes = words(s) != words(m)
                if x != y or changes:
                    ch = [("%s→%s" % t) for t in zip(x, y) if t[0] != t[1]] if len(x) == len(y) else ["%s ⇒ %s" % (" ".join(x), " ".join(y))]
                    if changes:
                        ch.append("主张措辞变化")
                    out.append({"changed": ch, "old": s[:300], "new": m[:300],
                                "words_same": NUM.sub("#", s) == NUM.sub("#", m)})
            elif NUM.search(s):
                out.append({"changed": ["删除"], "old": s[:300], "new": "", "words_same": False})
        out += [{"changed": ["新增"], "old": "", "new": s[:300], "words_same": False} for s in left if NUM.search(s)]
    return out
