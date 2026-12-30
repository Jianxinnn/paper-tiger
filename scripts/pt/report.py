"""Short report first, full evidence second, in Markdown and a single-file HTML page."""
import html
import re

from .core import IMPACT, STATUS
from . import visuals

LANGS = ("zh", "en")
STAGES = {"combined": "混合检查", "public": "公开初查", "internal": "内部核验", "recheck": "公开复查"}
RANK = {"confirmed": 0, "disclosure": 1, "insufficient": 2, "candidate": 3, "cleared": 9}
IMP = {"core": 0, "supporting": 1, "peripheral": 2, None: 1, "none": 3}
STR = {"strong": 0, "medium": 1, "weak": 2}

I18N = {
    "zh": {
        "stages": STAGES,
        "route": {"public": ("先偷袭自己", "公开初查"), "internal": ("逐条守住", "内部核验"), "recheck": ("再偷袭一次", "改后复查")},
        "route_run": "第 %d 轮",
        "route_empty": "无有效覆盖",
        "route_todo": "未运行",
        "status": STATUS,
        "impact": IMPACT,
        "levels": {},
        "possible": lambda label: "可能" + label,
        "records": "%d 条记录",
        "title_short": "纸老虎报告 · 第 %d 轮",
        "title_full": "纸老虎完整明细 · 第 %d 轮",
        "html_title": "纸老虎报告",
        "html_h1": "纸老虎 PAPER TIGER · 第 %d 轮",
        "field_label": "学科标准：",
        "unspecified": "未指定",
        "sep": " ｜ ",
        "join": "、",
        "tag_sep": "｜",
        "html_tag_sep": " · ",
        "top_heading": "最值得处理的 %d 件事",
        "summary_heading": "总览",
        "more_full": "其余 %d 项见[完整明细](report_full.md)。",
        "delta_heading": "与上一轮相比",
        "changes": "按原始记录统计，本轮信号消失 %d（不等于解决） ｜ 仍在 %d ｜ 新增 %d",
        "gone_item": "未再检出：`%s` %s%s",
        "gone_last": "（上次：%s）",
        "rest_heading": "其余与已排除",
        "scope_heading": "检查范围",
        "scope_stage": "阶段：%s（作者报告含历史记录）",
        "unchecked_md": "⬜ 未检查：",
        "unchecked_html": "未检查 · ",
        "footer": "异常线索不等于学术不端。本报告只供作者自查，不能用来指控他人，也不能当作诚信证明。",
        "where": "位置",
        "observed": "现象",
        "why_md": "为什么会被质疑",
        "why_html": "为何可疑",
        "judgement": "判读",
        "refute_md": "已尝试的反证",
        "refute_html": "反证尝试",
        "evidence": "证据",
        "fix": "怎么修",
        "benign_md": "可能的正当解释",
        "benign_html": "正当解释",
        "next": "下一步",
        "next_default": "回查对应的原始记录",
        "stale": "需重核",
        "id": "编号",
        "expand_md": "展开其余 %d 条%s",
        "expand_html": "展开其余 %d 条",
        "sha": "（sha256 %s…）",
        "colon": "：",
        "semi": "；",
        "mood": {
            "core_conf": ("💥 一戳就破", "有确认错误动摇核心结论，先别投，先修。"),
            "stale": ("🔍 需重核", "历史问题或证据发生变化，未再检出不代表已解决。"),
            "no_lanes": ("⬜ 未完成检查", "没有可执行的检查，请补充可读材料并核对检查范围。"),
            "core_insuff": ("🔍 主结论待核实", "关键比较缺少充分证据，投稿前请先核实来源与适用范围。"),
            "todo": ("🔍 还没戳完", "有 %d 条线索尚未判读，现在下结论为时过早。"),
            "fixable": ("🩹 有折痕，能抚平", "请按影响核对主结论，改正或补充披露。"),
            "fog": ("🌫️ 看不透", "没有确认错误，但有些质疑目前拿不出证据回应。"),
            "limited": ("⬜ 覆盖有限", "已查范围内暂无待判读线索，仍有未检查项。"),
            "clean": ("🐯 本轮未发现未决线索", "仅限列出的检查范围，不能证明研究无误。"),
        },
    },
    "en": {
        "stages": {"combined": "Combined scan", "public": "Public review", "internal": "Internal verification", "recheck": "Revision recheck"},
        "route": {"public": ("Ambush yourself", "Public review"), "internal": ("Hold each point", "Internal check"), "recheck": ("Ambush again", "Revision recheck")},
        "route_run": "Run %d",
        "route_empty": "No coverage",
        "route_todo": "Not run",
        "status": {"candidate": "Pending review", "confirmed": "Confirmed error", "disclosure": "Needs disclosure", "insufficient": "Insufficient evidence", "cleared": "Cleared"},
        "impact": {"core": "Core claim affected", "supporting": "Supporting result affected", "peripheral": "Peripheral only", "none": "No impact"},
        "levels": {"L1 仅稿件": "L1 Manuscript only", "L2 论文工程": "L2 Manuscript & project", "L2 稿件与内部材料": "L2 Manuscript & internal records", "L3 数据及代码或日志": "L3 Data + code/logs"},
        "possible": lambda label: "Potential: " + label,
        "records": "%d records",
        "title_short": "Paper Tiger Report · Run %d",
        "title_full": "Paper Tiger Full Details · Run %d",
        "html_title": "Paper Tiger Report",
        "html_h1": "PAPER TIGER · Run %d",
        "field_label": "Field: ",
        "unspecified": "Unspecified",
        "sep": " | ",
        "join": ", ",
        "tag_sep": " | ",
        "html_tag_sep": " · ",
        "top_heading": "Top %d priority items",
        "summary_heading": "Summary",
        "more_full": "See [full details](report_full.md) for the remaining %d items.",
        "delta_heading": "Changes since previous run",
        "changes": "By raw finding ID: %d no longer detected (not proof of fix) | %d persisting | %d new",
        "gone_item": "No longer detected: `%s` %s%s",
        "gone_last": " (previous: %s)",
        "rest_heading": "Other & cleared",
        "scope_heading": "Audit scope",
        "scope_stage": "Stage: %s (author report retains history)",
        "unchecked_md": "⬜ Not checked: ",
        "unchecked_html": "Not checked · ",
        "footer": "Anomalous leads do not establish misconduct. For author self-audit only; not for accusations or proof of integrity.",
        "where": "Location",
        "observed": "Observed",
        "why_md": "Why flagged",
        "why_html": "Why flagged",
        "judgement": "Assessment",
        "refute_md": "Refutation checked",
        "refute_html": "Refutation",
        "evidence": "Evidence",
        "fix": "Suggested fix",
        "benign_md": "Benign explanations",
        "benign_html": "Benign explanations",
        "next": "Next step",
        "next_default": "Check against the original records",
        "stale": "Needs recheck",
        "id": "ID",
        "expand_md": "Show %d more (%s)",
        "expand_html": "Show %d more",
        "sha": " (sha256 %s…)",
        "colon": ": ",
        "semi": "; ",
        "mood": {
            "core_conf": ("💥 Core claim breaks", "A confirmed error undermines a core conclusion. Fix before submission."),
            "stale": ("🔍 Needs re-verification", "Prior leads or evidence changed; a vanished signal does not prove a fix."),
            "no_lanes": ("⬜ Incomplete scan", "No executable checks ran. Provide readable files and verify the scope."),
            "core_insuff": ("🔍 Main claim unverified", "Key comparisons lack sufficient evidence. Verify sources and scope before submission."),
            "todo": ("🔍 Review unfinished", "%d open leads have not been judged yet; it is too early to conclude."),
            "fixable": ("🩹 Fixable flaws found", "Check impact on the main claims, correct errors, or add disclosure."),
            "fog": ("🌫️ Evidence gaps remain", "No confirmed errors, but some challenges cannot yet be answered from records."),
            "limited": ("⬜ Limited coverage", "No pending leads in scanned channels, but unchecked gaps remain."),
            "clean": ("🐯 No open leads in scope", "Limited strictly to the scanned scope; cannot certify the study is error-free."),
        },
    },
}


# Scan notes and positions are stored in Chinese; only fixed machine phrases are translated, never quoted manuscript text.
SCOPE_EN = [(re.compile(a), b) for a, b in (
    (r"^公开初查 (.*?) · 内部扫描 (.*?) · 公开复查 (.*)$", r"Public review \1 · Internal scan \2 · Recheck \3"),
    (r"第(\d+)轮", r"run \1"), (r"（无有效覆盖）", " (no coverage)"), (r"未运行$|未运行(?= ·)", "not run"),
    (r"^人工复核（(.*?)）.*$", r"Manual review: follow the \1 field guide"),
    (r"^沿用第 (\d+) 轮公开清单；新增内部文件 (\d+) 个$", r"Public file list reused from run \1; \2 internal files added"),
    (r"^仅扫描公开清单内的 (\d+) 个文件$", r"Scanned only the \1 files in the public list"),
    (r"^混合检查，.*$", "Combined scan: public and internal material were not separated"),
    (r"^数据：(\d+) 个数值工作表$", r"Data: \1 numeric sheets"),
    (r"^RNG 指纹：(\d+) 列 × (\d+) 个种子位点（(\d+) 种生成器）", r"RNG fingerprints: \1 columns × \2 seed positions (\3 generators)"),
    (r"^统计：(\d+) 篇正文、(\d+) 张表$", r"Statistics: \1 manuscripts, \2 tables"),
    (r"^溯源：(\d+)/(\d+) 处上下文匹配，(\d+) 个证据文件；未独立复跑，详见 provenance.json$", r"Tracing: \1/\2 numbers matched in context, \3 evidence files; nothing was rerun, see provenance.json"),
    (r"^代码：静态检查 (\d+) 个文件，跳过 (\d+) 个空文件或测试示例$", r"Code: \1 files checked statically, \2 empty or test files skipped"),
    (r"^代码无法解析，仅检查文本：", "Code could not be parsed, text check only: "),
    (r"^方法：已比对 (.*) 的静态值，未验证实际运行$", r"Methods: compared static values for \1; actual runs not verified"),
    (r"^引用：明确引用 (\d+) 键，可查询 (\d+) 条；.*$", r"References: \1 cited keys, \2 can be looked up; uncited, unpublished or unmapped entries are never sent"),
    (r"^引用：未联网核验真实性或撤稿状态.*$", "References: existence and retraction status not checked online"),
    (r"^图像：两两比较 (\d+) 张（8 种旋转/镜像）", r"Images: \1 compared pairwise (8 rotations/flips)"),
    (r"；矢量折线 (\d+) 子图 (\d+) 条", r"; \2 vector curves in \1 panels"),
    (r"^图像（没有可读的图片或矢量曲线）$", "Images (no readable images or vector curves)"),
    (r"^图像（需要 numpy 和 pillow.*$", "Images (needs numpy and pillow; inspect figures by eye until installed)"),
)]
POSITION = re.compile(r"^第(\d+)行第(\d+)列 (.*)（(.*)）$", re.S)


def _scope(text, lang):
    for pattern, new in SCOPE_EN if lang == "en" else ():
        text = pattern.sub(new, text)
    return text


def _place(text, lang):
    if lang != "en":
        return text
    text = POSITION.sub(r"line \1, col \2: \3 (\4)", text)
    text = re.sub(r"  ← 划分在 (L\d+)$", r"  ← split at \1", text)
    text = re.sub(r"  ← 目标列在 (L\d+)$", r"  ← target column at \1", text)
    text = re.sub(r"  ← 直接画进 (L\d+) 的图$", r"  ← plotted at \1", text)
    return re.sub(r"：(\w+\([^()]*\)) 当 ", r": \1 where ", text)


def _tr(lang):
    if lang not in I18N:
        raise ValueError("不支持的报告语言：" + str(lang))
    return I18N[lang]


def order(fs):
    return sorted(fs, key=lambda f: (RANK[f["status"]] == 9, IMP[f["impact"]] + (0 if f["status"] == "confirmed" else 0.5 if f["status"] != "candidate" else STR[f["strength"]] * 0.9), RANK[f["status"]], STR[f["strength"]]))


def issues(fs, lang="zh"):
    """Group only for display. Keep independent IDs, evidence and the highest priority first."""
    groups = {}
    for f in order(fs):
        j = f.get("judgement") or {}
        match = f.get("match")
        key = f["id"]
        if match:
            key = (match["value"], tuple(sorted(match["claim"].items())), match["source"])
        elif f["lane"] == "read":
            key = (f["title"], tuple(f["observed"]), f["why"], f["verify"], tuple(f["benign"]))
        if f.get("stale"):
            key = f["id"]
        decision = (f["status"], j.get("why"), j.get("refute"), j.get("fix"))
        groups.setdefault((f["lane"], f["check"], key, decision), []).append(f)

    result = []
    t = _tr(lang)
    for members in groups.values():
        first = members[0]
        if len(members) == 1:
            result.append(first)
            continue
        locations, evidence = [], []
        for f in members:
            position = _place(f.get("match", {}).get("position", ""), lang)
            locations.append(" · ".join(x for x in (f["id"], t["semi"].join(f["where"]), position, impact(f, lang)) if x))
            for item in f.get("judgement", {}).get("evidence", []):
                evidence.append(dict(item, ref=f["id"] + " · " + item["ref"]))
        group = dict(first, where=locations, count=len(members))
        vis_list = [f["visual"] for f in members if f.get("visual")]
        if vis_list:
            group["visuals"] = vis_list
        if first.get("match"):
            group["observed"] = [_place(("Manuscript %(value)s, candidate %(source)s" if lang == "en" else "稿件 %(value)s，候选 %(source)s") % first["match"], lang)]
        if first.get("judgement"):
            figs = [fg for f in members for fg in (f.get("judgement") or {}).get("figures", [])]
            jg = dict(first["judgement"], evidence=evidence)
            if figs:
                jg["figures"] = figs
            group["judgement"] = jg
        result.append(group)
    return result


def mood(fs, run, lang="zh"):
    t = _tr(lang)["mood"]
    live = [f for f in fs if f["status"] != "cleared"]
    conf = [f for f in live if f["status"] == "confirmed"]
    todo = [f for f in live if f["status"] == "candidate"]
    if any(f["impact"] == "core" for f in conf):
        return t["core_conf"]
    if any(f.get("stale") for f in fs):
        return t["stale"]
    if not run["lanes"]:
        return t["no_lanes"]
    if any(f["impact"] == "core" and f["status"] == "insufficient" for f in live):
        return t["core_insuff"]
    if todo:
        head, sub = t["todo"]
        return head, sub % len(todo)
    if conf or any(f["status"] == "disclosure" for f in live):
        return t["fixable"]
    if any(f["status"] == "insufficient" for f in live):
        return t["fog"]
    if run["unchecked"]:
        return t["limited"]
    return t["clean"]


def scope(run, lang="zh"):
    t = _tr(lang)
    stage = t["stages"][run.get("stage", "combined")]
    return [t["scope_stage"] % stage] + [_scope(x, lang) for x in run.get("notes", [])], [_scope(x, lang) for x in run.get("unchecked", [])]


def impact(f, lang="zh"):
    t = _tr(lang)
    label = t["impact"].get(f["impact"], "")
    if f["impact"] not in (None, "none") and f["status"] in ("insufficient", "candidate"):
        return t["possible"](label)
    return label


def line(f, lang="zh"):
    t = _tr(lang)
    imp = impact(f, lang)
    tag = t["status"][f["status"]] + (t["tag_sep"] + imp if f["impact"] and f["impact"] != "none" else "")
    return "[%s] %s" % (tag, f["title"])


def identifier(f, lang="zh"):
    return _tr(lang)["records"] % f["count"] if "count" in f else f["id"]


def evidence(j, lang="zh"):
    t = _tr(lang)
    return [x["ref"] + (" [%s]「%s」" % (x["scope"], x["quote"]) if x.get("quote") else "") + (" = %.8g" % x["result"] if "result" in x else "")
            + (t["sha"] % x["sha256"][:12] if x.get("sha256") else "")
            for x in j.get("evidence", [])]


def _item(f, full, lang="zh"):
    t = _tr(lang)
    j = f.get("judgement") or {}
    out = []

    def items(label, xs):
        shown = xs if full else xs[:3]
        out.append("- " + label + t["colon"] + ("\n  - " + "\n  - ".join(shown) if len(shown) > 1 else "".join(shown)))
        if len(xs) > len(shown):
            out.extend(["", "<details><summary>%s</summary>" % (t["expand_md"] % (len(xs) - 3, label)), ""])
            out.extend("- " + x for x in xs[3:])
            out.extend(["", "</details>", ""])

    items(t["where"], f["where"])
    items(t["observed"], [_place(x, lang) for x in f["observed"]])
    if full or not j:
        out.append("- " + t["why_md"] + t["colon"] + f["why"])
    if j:
        out.append("- " + t["judgement"] + t["colon"] + j["why"])
        if j.get("refute"):
            out.append("- " + t["refute_md"] + t["colon"] + j["refute"])
        if j.get("evidence"):
            items(t["evidence"], evidence(j, lang))
        if j.get("fix"):
            out.append("- " + t["fix"] + t["colon"] + j["fix"])
    else:
        out += ["- " + t["benign_md"] + t["colon"] + t["semi"].join(f["benign"])] if f["benign"] and full else []
        out.append("- " + t["next"] + t["colon"] + (f["verify"] or t["next_default"]))
    if f.get("stale"):
        out.append("- ⚠️ " + f["stale"])
    return out


def changes(records, delta, lang="zh"):
    return _tr(lang)["changes"] % (
        len(delta["gone"]), sum(f.get("delta") == "persist" for f in records),
        sum(f.get("delta") == "new" for f in records))


def _meta(run, lang="zh"):
    t = _tr(lang)
    fields = t["join"].join(run.get("field") or [t["unspecified"]])
    level = t["levels"].get(run["level"], run["level"])
    return t["sep"].join((run["target"], t["field_label"] + fields, level, run["ts"][:10]))


def markdown(run, fs, delta, full=False, lang="zh"):
    t = _tr(lang)
    records = fs
    fs = issues(records, lang)
    live = [f for f in fs if f["status"] != "cleared"]
    head, sub = mood(fs, run, lang)
    title = (t["title_full"] if full else t["title_short"]) % run["run"]
    out = ["# " + title, "", "**%s**　%s" % (head, sub) if lang == "zh" else "**%s** — %s" % (head, sub), "", _meta(run, lang), ""]
    if not full:
        out += ["## " + (t["top_heading"] % min(3, len(live))), ""] if live else []
        for i, f in enumerate(live[:3], 1):
            out += ["### %d. %s" % (i, line(f, lang)), ""] + _item(f, False, lang)
            if "count" not in f:
                out.append("- %s%s`%s`" % (t["id"], t["colon"], f["id"]))
            out.append("")
        cols = ("confirmed", "disclosure", "insufficient", "cleared", "candidate")
        out += ["## " + t["summary_heading"], "", "| " + " | ".join(t["status"][s] for s in cols) + " |", "|:-:|:-:|:-:|:-:|:-:|",
                "| %s |" % " | ".join(str(sum(f["status"] == s for f in fs)) for s in cols), ""]
        if len(live) > 3:
            out += [t["more_full"] % (len(live) - 3), ""]
    if delta.get("had_previous"):
        gone = delta["gone"]
        out += ["## " + t["delta_heading"], "", changes(records, delta, lang), ""]
        out += ["- " + (t["gone_item"] % (g["id"], g["title"], (t["gone_last"] % t["status"][g["last"]["status"]]) if g.get("last") else "")) for g in (gone if full else [])] + ([""] if gone else [])
    if full:
        for st in ("confirmed", "disclosure", "insufficient", "candidate", "cleared"):
            part = [f for f in fs if f["status"] == st]
            if part:
                out += ["## %s%s" % (t["status"][st], ("（%d）" if lang == "zh" else " (%d)") % len(part)), ""]
                for f in part:
                    out += ["### %s `%s`" % (f["title"], identifier(f, lang)), ""] + _item(f, True, lang) + [""]
    done, undone = scope(run, lang)
    out += ["## " + t["scope_heading"], ""] + ["- " + x for x in done] + ["- " + t["unchecked_md"] + x for x in undone]
    out += ["", "---", t["footer"]]
    return "\n".join(out) + "\n"


CSS = """:root{--bg:#fbf7f0;--card:#fffdf9;--ink:#231a12;--mute:#7b6b5b;--line:#e7dccb;--hot:#c8421a;--warn:#b7791f;--fog:#5d6b7a;--ok:#2f7d4f;--todo:#6b4fa0}
@media(prefers-color-scheme:dark){:root{--bg:#17120d;--card:#211a13;--ink:#f3e9dc;--mute:#a99a88;--line:#3a2f24;--hot:#ff8357;--warn:#e9b44c;--fog:#9fb0c2;--ok:#74c794;--todo:#b9a0ee}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 -apple-system,"PingFang SC","Noto Sans SC","Microsoft YaHei",sans-serif}
main{max-width:860px;margin:0 auto;padding:40px 20px 80px}h1{font-size:15px;letter-spacing:.08em;color:var(--mute);font-weight:600;margin:0}
.mood{font-size:40px;line-height:1.25;font-weight:800;margin:10px 0 6px;text-wrap:balance}.sub{font-size:18px;margin:0 0 14px}.meta{color:var(--mute);font-size:14px}
.route{list-style:none;display:grid;grid-template-columns:repeat(3,1fr);margin:30px 0 0;padding:0}.route li{position:relative;border-top:3px solid var(--line);padding:14px 10px 0 0;font-size:13px;line-height:1.5;color:var(--mute)}
.route li::before{content:"";box-sizing:border-box;position:absolute;top:-9px;left:0;width:15px;height:15px;border-radius:50%;background:var(--bg);border:3px solid var(--line)}.route b{display:block;font-size:17px}
.route .done{border-color:var(--hot)}.route .done::before{background:var(--hot);border-color:var(--hot)}.route .done b{color:var(--ink)}
.bar{display:flex;gap:3px;height:12px;border-radius:6px;overflow:hidden;background:var(--line);margin:34px 0 12px}.bar i{background:currentColor}
.count{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:0 0 34px}.count b{display:block;font-size:28px;line-height:1.2;font-variant-numeric:tabular-nums}.count span{display:block;font-size:13px;line-height:1.4;color:var(--mute)}.count .zero{opacity:.45}
h2{font-size:20px;margin:36px 0 12px}article{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:0 0 14px}
article h3{margin:6px 0 10px;font-size:18px;line-height:1.45}.tag{font-size:13px;font-weight:700}.confirmed{color:var(--hot)}.disclosure{color:var(--warn)}.insufficient{color:var(--fog)}.cleared{color:var(--ok)}.candidate{color:var(--todo)}
dl{display:grid;grid-template-columns:8.5em 1fr;gap:6px 12px;margin:0;font-size:15px}dt{color:var(--mute)}dd{margin:0;min-width:0;overflow-wrap:anywhere}dd ul{margin:0;padding-left:1.1em}
details{margin:0 0 10px}summary{cursor:pointer;padding:10px 14px;background:var(--card);border:1px solid var(--line);border-radius:10px}details article{margin-top:8px}code{font-size:.86em;color:var(--mute)}
footer{margin-top:36px;padding-top:16px;border-top:1px solid var(--line);color:var(--mute);font-size:14px}@media(max-width:560px){.count span,.route li{font-size:12px}.route b{font-size:15px}dl{grid-template-columns:1fr;gap:2px}dd{margin-bottom:8px}.mood{font-size:31px}}""" + visuals.VISUAL_CSS


def page(run, fs, delta, lang="zh"):
    t = _tr(lang)
    e = html.escape
    records = fs
    fs = issues(records, lang)
    head, sub = mood(fs, run, lang)
    live = [f for f in fs if f["status"] != "cleared"]

    def many(xs):
        xs = list(xs)
        if len(xs) == 1:
            return e(xs[0])
        items = ["<li>%s</li>" % e(x) for x in xs]
        tail = "<details><summary>%s</summary><ul>%s</ul></details>" % (e(t["expand_html"] % (len(xs) - 3)), "".join(items[3:])) if len(xs) > 3 else ""
        return "<ul>%s</ul>" % "".join(items[:3]) + tail

    def card(f, folded=False):
        j = f.get("judgement") or {}
        rows = [(t["where"], many(f["where"])), (t["observed"], many(_place(x, lang) for x in f["observed"]))]
        if not j or lang == "zh" or all(ord(c) < 128 for c in f["why"]):
            rows.append((t["why_html"], e(f["why"])))
        if f.get("stale"):
            rows.append((t["stale"], e(f["stale"])))
        if j:
            rows += [(t["judgement"], e(j["why"]))] + ([(t["refute_html"], e(j["refute"]))] if j.get("refute") else [])
            if j.get("evidence"):
                rows.append((t["evidence"], many(evidence(j, lang))))
            rows += [(t["fix"], e(j["fix"]))] if j.get("fix") else []
        else:
            rows += [(t["benign_html"], e(t["semi"].join(f["benign"]))), (t["next"], e(f["verify"]))]
        imp = impact(f, lang)
        tag = t["status"][f["status"]] + (t["html_tag_sep"] + imp if f["impact"] else "")
        label = '<span class="tag %s">%s</span> <code>%s</code>' % (f["status"], e(tag), e(identifier(f, lang)))
        vis = visuals.render_finding(f, lang)
        body = "<dl>%s</dl>%s" % ("".join("<dt>%s</dt><dd>%s</dd>" % r for r in rows if r[1]), vis)
        if folded:
            return "<details><summary>%s · %s</summary><article>%s</article></details>" % (label, e(f["title"]), body)
        return "<article>%s<h3>%s</h3>%s</article>" % (label, e(f["title"]), body)

    done, undone = scope(run, lang)
    tally = [(s, sum(f["status"] == s for f in fs)) for s in ("confirmed", "disclosure", "insufficient", "candidate", "cleared")]
    counts = "".join('<div%s><b class="%s">%d</b><span>%s</span></div>' % ("" if n else ' class="zero"', s, n, e(t["status"][s])) for s, n in tally)
    bar = '<div class="bar" aria-hidden="true">%s</div>' % "".join('<i class="%s" style="flex:%d"></i>' % x for x in tally if x[1])
    route = ""
    if run.get("stage", "combined") != "combined":
        ran = run.get("stage_runs", {})
        route = '<ol class="route">%s</ol>' % "".join('<li%s><b>%s</b>%s<br>%s</li>' % (
            ' class="done"' if ran.get(s) else "", e(nick), e(name),
            e(t["route_run"] % ran[s] if ran.get(s) else t["route_empty"] if s in ran else t["route_todo"])) for s, (nick, name) in t["route"].items())
    diff = "<h2>%s</h2><p>%s</p>" % (e(t["delta_heading"]), e(changes(records, delta, lang))) if delta.get("had_previous") else ""
    rest = "".join(card(f, folded=True) for f in live[3:] + [f for f in fs if f["status"] == "cleared"])
    return ("<!DOCTYPE html><html lang='%s'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>%s</title><style>%s</style></head><body><main>"
            "<h1>%s</h1><p class='mood'>%s</p><p class='sub'>%s</p><p class='meta'>%s</p>%s%s<section class='count'>%s</section>%s%s%s%s"
            "<h2>%s</h2><ul>%s%s</ul><footer>%s</footer></main></body></html>") % (
        lang, e(t["html_title"]), CSS, e(t["html_h1"] % run["run"]), e(head), e(sub), e(_meta(run, lang)), route, bar, counts,
        "<h2>%s</h2>" % e(t["top_heading"] % min(3, len(live))) if live else "", "".join(card(f) for f in live[:3]), diff, ("<h2>%s</h2>%s" % (e(t["rest_heading"]), rest)) if rest else "",
        e(t["scope_heading"]), "".join("<li>%s</li>" % e(x) for x in done), "".join("<li>%s%s</li>" % (e(t["unchecked_html"]), e(x)) for x in undone), e(t["footer"]))
