"""What is here, which field it looks like, and how deep the audit can go."""
import re
from collections import defaultdict
from pathlib import Path

from . import tables
from .code import CODE
from .core import rel, walk
from .images import IMG

FIELDS = {
    "cs-ai": r"neural network|deep learning|transformer|large language model|\bLLMs?\b|benchmark|ablation|baseline|fine-?tun\w+|\bSOTA\b|state-of-the-art|ImageNet|\bGPU\b|dataset split|test set|attention|深度学习|神经网络|大模型|消融|基线",
    "biomed-wetlab": r"western blot|immunofluorescence|knock(?:down|out)|qPCR|transfect\w+|cell lines?|antibod\w+|\bmice\b|immunoblot|flow cytometry|plasmid|H&E|immunohistochem\w+|\bsiRNA\b|\bshRNA\b|细胞系|小鼠|抗体|免疫印迹|转染",
    "clinical": r"randomi[sz]ed|placebo|\bpatients?\b|cohort|hazard ratio|odds ratio|informed consent|ethics committee|\bIRB\b|clinical trial|confidence interval|intention-to-treat|患者|随机对照|队列|伦理|置信区间",
    "chem-materials": r"\bXRD\b|\bNMR\b|\bXPS\b|\bSEM\b|\bTEM\b|synthesi[sz]ed|catalyst|nanoparticles?|electrolyte|\bBET\b|Raman|FTIR|perovskite|turnover frequency|yield \(%\)|催化|纳米|电解|晶体|合成",
    "omics-bioinfo": r"RNA-?seq|single-cell|differential(?:ly)? expressed|\bGWAS\b|\bGSEA\b|\bTCGA\b|\bGEO\b|gene ontology|\bKEGG\b|read alignment|\bFDR\b|metagenom\w+|proteom\w+|转录组|单细胞|差异表达|富集分析",
    "social-econ": r"questionnaire|Likert|participants|regression discontinuity|instrumental variable|difference-in-differences|robust standard errors|Cronbach|fixed effects|survey respondents|问卷|双重差分|工具变量|稳健标准误|信度",
    "physics-eng": r"finite element|Reynolds|simulation parameters|superconduct\w+|signal-to-noise|uncertainty budget|calibration|\bCFD\b|Hamiltonian|resistivity|sensor|controller|有限元|仿真|标定|控制器|传感器",
    "math-theory": r"\btheorem\b|\blemma\b|\bproof\b|corollary|proposition|we prove|convergence rate|upper bound|定理|引理|证明|推论",
}


def classify(text):
    score = {}
    for k, pat in FIELDS.items():
        hits = re.findall(pat, text, re.I)
        kinds = {h.lower() for h in hits}
        score[k] = (len(kinds) * 3 + min(len(hits), 40) * 0.25, len(kinds), sorted(kinds)[:6])
    rank = sorted(score.items(), key=lambda kv: -kv[1][0])
    return [{"field": k, "score": round(s, 1), "seen": seen} for k, (s, n, seen) in rank if n >= 2][:4]


def review_prompts(fields):
    root = Path(__file__).resolve().parents[2] / "references" / "fields"
    for field in fields:
        guide = (root / (field + ".md")).read_text(encoding="utf-8")
        for line in guide.splitlines():
            if line.startswith("> "):
                yield "人工复核（%s）%s" % (field, line[2:])
                break


def is_paper(path, text):
    if re.match(r"(?i)(readme|license|changelog|contributing|requirements)", path.name):
        return False
    if path.suffix.lower() == ".tex":
        return "\\documentclass" in text
    return path.stem.lower() in {"paper", "manuscript", "main", "稿件", "论文"} or len(text) > 1500 and len(re.findall(r"(?i)\b(abstract|introduction|methods?|results|discussion|conclusions?|references)\b|摘要|引言|方法|结果|讨论|结论|参考文献", text)) >= 3


def survey(target, paper=None, files=None, public=None):
    """Classify every file. `papers` holds (path, text, tables)."""
    groups, papers, problems = defaultdict(list), [], []
    chosen = {p.resolve() for p in paper} if paper else {Path(target).resolve()} if Path(target).is_file() else None
    files = list(walk(target)) if files is None else files
    allowed = {Path(p) for p in public} if public is not None else {p.resolve() for p in files}
    if chosen and chosen - allowed:
        raise ValueError("指定稿件不在输入清单内")
    for f in files:
        ext = f.suffix.lower()
        kind = "code" if ext in CODE else "image" if ext in IMG else "table" if ext in tables.SHEET_EXT else "bib" if ext == ".bib" else \
            "log" if ext in (".log", ".json", ".jsonl", ".out") else "doc" if ext in tables.TEXT_EXT else "other"
        if kind == "doc" and f.resolve() in allowed and (chosen is None or f.resolve() in chosen):
            try:
                text, tabs = tables.read_document(f, allowed, problems)
            except Exception as e:
                problems.append("%s：%s" % (rel(f, target), str(e)[:120]))
                text, tabs = "", []
                if ext == ".pdf":
                    kind = "paper"
            if text.strip() and (chosen or is_paper(f, text)):
                kind = "paper"
                papers.append((f, text, tabs))
            elif chosen or ext == ".pdf":
                problems.append("%s：没有可读正文或未识别为稿件" % rel(f, target))
        groups[kind].append(f)
    level = "L3 数据及代码或日志" if groups["table"] and (groups["code"] or groups["log"]) else "L2 论文工程" if groups["code"] or groups["table"] or groups["log"] else "L1 仅稿件"
    return dict(groups), papers, problems, level, classify("\n".join(t for _, t, _ in papers))
