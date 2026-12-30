"""Check explicit study manifests. Never print participant identifiers or raw labels."""
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from . import tables
from .core import finding

IDS = {"biological_id", "patient_id", "subject_id", "participant_id", "sample_id", "donor_id", "user_id", "session_id",
       "video_id", "group_id", "animal_id", "specimen_id", "source_id", "file_hash", "sha256",
       "患者编号", "受试者编号", "样本编号", "供体编号", "用户编号", "原始文件哈希"}
SPLITS = {"train": "train", "training": "train", "训练集": "train", "test": "test", "testing": "test",
          "测试集": "test", "validation": "val", "valid": "val", "val": "val", "dev": "val", "验证集": "val"}
MISSING = {"", "na", "n/a", "nan", "none", "null", "unknown", "未知", "-"}


def header(row):
    names = [re.sub(r"[^\w]+", "_", s.strip().lower()).strip("_") for s in row]
    counts = Counter(names)
    return {key: i for i, key in enumerate(names) if key and counts[key] == 1}


def column(cols, *choices):
    return next((cols[k] for k in choices if k in cols), None)


def value(row, i):
    v = row[i].strip() if i is not None and i < len(row) else ""
    return "" if v.lower() in MISSING else v


def _parse_time(s):
    """Parse ISO-8601 or unambiguous slash date/datetime strings; return (dt, has_time)."""
    if not s:
        raise ValueError
    norm = s.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(norm)
        return dt, len(s.strip()) > 10
    except ValueError:
        pass
    for fmt, has_time in (("%Y/%m/%d %H:%M:%S", True), ("%Y/%m/%d %H:%M", True), ("%Y/%m/%d", False)):
        try:
            return datetime.strptime(s.strip(), fmt), has_time
        except ValueError:
            continue
    raise ValueError


def partition(file):
    path = Path(file)
    m = re.fullmatch(r"(?:(.+)[_-])?(train|training|test|testing|val|valid|validation|dev)", path.stem.lower())
    if m:
        return str(path.parent / (m[1] or "split")), SPLITS[m[2]]
    return file, None


def check(sheets):
    seen, hits, partitions = {}, defaultdict(list), defaultdict(set)
    notes, gaps, out = [], [], []
    manifests, predicted = {}, {}
    for sh in sheets:
        if len(sh.rows) < 2:
            continue
        cols = header(sh.rows[0])

        src = sh.label()
        family, fixed = partition(sh.file)
        split = column(cols, "split", "partition", "subset", "集合", "划分")
        units = sorted(IDS.intersection(cols))
        if split is not None and not units:
            gaps.append(src + "：有划分列但缺少可识别的对象标识，无法比较交集")
        study = family if fixed else src
        scope = [cols[k] for k in ("dataset", "version", "run", "seed", "fold", "repeat", "数据集", "折") if k in cols]
        sample, label = column(cols, "sample_id", "样本编号"), column(cols, "y_true", "label", "target", "标签")
        available = column(cols, "feature_available_at", "feature_time", "特征可用时间")
        cutoff = column(cols, "prediction_time", "cutoff_time", "预测时间")
        batch, group = column(cols, "batch", "batch_id", "批次"), column(cols, "condition", "arm", "group", "分组")
        events, total = column(cols, "n_events", "event_count", "事件数"), column(cols, "n_total", "total_n", "总人数")
        bio, tech, reported = cols.get("biological_id"), cols.get("technical_id"), cols.get("reported_n")
        replicates = defaultdict(list)
        labels, batches = {}, defaultdict(set)
        if (available is None) != (cutoff is None):
            gaps.append(src + "：缺特征可用时间或预测时点，未核对时间顺序")
        if not units and available is None and batch is None and events is None:
            continue
        expected = Path(sh.file).stem.lower() in ("split", "splits", "manifest", "test", "test_ids")
        prediction = column(cols, "y_pred", "predicted_label", "pred_label", "预测标签")
        skipped = 0
        for n, row in enumerate(sh.rows[1:], 2):
            if not any(row):
                continue
            where = "%s 第%d行" % (src, n)
            role = SPLITS.get(value(row, split).lower()) if split is not None else fixed
            context = tuple(value(row, i) for i in scope)
            if role:
                for unit in units:
                    v = value(row, cols[unit])
                    if not v or not all(context):
                        skipped += 1
                        continue
                    partitions[study, unit, context].add(role)
                    key = (study, context, unit, v)
                    old, at = seen.setdefault(key, (role, where))
                    if old != role:
                        hits["split_overlap", study, unit].append("%s (%s) ↔ %s (%s)" % (at, old, where, role))
            elif split is not None:
                skipped += 1
            sid, y = value(row, sample), value(row, label)
            if sid and not scope and (role == "test" or (split is None and not fixed and prediction is not None)):
                if prediction is not None:
                    predicted.setdefault(src, set()).add(sid)
                elif expected:
                    manifests.setdefault(src, set()).add(sid)
            if sid and y:
                old, at = labels.setdefault((context, sid), (y, where))
                if old != y:
                    hits["label_conflict", src, "sample_id"].append(at + " ↔ " + where)
            if available is not None and cutoff is not None:
                try:
                    a, ta = _parse_time(value(row, available))
                    b, tb = _parse_time(value(row, cutoff))
                    if ta != tb or bool(a.tzinfo) != bool(b.tzinfo):
                        skipped += 1
                        continue
                    if a > b:
                        hits["future_feature", src, "时间"].append(where)
                except (ValueError, TypeError):
                    skipped += 1
            b, g = value(row, batch), value(row, group)
            if b and g:
                batches[b].add(g)
            if bio is not None and tech is not None and reported is not None:
                replicates[context, g].append((n, value(row, bio), value(row, tech), value(row, reported)))
            a, t = value(row, events), value(row, total)
            if a.isdecimal() and t.isdecimal() and int(a) > int(t):
                hits["event_count", src, "事件数"].append("%s：%s > %s" % (where, a, t))
        for rows in replicates.values():
            n_bio = len({r[1] for r in rows})
            if (n_bio < len(rows) and all(b and t and reported_n == str(len(rows)) for _, b, t, reported_n in rows)
                    and len({(r[1], r[2]) for r in rows}) == len(rows)):
                hits["replicate_unit", src, "n"].append("第%d行所在组：%d 个生物单位，%d 条技术记录，报告 n=%d" %
                                                       (rows[0][0], n_bio, len(rows), len(rows)))
        if skipped:
            gaps.append("%s：%d 项标识、划分或时间缺失或无法解析" % (src, skipped))
        if len(batches) >= 2 and all(len(gs) == 1 for gs in batches.values()) and len(set.union(*batches.values())) > 1:
            hits["batch_confounded", src, "批次"].append("%d 个批次内均只有一种分组，请核对批次与组别交叉表" % len(batches))

    if len(manifests) == len(predicted) == 1:
        src, expected_ids = next(iter(manifests.items()))
        dest, observed_ids = next(iter(predicted.items()))
        notes.append("测试清单与预测表：%d / %d 个标识在两表均出现" % (len(expected_ids & observed_ids), len(expected_ids)))
        if expected_ids != observed_ids:
            out.append(finding("data", "prediction_coverage", "测试清单与预测表样本不一致", [src, dest],
                               "按 sample_id 比对，缺 %d 个，多 %d 个" % (len(expected_ids - observed_ids), len(observed_ids - expected_ids)),
                               "若预测失败或遗漏的样本未进入分母，准确率可能偏高",
                               ["不同版本或子任务", "预先规定的排除标准"],
                               "核对样本清单、排除日志及失败分母，按实际约定重算"))
    elif manifests and predicted:
        gaps.append("多份测试清单或预测表，请按运行编号核对样本覆盖")
    for (study, unit, _), roles in partitions.items():
        if len(roles) < 2:
            gaps.append("%s：%s 在该划分内不足两个集合，无法比较交集" % (study, unit))
        else:
            notes.append("%s：按 %s 核对 %s 划分" % (study, unit, "/".join(sorted(roles))))
    for (kind, src, field), obs in hits.items():
        title, why, benign, verify = RULES[kind]
        out.append(finding("data", kind, title + "（%s）" % field, src, obs,
                           why + "，共 %d 处候选" % len(obs), [benign], verify, "medium", key=src + "|" + field))
    return out, list(dict.fromkeys(notes)), list(dict.fromkeys(gaps))


RULES = {
    "split_overlap": ("同一标识跨数据划分", "若目标是泛化到未见对象，评估可能偏乐观",
                      "各文件独立编号，或任务允许已见对象的后续预测", "对照原始 ID 映射、折号和实际加载清单，按独立单位重算"),
    "label_conflict": ("同一样本对应多个标签", "结果依赖标签版本",
                       "多标注者、多任务、不同时间点或标签修订", "追溯标注记录、合并键和定稿使用的标签"),
    "future_feature": ("特征可用时间晚于预测时间", "前瞻预测可能使用了未来信息",
                       "字段是导出时间，或研究任务是回顾性分析", "核对时间定义、时区和实际入模特征，按预测时点截断后重算"),
    "batch_confounded": ("批次与分组未交叉", "在含批次固定效应的模型中组别效应可能无法单独识别",
                         "按独立批次分配处理，推断单位就是批次", "检查批次级独立重复与设计矩阵，核对推断单位"),
    "replicate_unit": ("报告样本量与技术记录条数相同", "若技术重复作为独立样本，精度可能被高估",
                       "报告的是读数总量，推断已按独立单位建模", "核对分配单位、误差线、聚合与模型自由度"),
    "event_count": ("事件数大于总人数", "按每人至多一次事件解释时分母不符",
                    "统计了复发事件或多次访问", "核实分母是人数、人次还是人时，再核对风险或发生率"),
}


def predictions(sheet, pool, skipped):
    """Recompute unweighted, single-label accuracy on a complete sample manifest (single run or multi-fold/seed)."""
    if len(sheet.rows) < 2:
        return
    cols = header(sheet.rows[0])

    actual = column(cols, "y_true", "true_label", "label", "真实标签")
    pred = column(cols, "y_pred", "predicted_label", "pred_label", "预测标签")
    if actual is None or pred is None:
        return
    src = sheet.label()
    sample = column(cols, "sample_id", "样本编号")
    split = column(cols, "split", "partition", "subset", "划分", "集合")
    fixed = partition(sheet.file)[1]
    if sample is None or set(cols) & {"weight", "sample_weight", "权重"}:
        skipped.append(src + "（准确率需样本编号及无权重的评测）")
        return
    dims = [k for k in ("model", "dataset", "version") if k in cols]
    subdims = [k for k in ("fold", "seed", "run") if k in cols]
    groups = defaultdict(dict)
    for row in sheet.rows[1:]:
        if not any(row):
            continue
        role = SPLITS.get(value(row, split).lower()) if split is not None else fixed
        if role in ("train", "val"):
            continue
        group = tuple(value(row, cols[k]) for k in dims)
        sub = tuple(value(row, cols[k]) for k in subdims)
        sid, y, guess = (value(row, i) for i in (sample, actual, pred))
        continuous = any(tables.is_num(s) and not float(s).is_integer() for s in (y, guess))
        if (not sid or not y or not guess or sid in groups[group, sub] or (split is not None and not role)
                or not all(group) or not all(sub) or continuous):
            skipped.append(src + "（准确率存在缺项、重复样本或疑似连续预测，未重算）")
            return
        groups[group, sub][sid] = float(y) == float(guess) if tables.is_num(y) and tables.is_num(guess) else y == guess
    by_group = defaultdict(list)
    role = "test" if split is not None or fixed == "test" else ""
    for (group, sub), matches in groups.items():
        tag = " ".join("%s=%s" % pair for pair in zip(dims, group))
        subtag = " ".join("%s=%s" % pair for pair in zip(subdims, sub))
        correct, n = sum(matches.values()), len(matches)
        acc = correct / n
        source = " ".join(x for x in (src, tag, subtag, role, "表内准确率 %d/%d" % (correct, n)) if x)
        label = "accuracy " + role + " " + tag + (" single" if subdims else "")
        pool.add(acc, source, label)
        if subdims:
            by_group[group].append(acc)
    for group, accs in by_group.items():
        if len(accs) > 1:
            tag = " ".join("%s=%s" % pair for pair in zip(dims, group))
            source = " ".join(x for x in (src, tag, role, "表内平均准确率（%d 折/次）" % len(accs)) if x)
            pool.add(sum(accs) / len(accs), source, "mean accuracy " + role + " " + tag)
