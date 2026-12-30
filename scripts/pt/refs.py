"""Bibliography checks. Offline by default; --online sends only the DOIs and titles of cited works to Crossref/DataCite."""
import datetime
import difflib
from collections import Counter
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .core import finding

DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>{},;，；）]+", re.I)
AI_TRACE = re.compile(r"utm_source=(?:chatgpt|openai|perplexity|copilot)[\w.]*|contentReference\[oaicite|oai_citation|turn\d+(?:search|view|news)\d+|【\d+†|"
                      r"as an ai (?:language )?model|i (?:cannot|can't) (?:access|browse)|certainly[!,] here (?:is|are)|here is (?:a|the) (?:revised|rewritten|polished) version|regenerate response|knowledge cutoff|"
                      r"作为一个?(?:AI|人工智能)(?:语言)?模型|以下是(?:润色|修改|改写)后的", re.I)
TORTURED = {"counterfeit consciousness": "artificial intelligence", "profound learning": "deep learning", "irregular woodland": "random forest", "arbitrary woodland": "random forest",
            "colossal information": "big data", "bosom peril": "breast cancer", "bosom malignancy": "breast cancer", "flag to clamor": "signal to noise", "sign to commotion": "signal to noise",
            "mean square blunder": "mean square error", "nerve organization": "neural network", "fake neural": "artificial neural", "haze figuring": "cloud computing", "kidney disappointment": "kidney failure"}


def parse_bib(text):
    out = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", text):
        if m[1].lower() in ("comment", "string", "preamble"):
            continue
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        body, f = text[m.end():i - 1], {}
        for k in re.finditer(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}|\"([^\"]*)\"|(\w+))", body):
            f[k[1].lower()] = re.sub(r"\s+", " ", re.sub(r"[{}]", "", next(x for x in k.groups()[1:] if x is not None))).strip()
        f["_key"], f["_type"] = m[2], m[1].lower()
        out.append(f)
    return out


def norm(s):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", re.sub(r"\\[a-z]+|<[^>]+>", "", s.lower())).strip()


def cited_items(text, entries):
    """Only explicit, unambiguous citations. Never infer permission from bibliography membership."""
    text = re.sub(r"(?<!\\)%[^\n]*", "", text)
    text = re.sub(r"(?s)\\begin\{(comment|verbatim|lstlisting|minted)\}.*?\\end\{\1\}|\\verb(.).*?\2|```.*?```|`[^`]*`", "", text)
    keys = {k.strip() for m in re.finditer(r"(?<!\\)\\(?:cite[tp]?|textcite|parencite|autocite)\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^}]+)\}", text) for k in m[1].split(",")} - {"*", ""}
    counts = Counter(e["_key"] for e in entries)
    items = []
    for e in entries:
        key = e["_key"]
        if key not in keys or counts[key] != 1 or e["_type"] in ("unpublished", "personalcommunication"):
            continue
        if re.search(r"unpublished|in preparation|not published|private|personal communication|未发表|未公开|撰写中", " ".join(e.values()), re.I):
            continue
        doi = DOI.search(e.get("doi", "") or e.get("url", ""))
        title = e.get("title", "")
        if doi or title:
            items.append({"key": key, "title": title, "doi": re.split(r"[?#]", doi[0])[0].rstrip(".") if doi else "",
                          "author": e.get("author", "")})
    return keys, items


def check(text, bibs, src, online=False, preview=False):
    out, notes = [], []
    hits = sorted({m.group(0) for m in AI_TRACE.finditer(text + "\n" + "\n".join(b for _, b in bibs))})
    if hits:
        out.append(finding("refs", "ai_trace", "残留 AI 工具痕迹", src, hits, "说明有文字或链接未经核对就粘贴进稿件；审稿人看到会怀疑全文", ["论文在讨论这些工具本身"], "删除残留，并逐条核对同一段落的引用与事实；按期刊要求披露 AI 使用", "strong", key="ai"))
    low = text.lower()
    bad = ["%s（应为 %s）" % kv for kv in TORTURED.items() if kv[0] in low]
    if bad:
        out.append(finding("refs", "tortured", "出现“扭曲短语”", src, bad, "同义词替换软件的典型产物，论文工厂筛查名单里的重点", ["直接引用他人原文"], "改回标准术语，并检查该段来源", "strong", key="tortured"))
    entries = [dict(e, _file=n) for n, b in bibs for e in parse_bib(b)]
    cited, items = cited_items(text, entries)
    if entries:
        keys = {e["_key"] for e in entries}
        missing = sorted(cited - keys)
        if cited and missing:
            out.append(finding("refs", "undefined", "正文引用了参考文献库里没有的条目", src, missing, "编译后会显示为 [?]", [], "补全条目", "medium", key="undefined"))
        year, odd = datetime.date.today().year, []
        for e in entries:
            y = re.match(r"\d{4}", e.get("year", ""))
            if y and int(y[0]) > year + 1:
                odd.append("%s：年份 %s" % (e["_key"], y[0]))
            if not e.get("title") or not (e.get("author") or e.get("editor") or e.get("organization")):
                odd.append("%s：缺作者或标题" % e["_key"])
        seen = {}
        for e in entries:
            t = norm(e.get("title", ""))
            if len(t) > 15 and t in seen:
                odd.append("%s 与 %s 标题相同" % (e["_key"], seen[t]))
            seen.setdefault(t, e["_key"])
        if odd:
            out.append(finding("refs", "bib_fields", "参考文献条目不完整或重复", bibs[0][0], odd, "条目残缺常是虚构引用的外观", ["预印本与正式版并存"], "对照原文补全", "weak", key="bib"))
    if entries or online or preview:
        notes.append("引用：明确引用 %d 键，可查询 %d 条；未引用、未发表、重键或无法映射的条目不发送" % (len(cited), len(items)))
    if len(items) > 400:
        notes.append("引用：超过上限，另有 %d 条未查" % (len(items) - 400))
    if preview:
        notes.extend(("Crossref / DataCite（DOI） " + it["doi"]) if it["doi"] else
                     ("Crossref（标题） " + it["title"][:300]) for it in items[:400])
    if online and items:
        found, note = lookup(items, bibs[0][0])
        out += found
        notes.append(note)
    else:
        notes.append("引用：未联网核验真实性或撤稿状态" + ("（无可明确映射的被引条目）" if not items else ""))
    return out, notes


def _get(url):
    for wait in (0, 2, 5):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "paper-tiger-skill/0.1"}), timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code != 429:
                raise
        except (urllib.error.URLError, TimeoutError):
            pass
    raise OSError("网络失败")


def _one(it):
    try:
        if it["doi"]:
            m = _get("https://api.crossref.org/works/" + urllib.parse.quote(it["doi"]))
            if m is None:
                d = _get("https://api.datacite.org/dois/" + urllib.parse.quote(it["doi"]))
                if d is None:
                    return it, "missing", "%s：DOI %s 在 Crossref 和 DataCite 都查不到" % (it["key"], it["doi"])
                a = d["data"]["attributes"]
                m = {"message": {"title": [a["titles"][0]["title"]] if a.get("titles") else [""], "author": [{"family": c.get("familyName") or c.get("name", "")} for c in a.get("creators", [])]}}
            m = m["message"]
        elif it["title"]:
            r = _get("https://api.crossref.org/works?rows=3&select=DOI,title,author,updated-by&query.bibliographic=" + urllib.parse.quote(it["title"][:300]))["message"]["items"]
            m = max(r, key=lambda x: difflib.SequenceMatcher(None, norm((x.get("title") or [""])[0]), norm(it["title"])).ratio(), default=None)
            if not m or difflib.SequenceMatcher(None, norm((m.get("title") or [""])[0]), norm(it["title"])).ratio() < 0.75:
                return it, "unmatched", "%s：Crossref 没有标题相近的记录（会议论文、书、中文文献常不收录）" % it["key"]
        else:
            return it, "skip", ""
        title = re.sub(r"\s+", " ", (m.get("title") or [""])[0])
        for u in m.get("updated-by", []):
            if u.get("type") in ("retraction", "withdrawal", "removal"):
                return it, "retracted", "%s：%s 已撤稿（通知 %s）" % (it["key"], title[:80], u.get("DOI"))
        if title.upper().startswith("RETRACTED"):
            return it, "retracted", "%s：%s" % (it["key"], title[:100])
        if it["title"] and title and difflib.SequenceMatcher(None, norm(title), norm(it["title"])).ratio() < 0.6 and norm(it["title"])[:25] not in norm(title):
            return it, "mismatch", "%s：DOI 指向《%s》，条目写的是《%s》" % (it["key"], title[:80], it["title"][:80])
        fam = [norm(a.get("family", "")) for a in m.get("author", [])]
        if it["author"] and fam and not any(x and x in norm(it["author"]) for x in fam):
            return it, "author", "%s：登记作者为 %s，条目写的是 %s" % (it["key"], "、".join(fam[:3]), it["author"][:60])
        return it, "ok", ""
    except (OSError, KeyError, ValueError) as e:
        return it, "error", str(e)[:60]


LABEL = {
    "missing": ("注册库未找到 DOI", "尚未核实登记信息", ["DOI 抄写错误", "刚发表尚未登记"], "用标题检索原文；找不到就删除，并检查它支撑的论断", "strong"),
    "retracted": ("引用了已撤稿论文", "若论证依赖它，结论会被连带质疑", ["引用目的就是讨论该撤稿"], "换成有效来源，或写明其已撤稿", "strong"),
    "mismatch": ("DOI 与标题不是同一篇", "张冠李戴，AI 生成引用时最常见", ["译名或副标题差异"], "打开 DOI 核对", "strong"),
    "author": ("作者与登记信息不符", "真标题配假作者是 AI 引用的典型错误", ["团体作者", "姓名转写差异"], "以出版社页面为准改正", "medium"),
    "unmatched": ("按标题检索不到的引用", "需要人工确认是否存在", ["会议论文、书籍、中文文献、预印本未被 Crossref 收录"], "用 Google Scholar / 知网 / arXiv 核对", "weak"),
}


def lookup(items, src):
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(_one, items[:400]))
    out = []
    for kind, (title, why, benign, verify, strength) in LABEL.items():
        obs = [d for _, k, d in res if k == kind]
        if obs:
            out.append(finding("refs", "ref_" + kind, title, src, obs, why, benign, verify, strength, key=kind))
    err = sum(k == "error" for _, k, _ in res)
    return out, "引用：联网核验 %d 条，正常 %d 条%s" % (len(res), sum(k == "ok" for _, k, _ in res), "，%d 条因网络失败未核验" % err if err else "")
