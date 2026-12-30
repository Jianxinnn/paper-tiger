"""Compare explicit manuscript settings against literals. Never import the project."""
import ast
import re
from collections import defaultdict

from . import tables
from .core import finding, rel

NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?"
SEP = r"\s*(?:of|was|is|set to|为|设为|=|:|：)?\s*"
PAPER = {
    "lr": r"(?:learning[ _-]rate|学习率|\blr\b)" + SEP + "(" + NUMBER + ")",
    "batch_size": r"(?:batch[ _-]size|批大小|批量大小)" + SEP + r"(\d+)",
    "epochs": r"(\d+)\s*(?:epochs?\b|轮训练)",
    "folds": r"(\d+)\s*[- ]?\s*(?:fold\s+(?:cross[- ]validation|CV)\b|折交叉验证)",
    "f1": r"\b(macro|micro|weighted)[- ]?(?:averaged?[- ]?)?F[- ]?1\b",
}
PARAMS = {"lr": "lr", "learning_rate": "lr", "batch_size": "batch_size", "epochs": "epochs",
          "num_epochs": "epochs", "n_splits": "folds", "num_folds": "folds"}
CONFIG = re.compile(r"""(?:^|[{,])\s*["']?(\w+)["']?\s*[:=]\s*(""" + NUMBER + r")(?=\s*(?:[,}#]|$))", re.I)


def python_settings(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                yield getattr(target, "id", ""), node.value
        elif isinstance(node, ast.Call):
            func = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
            for kw in node.keywords:
                yield "f1" if func == "f1_score" and kw.arg == "average" else kw.arg, kw.value


def check(papers, files, root, settings, gaps):
    claimed = defaultdict(dict)
    for path, text, _ in papers:
        for i, line in enumerate(text.splitlines(), 1):
            for key, pattern in PAPER.items():
                for m in re.finditer(pattern, line, re.I):
                    if key == "lr" and re.match(r"\s*(?:[×^]|x\s*10|\\times)", line[m.end():]):
                        continue
                    val = m[1].lower() if key == "f1" else float(m[1])
                    claimed[key].setdefault(val, []).append("%s:%d" % (rel(path, root), i))
    if not claimed:
        return [], []
    for f in files:
        if f.suffix.lower() not in (".json", ".yml", ".yaml", ".toml") or f.stat().st_size > 2 << 20:
            continue
        for i, line in enumerate(tables.read_text_file(f).splitlines(), 1):
            for m in CONFIG.finditer(line):
                key = PARAMS.get(m[1].lower())
                if key in claimed:
                    settings[key].setdefault(float(m[2]), []).append("%s:%d" % (rel(f, root), i))
    out, compared = [], []

    def brief(mapping):
        return "、".join("%s（%s）" % (val, locs[0]) for val, locs in list(mapping.items())[:4])

    for key, values in claimed.items():
        actual = settings[key]
        if len(values) > 1 or len(actual) > 1:
            parts = ["文稿：" + brief(values)]
            if actual:
                parts.append("静态设置：" + brief(actual))
            gaps.append("方法 %s 有多个值（%s），按模型和运行编号分别核对" % (key, "；".join(parts)))
        elif not actual:
            gaps.append("方法 %s 未定位到静态设置（文稿：%s），查运行日志或启动参数" % (key, brief(values)))
        else:
            compared.append(key)
            (v, paper), (w, code) = next(iter(values.items())), next(iter(actual.items()))
            if v != w:
                # Older runs keyed the finding by the last location on each side.
                out.append(finding("code", "method_" + key, "文稿与实现的 %s 设置不同" % key,
                                   list(dict.fromkeys(paper + code)), "文稿 %s，静态设置 %s" % (v, w),
                                   "同一运行若采用此设置，描述或指标口径可能有误",
                                   ["命令行或调度器覆盖默认值", "不同阶段、模型或基线"],
                                   "查最终调用参数、配置快照与运行编号，核对生成表格的实际路径",
                                   key=paper[-1] + "|" + code[-1]))
    return out, compared
