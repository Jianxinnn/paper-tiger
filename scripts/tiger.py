#!/usr/bin/env python3
"""Paper Tiger 纸老虎: poke your own paper before someone else does.

  sniff  TARGET                     what is here, which field, how deep can we go
  poke   TARGET [--field F]         run every applicable check; print the leads worth reading
  show   ID...                      full evidence for a lead
  add    --title .. --where ..      record a lead found by reading
  judge  ID --status ..             record a verdict (evidence is required and hashed)
  roar   [--lang zh|en]             write report.md, report_full.md and report.html (default zh)
  diff   OLD NEW                    changed numbers and claim wording between versions
  seal / verify                     hash the evidence, then prove nothing moved
  calc   ...                        recompute a result or check rounding and missingness

Source files are only read. Everything written goes to .paper-tiger/.
"""
import argparse
import json
import math
import re
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pt import code, core, data, design, images, intake, mathx, rates, refs, report, revise, scope, stats, tables, trace  # noqa: E402

LANES = ("data", "stats", "trace", "code", "refs", "images")


def die(msg):
    sys.exit("✋ " + msg)


def show_finding(f, n=3):
    print("%s %-6s %s" % (f["id"], f["strength"], f["title"]))
    print("   在 %s%s" % ("；".join(f["where"][:2]), " 等 %d 处" % len(f["where"]) if len(f["where"]) > 2 else ""))
    for o in f["observed"][:n]:
        print("   · " + o[:260])
    if len(f["observed"]) > n:
        print("   · ……共 %d 条，`show %s` 看全部" % (len(f["observed"]), f["id"]))


def sniff(a):
    groups, papers, problems, level, fields = intake.survey(a.target, a.paper)
    print("材料层级：%s" % level)
    print("文件：" + "，".join("%s %d" % (k, len(v)) for k, v in sorted(groups.items())))
    for f, text, tabs in papers:
        print("稿件：%s（%d 字符，%d 张表）" % (core.rel(f, a.target), len(text), len(tabs)))
    print("学科线索（只是词频，请自己判断，可多选）：")
    for x in fields or [{"field": "未识别", "score": 0, "seen": []}]:
        print("  %-15s %5.1f  %s" % (x["field"], x["score"], ", ".join(x["seen"])))
    for p in problems:
        print("⚠️ " + p)
    if not images.available():
        print("提示：图像检查需要 numpy 和 pillow；没有时请直接看图")


def poke(a):
    target = Path(a.target)
    if not target.exists():
        die("找不到 %s" % target)
    lanes = [x for x in (a.only.split(",") if a.only else LANES)]
    if a.online and a.preview_refs:
        die("--preview-refs 仅离线预览，不能同时 --online")
    if set(lanes) - set(LANES):
        die("--only 只接受 " + ",".join(LANES))
    ws = core.Workspace(a.out)
    roots, chosen, meta = scope.select(a, ws)
    groups, papers, problems, level, fields = intake.survey(target, chosen, roots, meta.get("public_files"))
    if not a.field and a.stage in ("internal", "recheck"):
        a.field = ",".join(ws.load_run()["field"])
    if a.field and set(a.field.split(",")) - set(intake.FIELDS):
        die("学科代码须为 " + ", ".join(intake.FIELDS))
    if a.stage == "internal" and meta["internal_files"] and level == "L1 仅稿件":
        level = "L2 稿件与内部材料"
    if a.stage != "combined":
        meta["manuscripts"] = [str(f) for f, _, _ in papers]
        if a.stage == "internal":
            meta["review_files"] = [str(f) for f in roots if str(f) not in meta["public_files"]]
    typed = []
    if a.stage == "combined":
        # Legacy private transcriptions must never enter a public pass.
        for f in core.walk(ws.root / "text"):
            papers.append((f, *tables.read_document(f, {f.resolve()}, problems)))
        typed = [(f, tables.load_sheets(f, "转录表 " + f.name)) for f in core.walk(ws.root / "tables") if f.suffix.lower() in tables.SHEET_EXT]
    fields = fields or intake.classify("\n".join(x[1] for x in papers))
    found, notes, unchecked, ran = [], [], list(problems), []
    selected_fields = a.field.split(",") if a.field else []
    notes.extend(intake.review_prompts(selected_fields or [x["field"] for x in fields[:2]]))
    prov = []
    if a.stage == "combined":
        notes.append("混合检查，公开材料与内部证据未隔离，旧式判读未强制双向回查")
    elif a.stage == "internal":
        notes.append("沿用第 %d 轮公开清单；新增内部文件 %d 个" % (meta["public_run"], meta["internal_files"]))
        if not meta["internal_files"]:
            unchecked.append("无新增内部记录，仅能依据公开材料核验")
    else:
        notes.append("仅扫描公开清单内的 %d 个文件" % len(roots))
    code_files = code.files_in(roots)

    def guard(lane, fn):
        if lane not in lanes:
            unchecked.append(lane + "（本次未选）")
            return
        try:
            r = fn()
        except Exception as e:                               # a crash is a gap in coverage, never a clean result
            unchecked.append("%s（检查器出错：%s: %s）" % (lane, type(e).__name__, str(e)[:120]))
            return
        if r is None:
            return
        found.extend(r[0])
        notes.extend(r[1])
        ran.append(lane)

    @lru_cache(maxsize=1)
    def sheets():
        out = []
        for f in roots:
            if f.suffix.lower() in tables.SHEET_EXT:
                try:
                    out += tables.load_sheets(f, core.rel(f, target))
                except Exception as e:
                    unchecked.append("%s（读取失败：%s）" % (core.rel(f, target), str(e)[:80]))
            elif f.suffix.lower() in (".xls", ".xlsb", ".sav", ".dta", ".rds", ".mat", ".h5", ".npz"):
                unchecked.append("%s（格式不支持，请另存为 xlsx/csv）" % core.rel(f, target))
        return out

    def do_data():
        sheets_in_scope = sheets()
        found_data, info, gaps = design.check(sheets_in_scope)
        unchecked.extend(gaps)
        numeric = [s for s in sheets_in_scope if any(tables.is_num(v) for row in s.rows for v in row)]
        doc_texts = {f.resolve(): text for f, text, _ in papers}
        allowed_docs = {f.resolve() for f in roots}
        for f in roots:                                      # printed tables that never reach a spreadsheet
            if f.suffix.lower() in (".pdf", ".docx", ".tex", ".md"):
                try:
                    text = doc_texts.get(f.resolve())
                    if text is None:
                        text = tables.read_document(f, allowed_docs)[0]
                    found_data += data.decimal_tails(text.split("\f"), core.rel(f, target))
                except Exception as e:
                    unchecked.append("%s（长小数核对失败：%s）" % (core.rel(f, target), str(e)[:60]))
        if not numeric:
            unchecked.append("数值取证（没有可读数值表）")
            return (found_data, info) if found_data or info else None
        r, n = data.check(numeric, code.seeds_in(code_files))
        return found_data + r, info + ["数据：%d 个数值工作表" % len(numeric)] + n

    def do_stats():
        r, tabs = [], 0
        for f, text, tt in papers:
            name = core.rel(f, target)
            r += stats.check_text(text, name) + stats.abstract_gaps(text, name) + stats.check_tables(tt, name, a.integer)
            notes.extend(rates.claims(text, name))
            if f.suffix.lower() == ".pdf":
                notes.extend(rates.layout(text, name))
            tabs += len(tt)
        for sh in sheets():
            hits, details, missing = rates.check(sh)
            r.extend(hits)
            notes.extend(details)
            unchecked.extend(missing)
            equations, info, gaps = stats.check_equations(sh)
            r.extend(equations)
            notes.extend(info)
            unchecked.extend(gaps)
            summary = len(sh.rows) < 300 and sum(bool(stats.MSD.match(c) or stats.KPCT.match(c))
                                                for row in sh.rows for c in row) >= 2
            if summary or (sh.rows and re.search(r"(?i)\bf-?1\b", " ".join(sh.rows[0]))):
                r += stats.check_tables([("", sh.rows)], sh.label(), a.integer)
                tabs += 1
            elif info or details or hits:
                tabs += 1
        for f, sh in typed:
            r += stats.check_tables([("", s.rows) for s in sh], "转录表 " + f.name, a.integer)
            tabs += len(sh)
        if not papers and not tabs:
            unchecked.append("统计重算（没有可读的正文或汇总表）")
            return None
        if any(f.suffix.lower() == ".pdf" for f in groups.get("paper", [])):
            unchecked.append("PDF 表格未完整提取，请对照原页逐表核验，候选复算不能替代原表")
        return r, ["统计：%d 篇正文、%d 张表" % (len(papers), tabs)]

    def do_trace():
        if not papers:
            unchecked.append("数字溯源（没有可读的正文）")
            return None
        checks = found if "data" in ran else design.check(sheets())[0]
        incomplete = {f["where"][-1] for f in checks if f["check"] == "prediction_coverage"}
        pool, used, skipped = trace.build(roots, target, [f for f, _, _ in papers], incomplete)
        unchecked.extend("溯源跳过：" + s for s in skipped)
        if not pool.items:
            unchecked.append("数字溯源（没有数据、日志或结果文件，无法内部核验）")
            return None
        r = []
        extra = "\n".join("|".join(row) for _, sh in typed for s in sh for row in s.rows)
        for f, text, _ in papers + ([(ws.root / "tables", extra, [])] if extra else []):
            x, rows = trace.check(text, core.rel(f, target), pool, used)
            r += x
            prov.extend(rows)
        if not prov:
            unchecked.append("数字溯源（没有可定位的小数或百分比）")
            return None
        ok = sum(x["status"] == "traced" for x in prov)
        return r, ["溯源：%d/%d 处上下文匹配，%d 个证据文件；未独立复跑，详见 provenance.json" % (ok, len(prov), len(used))]

    def do_refs():
        text = "\n".join(t for _, t, _ in papers)
        bibs = [(core.rel(f, target), tables.read_text_file(f)) for f in groups.get("bib", [])]
        if not text and not bibs:
            unchecked.append("引用（没有正文或 .bib）")
            return None
        return refs.check(text, bibs, core.rel(papers[0][0], target) if papers else bibs[0][0], a.online, a.preview_refs)

    def do_code():
        r, n, gaps = code.check(roots, target, papers)
        unchecked.extend(gaps)
        if not n:
            unchecked.append("代码（没有可读的代码或可比对的配置）")
            return None
        return r, n

    def do_images():
        r, n, count = images.check(roots, target, a.max_images)
        if not count:
            unchecked.extend(n)
            return None
        return r, n
    for lane, fn in zip(LANES, (do_data, do_stats, do_trace, do_code, do_refs, do_images)):
        guard(lane, fn)
    uniq = {}
    for f in found:
        first = uniq.setdefault(f["id"], f)
        if first is not f:
            first["where"].extend(f["where"])
            first["observed"].extend(f["observed"])
    for f in uniq.values():
        f["where"] = list(dict.fromkeys(f["where"]))
        f["observed"] = list(dict.fromkeys(f["observed"]))
        f["snapshot"] = core.snapshot(f)
    rank = {"strong": 0, "medium": 1, "weak": 2}
    fs = sorted(uniq.values(), key=lambda f: (rank[f["strength"]], -f.get("bits", 0)))
    unchecked = list(dict.fromkeys(unchecked))
    if a.stage != "combined" and any(core.changed(p, h) for p, h in meta["public_files"].items()):
        die("检查中公开文件发生变化，请重试")
    run = {**meta, "ts": core.now(), "target": target.resolve().name, "level": level, "lanes": ran, "field": selected_fields, "field_hints": fields,
           "notes": notes, "unchecked": unchecked, "findings": fs}
    path = ws.save_run(run, prov)
    print("阶段：" + report.STAGES[a.stage])
    n = {s: sum(f["strength"] == s for f in fs) for s in core.STRENGTH}
    print("第 %d 轮：%d 条线索（强 %d / 中 %d / 弱 %d）。线索不是结论，请逐条找反证。" % (run["run"], len(fs), n["strong"], n["medium"], n["weak"]))
    for f in [f for f in fs if f["strength"] != "weak"][:a.top]:
        show_finding(f)
    weak = [f for f in fs if f["strength"] == "weak"]
    if weak:
        print("弱线索：" + "；".join("%s %s" % (f["id"], f["title"][:28]) for f in weak[:6]) + (" 等" if len(weak) > 6 else ""))
    for x in notes:
        print("· " + x)
    for x in unchecked:
        print("⬜ 未检查：" + x)
    print("明细：%s" % path)


def current(ws):
    run, fs, delta = ws.merged()
    if run is None:
        die("还没有检查记录，先运行 poke")
    return run, fs, delta


def show(a):
    _, fs, _ = current(core.Workspace(a.out))
    for f in fs:
        if f["id"] in a.ids:
            out = {k: v for k, v in f.items() if k != "snapshot"}
            if isinstance(out.get("visual"), dict):
                out["visual"] = {"kind": out["visual"].get("kind"), "embedded": True}
            print(json.dumps(out, ensure_ascii=False, indent=1))


def add(a):
    ws = core.Workspace(a.out)
    run = ws.load_run()
    if not run:
        die("先运行 poke")
    ws.check_archive()
    if not all(x.strip() for x in [a.title, a.why] + a.where + a.observed):
        die("人工线索须包含标题、位置、现象及理由")
    f = core.finding("read", "reading", a.title, a.where, a.observed, a.why, a.benign or [], a.verify or "", a.strength, key="|".join([a.title] + a.where))
    ws.append("add", dict(f, run=run["run"]))
    print(f["id"])


def evidence(ref, base, review=None):
    if not isinstance(ref, str) or not ref.strip():
        die("证据不能为空")
    ref = ref.strip()
    kind, _, value = ref.partition(":")
    if kind in ("recompute", "text", "url", "person"):
        if review:
            die("回查需要可定位的原件")
        if not value.strip():
            die("证据内容不能为空")
        if kind == "url" and not re.match(r"https?://[^/\s]+", value):
            die("引用须提供有效网址")
        if kind == "recompute":
            args = value.split()
            try:
                result = rates.compute(args[0], args[1:])
                if not math.isfinite(result):
                    raise ValueError
            except (ValueError, OverflowError, ZeroDivisionError):
                die("无效复算：" + ref)
            return {"ref": ref, "result": result}
        return {"ref": ref}
    path = Path(base) / ref
    suffix = ""
    if not path.is_file():
        m = re.fullmatch(r"(.+?)(:\d+(?:-\d+)?(?::\d+(?:-\d+)?)?|!.+)", ref)
        if not m:
            die("找不到证据文件或定位格式不支持：" + ref)
        path, suffix = Path(base) / m[1], m[2]
    if not path.is_file() or not path.stat().st_size:
        die("证据文件为空或不存在：" + ref)
    if suffix.startswith(":"):
        parts = suffix[1:].split(":")
        if path.suffix.lower() == ".pdf":
            try:
                pages = tables.read_document(path)[0].split("\f")
            except (RuntimeError, OSError) as exc:
                die("无法读取 PDF：" + str(exc))
            if len(parts) != 2 or not parts[0].isdecimal() or not 1 <= int(parts[0]) <= len(pages):
                die("PDF 定位用 文件.pdf:页:页内行 或 文件.pdf:页:起-止")
            lines = pages[int(parts[0]) - 1].splitlines()
        elif len(parts) != 1:
            die("文本定位用 文件:行 或 文件:起-止")
        elif path.suffix.lower() == ".docx":
            lines = tables.read_document(path)[0].splitlines()
        else:
            lines = tables.read_text_file(path).splitlines()
        lo_s, sep, hi_s = parts[-1].partition("-")
        start, end = int(lo_s), int(hi_s) if sep else int(lo_s)
        if not 1 <= start <= end <= len(lines) or end - start >= 20:
            die("证据行不存在或范围超过 20 行：" + ref)
        excerpt = " ".join(lines[start - 1:end])
        if not excerpt.strip():
            die("证据行为空或不存在：" + ref)
    elif suffix:
        cell = re.fullmatch(r"!(?:(.+)!)?([A-Za-z]+)([1-9]\d*)", suffix)
        if not cell or path.suffix.lower() not in tables.SHEET_EXT:
            die("请用 表.csv!A2 或 表.xlsx!Sheet1!A2 定位单元格")
        sheets = [s for s in tables.load_sheets(path) if not cell[1] or s.name == cell[1]]
        row, col = int(cell[3]) - 1, tables.col_index(cell[2].upper())
        if len(sheets) != 1 or row >= len(sheets[0].rows) or col >= len(sheets[0].rows[row]) or not sheets[0].rows[row][col].strip():
            die("证据单元格不唯一、为空或不存在：" + ref)
        excerpt = sheets[0].rows[row][col]
    elif path.suffix.lower() in {".md", ".txt", ".csv", ".tex", ".log", ".json", ".py"} and not tables.read_text_file(path).strip():
        die("证据文件只有空白：" + ref)
    record = {"ref": ref, "path": str(path.resolve()), "sha256": core.file_sha(path)}
    if review:
        if not suffix:
            die("回查必须定位到具体行或单元格：" + ref)
        scope_name, quote = review
        literal = re.escape(" ".join(quote.split()))
        if quote[0].isdigit():
            literal = r"(?<![\d.−+-])" + literal
        if quote[-1].isdigit():
            literal += r"(?!\d|\.\d)"
        if not re.search(literal, " ".join(excerpt.split())):
            die("回查摘录与原件不符：" + ref)
        record.update(scope=scope_name, quote=quote, locator=suffix)
    return record


def confirm(f, review, records, base, run):
    """Bind the reread to local evidence. Scope labels are declared by the reviewer."""
    compare = f["lane"] in ("stats", "trace", "read")
    if not isinstance(review, list) or len(review) < (2 if compare else 1):
        die("确认前请重新读取原件，提供 --review 定位 口径 摘录，数值与人工线索须回查两处")
    scopes, locations = set(), set()
    scanned = set(run.get("public_files", {})) | set(run.get("review_files", []))
    for row in review:
        if not isinstance(row, list) or len(row) != 3 or not all(isinstance(x, str) and x.strip() for x in row):
            die("review 每项须为 [文件定位, 口径, 原文摘录]")
        ref, scope_name, quote = (x.strip() for x in row)
        if scope_name.lower() in ("?", "unknown", "未知", "待核", "不明"):
            die("口径不明不能确认")
        scopes.add(scope_name)
        item = evidence(ref, base, (scope_name, quote))
        if scanned and item["path"] not in scanned:
            die("回查摘录须来自本轮已检查的文件：" + ref)
        locations.add((item["path"], item["locator"]))
        records.append(item)
    if len(scopes) != 1 or len(locations) < (2 if compare else 1):
        die("须回查同一口径的不同原文，范围不同或摘录重复不能确认")
    numeric = f["lane"] == "trace" or (f["lane"] == "stats" and f["check"] != "equivalence")
    if f["lane"] == "read":
        numeric = any(re.search(r"\d", x) for x in f["observed"])
    if numeric and not any("result" in item for item in records):
        die("数值确认需要 recompute: 复算记录")
    if numeric:
        rates.verify_inputs(records)


FIG_EXT = {".svg", ".png", ".jpg", ".jpeg", ".webp"}


def figure_item(spec, base):
    if isinstance(spec, str):
        ref, _, cap = spec.partition("::")
    elif isinstance(spec, dict) and isinstance(spec.get("path"), str):
        ref, cap = spec["path"], str(spec.get("caption") or "")
    else:
        die("附图须为路径字符串或 {path, caption} 对象")
    ref, cap = ref.strip(), cap.strip()
    path = Path(base) / ref
    if not path.is_file() or not path.stat().st_size:
        die("找不到附图文件或文件为空：" + ref)
    if path.suffix.lower() not in FIG_EXT:
        die("附图仅支持 svg/png/jpg/jpeg/webp：" + ref)
    if path.stat().st_size > 4 * 1024 * 1024:
        die("附图超过 4 MB 限制，请压缩后再嵌入：" + ref)
    return {"ref": ref, "path": str(path.resolve()), "sha256": core.file_sha(path), "caption": cap}


def judge(a):
    ws = core.Workspace(a.out)
    run, fs, _ = current(ws)
    if any(core.changed(p, h) for p, h in run.get("public_files", {}).items()):
        die("公开材料已变，先重新检查")
    known = {f["id"]: f for f in fs}
    jobs = json.loads(Path(a.file).read_text(encoding="utf-8")) if a.file else [
        {"id": i, "status": a.status, "impact": a.impact, "why": a.why, "evidence": a.evidence or [], "figures": a.figure or [], "refute": a.refute, "fix": a.fix, "title": a.title, "review": a.review} for i in a.ids]
    if not isinstance(jobs, list) or not jobs:
        die("请提供判读编号或非空 JSON 数组")
    ready = []
    for j in jobs:
        if not isinstance(j, dict) or not isinstance(j.get("id"), str):
            die("每条判读须包含编号")
        for k in ("why", "refute", "title", "fix"):
            if j.get(k) is not None:
                if not isinstance(j[k], str):
                    die(k + " 须为文字")
                j[k] = j[k].strip()
        if any(r["id"] == j["id"] for r in ready):
            die("同一批判读中编号重复：" + j["id"])
        f, st = known.get(j.get("id")), j.get("status")
        if not f:
            die("没有编号 %s" % j.get("id"))
        if st not in ("confirmed", "disclosure", "insufficient", "cleared"):
            die("%s：status 须为 confirmed / disclosure / insufficient / cleared" % j["id"])
        ev = j.get("evidence") or []
        ev = [ev] if isinstance(ev, str) else ev
        if not isinstance(ev, list):
            die("evidence 须为文件路径或数组")
        records = [evidence(x, a.base) for x in ev]
        if not j.get("why"):
            die("%s：缺 why" % j["id"])
        strict = run["stage"] != "combined" and f["lane"] in ("stats", "trace", "read")
        if st == "confirmed" and (strict or j.get("review")):
            confirm(f, j.get("review"), records, a.base, run)
        if st != "insufficient" and not any(x.get("path") for x in records):
            die("%s：%s 必须附可校验的本地证据文件；拿不出证据就判 insufficient" % (j["id"], core.STATUS[st]))
        if st == "confirmed" and not j.get("refute"):
            die("%s：确认错误之前要写明试过哪些正当解释、为什么都不成立（refute）" % j["id"])
        impact = j.get("impact") or ("none" if st == "cleared" else None)
        if st == "cleared" and impact != "none":
            die("已排除的问题影响应为 none")
        if st == "cleared" and f["lane"] != "read" and f["lane"] not in run["lanes"]:
            die("未重跑对应检查，不能排除历史问题")
        if not isinstance(impact, str) or impact not in core.IMPACT:
            die("%s：impact 须为 core / supporting / peripheral / none" % j["id"])
        figs = j.get("figures") or []
        figs = [figs] if isinstance(figs, (str, dict)) else figs
        if not isinstance(figs, list):
            die("figures 须为路径或数组")
        fig_records = [figure_item(x, a.base) for x in figs]
        entry = {"id": j["id"], "title": j.get("title") or f["title"], "status": st, "impact": impact, "why": j["why"], "refute": j.get("refute"), "fix": j.get("fix"),
                 "public_digest": run.get("public_digest"), "evidence": records, "snapshot": f["snapshot"]}
        if fig_records:
            entry["figures"] = fig_records
        ready.append(entry)
    for r in ready:
        ws.append("judge", r)
        print("%s → %s（%s）" % (r["id"], core.STATUS[r["status"]], report.impact(r)))


def roar(a):
    ws = core.Workspace(a.out)
    run, fs, delta = current(ws)
    lang = a.lang
    short = report.markdown(run, fs, delta, lang=lang)
    ws.output("report.md").write_text(short, encoding="utf-8")
    ws.output("report_full.md").write_text(report.markdown(run, fs, delta, True, lang=lang), encoding="utf-8")
    ws.output("report.html").write_text(report.page(run, fs, delta, lang=lang), encoding="utf-8")
    print(short)
    if lang == "en":
        print("Full details: %s; HTML: %s" % (ws.root / "report_full.md", ws.root / "report.html"))
    else:
        print("完整明细：%s；网页版：%s" % (ws.root / "report_full.md", ws.root / "report.html"))


def diff(a):
    ch = revise.compare(*(tables.read_document(p)[0] for p in (a.old, a.new)))
    same = [c for c in ch if c["words_same"]]
    print("数字或主张措辞变化 %d 处，其中 %d 处只改了数字、文字没动（优先核对）" % (len(ch), len(same)))
    for c in same + [c for c in ch if not c["words_same"]][: a.top]:
        print("• %s\n    旧：%s\n    新：%s" % ("；".join(c["changed"]), c["old"][:200], c["new"][:200]))


def seal(a):
    ws = core.Workspace(a.out)
    ws.check_archive()
    files = []
    for p in a.paths:
        part = scope.files([Path(p)], ws.root.resolve())
        if not part:
            die("没有可封存的文件：" + p)
        files.extend(part)
    man = {str(f.resolve()): {"sha256": core.file_sha(f), "bytes": f.stat().st_size} for f in files}
    e = ws.append("seal", {"note": a.note, "files": man})
    print("已封存 %d 个文件。链尾哈希：%s" % (len(man), e["hash"]))
    print("想让第三方相信封存时间，把这串哈希发到可信时间源（OSF、机构邮箱或 OpenTimestamps）；哈希不会泄露内容。")


def verify(a):
    ws = core.Workspace(a.out)
    ws.check_archive()
    events = ws.events()
    if not events:
        die("没有可核验的台账")
    print("台账哈希链完整（%d 条）" % len(events))
    want = {}
    latest = {}
    for e in events:
        if e["kind"] == "seal":
            want.update({p: v["sha256"] for p, v in e["payload"]["files"].items()})
        elif e["kind"] == "judge":
            latest[e["payload"]["id"]] = e["payload"]["evidence"] + e["payload"].get("figures", [])
    run = ws.load_run() or {}
    versions = set(want.items()) | set(run.get("public_files", {}).items())
    versions.update((x["path"], x["sha256"]) for evidence in latest.values() for x in evidence if x.get("path"))
    changed = [p for p, h in versions if core.changed(p, h)]
    print("证据文件版本：%d 个，未变 %d 个" % (len(versions), len(versions) - len(changed)))
    for p in changed:
        print("  ≠ %s（%s）" % (p, "已修改" if Path(p).is_file() else "不存在"))
    if changed:
        sys.exit(1)


def calc(a):
    k, v = a.what, a.values
    try:
        if k in ("rates", "rounded", "ratio", "gap", "rate", "diff", "product", "divide", "sum", "mean", "t"):
            try:
                if k == "rates":
                    print(rates.compare(v))
                elif k == "rounded":
                    print(rates.rounded(v))
                else:
                    print("%s = %.12g" % (k, rates.compute(k, v)))
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                die("无法复算：" + str(exc))
        elif k == "grim":
            ok, near = mathx.grim(v[0], int(v[1]), int(v[2]) if len(v) > 2 else 1)
            print("均值 %s，n=%s：%s（最近的可能值 %.6g）%s" % (v[0], v[1], "可能" if ok else "不可能", near, "" if mathx.grim_testable(v[0], int(v[1]), int(v[2]) if len(v) > 2 else 1) else "；样本太大，此检验无分辨力"))
        elif k == "grimmer":
            print("均值 %s、SD %s、n=%s：%s" % (v[0], v[1], v[2], "可能" if mathx.grimmer(v[0], v[1], int(v[2])) else "不可能"))
        elif k == "p":
            f = {"t": lambda x, d: mathx.p_t(x, d), "F": mathx.p_f, "chi2": mathx.p_chi2, "r": mathx.p_r, "z": mathx.p_z}[v[0]]
            print(("右尾" if v[0] in ("F", "chi2") else "双侧") + " p = %.6g" % f(*map(float, v[1:])))
        elif k == "group":
            lo, hi = mathx.two_group(v[0], v[1], int(v[2]), v[3], v[4], int(v[5]))
            df = int(v[2]) + int(v[5]) - 2
            print("|t| 在 %.4g–%.4g 之间（F 为其平方：%.4g–%.4g），p 约 %.3g–%.3g" % (lo, hi, lo * lo, hi * hi, mathx.p_t(hi, df), mathx.p_t(lo, df)))
        elif k == "acc":
            n = int(v[1])
            x, h = float(v[0]) / 100, mathx.half(v[0]) / 100
            near = round(x * n)
            print("%s%% 在 N=%d 上%s（最近 %d/%d = %.6g%%）%s" % (v[0], n, "可能" if abs(near / n - x) <= h else "不可能出现", near, n, 100 * near / n, "；若是多种子/多折平均则不适用" if abs(near / n - x) > h else ""))
        elif k == "f1":
            p, r = map(float, v)
            if p + r == 0:
                die("P + R 为零，请核对评测的零分母约定")
            print("F1 = %.6g" % (2 * p * r / (p + r)))
        elif k == "delta":
            o, n = map(float, v)
            print("绝对差 %.6g；相对变化 %s" % (n - o, "%.4g%%" % (100 * (n - o) / o) if o else "未定义（基线为零）"))
    except (IndexError, ValueError, KeyError, TypeError):
        die("用法：grim 均值 n [条目数] | grimmer 均值 SD n | p t|F|chi2|r|z 统计量 [df1 df2] | group m1 s1 n1 m2 s2 n2 | acc 准确率%% N | f1 P R | delta 旧 新")


def main():
    for s in (sys.stdout, sys.stderr):                       # Windows consoles are often not UTF-8
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=".paper-tiger", help="审计目录（默认 ./.paper-tiger）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, *args):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        p.add_argument("--out", default=argparse.SUPPRESS)
        for names, kw in args:
            p.add_argument(*names, **kw)
    paper = (["--paper"], dict(type=Path, action="append", help="指定稿件（默认自动识别）"))
    cmd("sniff", sniff, (["target"], {}), paper)
    cmd("poke", poke, (["target"], {}), paper,
        (["--stage"], dict(choices=report.STAGES, default="combined", help="public 初查 → internal 核验 → recheck 复查；默认 combined 混合扫描")),
        (["--include"], dict(type=Path, action="append", help="公开附件文件或目录，可重复")),
        (["--package"], dict(action="store_true", help="确认整个目标目录均为拟公开材料")), (["--rebind"], dict(action="store_true", help="确认同一论文目录移动或改名后沿用原台账")), (["--field"], dict(help="你判定的学科，逗号分隔")), (["--evidence"], dict(type=Path, action="append", help="内部证据文件或目录，可重复")),
        (["--only"], dict(help=",".join(LANES))), (["--preview-refs"], dict(action="store_true", help="离线预览收件方、条数及查询字段")), (["--online"], dict(action="store_true", help="联网核验引用（只发送被引文献的 DOI/标题）")),
        (["--integer"], dict(action="store_const", const=True, help="表中均值来自整数评分/计数，强制做 GRIM")),
        (["--max-images"], dict(type=int, default=60)), (["--top"], dict(type=int, default=12)))
    cmd("show", show, (["ids"], dict(nargs="+")))
    cmd("add", add, (["--title"], dict(required=True)), (["--where"], dict(required=True, action="append")), (["--observed"], dict(required=True, action="append")), (["--why"], dict(required=True)),
        (["--benign"], dict(action="append")), (["--verify"], {}), (["--strength"], dict(choices=core.STRENGTH, default="medium")))
    cmd("judge", judge, (["ids"], dict(nargs="*")), (["--status"], {}), (["--impact"], {}), (["--why"], {}), (["--evidence"], dict(action="append")), (["--figure"], dict(action="append", help="核验附图（svg/png/jpg/webp），格式 路径 或 路径::说明，可重复")), (["--refute"], {}), (["--fix"], {}), (["--title"], dict(help="报告里用的具体标题")),
        (["--review"], dict(action="append", nargs=3, metavar=("REF", "SCOPE", "QUOTE"), help="原件定位、口径和原文，可重复")),
        (["--file"], dict(help="JSON 数组，批量判读")), (["--base"], dict(default=".", help="证据相对路径的起点")))
    cmd("roar", roar, (["--lang"], dict(choices=report.LANGS, default="zh", help="报告语言（默认 zh，可选 en）")))
    cmd("diff", diff, (["old"], {}), (["new"], {}), (["--top"], dict(type=int, default=20)))
    cmd("seal", seal, (["paths"], dict(nargs="+")), (["--note"], dict(default="")))
    cmd("verify", verify)
    cmd("calc", calc, (["what"], dict(choices=["grim", "grimmer", "p", "group", "acc", "f1", "delta", "rates", "rounded", "ratio", "gap", "rate", "diff", "product", "divide", "sum", "mean", "t"])), (["values"], dict(nargs="+")))
    a = ap.parse_args()
    try:
        a.fn(a)
    except (ValueError, OSError) as exc:
        die(str(exc))


if __name__ == "__main__":
    main()
