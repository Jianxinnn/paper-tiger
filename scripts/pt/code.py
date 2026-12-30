"""Research-code smells, with an eye on what AI coding assistants leave behind."""
import ast
import re
from collections import defaultdict
from pathlib import Path

from . import methods, tables
from .core import finding, rel, walk

RESULT = re.compile(r"(^|_)(acc\w*|auc|auroc|f1|score\w*|metric\w*|result\w*|loss\w*|bleu|rouge|map|miou|psnr|ssim|rmse|mae|perf\w*|"
                    r"measure\w*|signal|intensit\w*|expression|concentration|viability|survival|yield|absorbance|treated|treatment|control|ctrl|patient\w*|observed|experimental)(_|$|\d)", re.I)
RAND = re.compile(r"\b(np|numpy)\.random\.(rand|randn|normal|uniform|random|choice|poisson|lognormal|random_sample)\b|\brandom\.(random|gauss|uniform|normalvariate)\b|"
                  r"\b(rng|gen\w*)\.(normal|uniform|random|poisson|lognormal)\b|\btorch\.(rand|randn)\b")
FAKE = re.compile(r"\b(placeholder|dummy|mock(ed)?|fake|made[- ]?up|hard-?coded|for demo\w*|demonstration purposes|simulat\w+ (data|results?|values?)|synthetic (data|results?)|"
                  r"replace with (real|actual)|in a real (implementation|scenario)|TODO.{0,30}(real|actual|result|data))\b|占位|示例数据|模拟数据|假数据|临时数据|待替换|编一", re.I)
SAVE = re.compile(r"\.to_csv|\.to_excel|savefig|json\.dump|np\.savez?|\.write\(|writer\.writerow|write\.csv|ggsave|saveas", re.I)
SEEDS = re.compile(r"(?:seed\w*\s*\(\s*|random_state\s*=\s*|seed\s*=\s*|default_rng\s*\(\s*|RandomState\s*\(\s*|rng\s*\(\s*)(\d{1,10})", re.I)
CODE = {".py", ".ipynb", ".r", ".m", ".jl", ".rmd"}
FITS = {"fit_transform", "fit_resample", "fit"}
PREP = re.compile(r"scal|normal|standard|minmax|pca|select|kbest|imput|smote|adasyn|sampl|encod|vectoriz|tfidf|combat|rfe|lasso", re.I)

METRIC = re.compile(r"(^|_)(acc|accuracy|auc|auroc|f1|precision|recall|bleu|rouge|miou|psnr|ssim|score)(_|$|\d)", re.I)
SCORER = re.compile(r"eval|scor|metric|accura|auc|f1|predict|measure|benchmark", re.I)
SETTING = re.compile(r"weight|thresh|coef|lambda|target|goal|min|max|cfg|config|args|param|opt|default", re.I)
HARMLESS = re.compile(r"jitter|init|weight|perm|boot|null|noise|mask|latent", re.I)
MISSING = re.compile(r"exists\s*\(|is_file\s*\(|isfile\s*\(|\b(df|data\w*|results?|scores?|labels?)\s+is\s+None|\.empty\b", re.I)
ON_DISK = re.compile(r"exists\s*\(|is_file\s*\(|isfile\s*\(", re.I)
LOAD = re.compile(r"\b(pickle|joblib|np|numpy|json|torch)\.load\(|\bread_(csv|pickle|parquet|json|excel)\(", re.I)
WHOLE = re.compile(r"\.?\b(mean|min)\(.*/.*\b(std|max)\(|\bfillna\(.*\.(mean|median|mode)\(", re.I | re.S)
PER_ROW = re.compile(r"train|groupby|axis\s*=\s*-?1\b|dim\s*=\s*-?1\b|\.(mean|std|min|max)\(\s*-?1\s*[,)]", re.I)
PLOTS = {"plot", "bar", "barh", "errorbar", "scatter", "boxplot", "violinplot"}
LOGS = re.compile(r"^(print|warn|warning|debug|info|error|exception|log)$")


def source(path):
    if path.suffix.lower() == ".ipynb":
        out = []
        for c in tables.notebook_cells(path):
            out.append("".join(c.get("source", [])))
        return "\n".join("" if re.match(r"\s*[%!]", x) else x for x in "\n".join(out).splitlines())
    return tables.read_text_file(path)


def seeds_in(files):
    out = set()
    for f in files:
        try:
            out |= {int(x) for x in SEEDS.findall(source(f))}
        except OSError:
            pass
    return out


def files_in(paths):
    return [f for p in paths for f in walk(p) if f.suffix.lower() in CODE]


def name_of(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        inner = node.slice
        return str(inner.value) if isinstance(inner, ast.Constant) and isinstance(inner.value, str) else name_of(node.value)
    return ""


def check(paths, root, papers=()):
    out, notes, gaps = [], [], []
    settings = defaultdict(dict)
    files = files_in(paths)
    scanned = 0
    for f in files:
        name = rel(f, root)
        if re.search(r"(^|/)(tests|examples?)/|(^|/)conftest\.py$", name.replace("\\", "/")):
            continue
        src = source(f)
        if not src.strip():
            continue
        scanned += 1
        lines = src.splitlines()
        hits = {}

        def hit(kind, ln, extra=""):
            hits.setdefault(kind, []).append("L%d: %s%s" % (ln, lines[ln - 1].strip()[:150] if 0 < ln <= len(lines) else "", extra))
        for i, line in enumerate(lines, 1):
            m = FAKE.search(line)
            if m and (SAVE.search(src) or RESULT.search(src)):
                hit("fake", i)
        if f.suffix.lower() in (".py", ".ipynb"):
            try:
                tree = ast.parse(src)
                _python(tree, src, hit)
                for key, node in methods.python_settings(tree):
                    if not isinstance(node, ast.Constant):
                        continue
                    if key in methods.PARAMS and type(node.value) in (int, float):
                        settings[methods.PARAMS[key]].setdefault(node.value, []).append("%s:%d" % (name, node.lineno))
                    if key == "f1" and node.value in ("micro", "macro", "weighted", "binary"):
                        settings["f1"].setdefault(node.value, []).append("%s:%d" % (name, node.lineno))
            except SyntaxError:
                gaps.append("代码无法解析，仅检查文本：" + name)
        else:
            for i, line in enumerate(lines, 1):
                m = re.match(r"\s*([\w.$]+)\s*(?:<-|=)\s*.*\b(rnorm|runif|randn|rand|normrnd|rpois)\s*\(", line)
                if m and RESULT.search(m[1].split("$")[-1]):
                    hit("random_result", i)
        for kind, obs in hits.items():
            title, why, benign, verify, strength = RULES[kind]
            out.append(finding("code", kind, title, name, obs, why, benign, verify, strength, key=name + kind))
        if f.suffix.lower() == ".ipynb":
            out += _notebook(f, name)
    if scanned:
        notes.append("代码：静态检查 %d 个文件，跳过 %d 个空文件或测试示例" % (scanned, len(files) - scanned))
    more, compared = methods.check(papers, paths, root, settings, gaps)
    if compared:
        notes.append("方法：已比对 %s 的静态值，未验证实际运行" % "、".join(compared))
    return out + more, notes, gaps


RULES = {
    "random_result": ("随机数被赋给像“结果/测量值”的变量", "须核实是否为披露的模拟值，以及是否进入实际结果",
                      ["本来就是模拟研究或零假设分布", "作图抖动、初始化、自助法抽样"], "沿变量往下追：它最终写进了哪个文件、哪张图", "strong"),
    "fallback": ("出错或缺数据时，悄悄换成随机/常数结果", "数据没读到、指标没算出时，程序不报错而是给出一个像样的数", ["默认值只用于界面展示"],
                 "让异常直接抛出，重跑后比对结果是否变化", "strong"),
    "cache": ("结果优先从已有缓存读取", "代码或数据改过后，图表可能仍在用旧结果", ["缓存键已包含数据和配置版本", "每次正式运行前都会清空"],
              "在副本里移走缓存后重跑，比对图表数字是否变化", "weak"),
    "fake": ("代码里留有占位、模拟或示例数据的字样", "这些字样旁边的数据若没被替换，会原样进入结果", ["仅出现在单元测试或教程里", "论文本身就研究合成数据"], "确认该分支在正式运行中没有执行，然后删掉", "medium"),
    "leak_fit": ("划分训练/测试集之前就做了拟合类预处理", "如果训练使用了该预处理结果，测试集信息可能影响评估", ["之后又在训练集上重新拟合", "只用于可视化"],
                 "把预处理放进 Pipeline，只在训练折上 fit，重跑全部指标", "strong"),
    "fit_test": ("在测试数据上做了 fit", "测试集参与了参数估计", ["变量名叫 test 但其实是验证集"], "改为只 transform，重跑指标", "strong"),
    "target_feature": ("目标列也出现在输入特征中", "模型可能直接读到了需要预测的标签",
                       ["后续明确去掉该列", "仅作为对照或调试分支"], "沿变量追到实际训练矩阵，核实特征清单与运行记录", "medium"),
    "test_validation": ("测试数据被用作训练期间的验证输入", "若据此早停或选模，独立评估可能失效",
                        ["只记录指标，未据此作选择", "变量实际指向验证集"], "查回调、早停和保存条件，核对实际样本清单", "medium"),
    "test_select": ("用测试集挑选模型或轮次", "若该变量确为测试集且这条路径被执行，选模过程使用了测试集", ["变量名叫 test 但其实是验证集"], "改用验证集选择，测试集只评估一次", "strong"),
    "seed_pick": ("可能在多个种子里挑了最好的一个", "只报最优种子会夸大效果", ["同时报告了均值和标准差"], "报告全部种子的均值±标准差和种子数", "medium"),
    "nudge": ("对结果做了手工加减、缩放或加噪", "指标在输出前被改动过", ["单位换算（×100）", "标签平滑等训练技巧"], "删除该操作，或在 Methods 里说明理由", "strong"),
    "swallow": ("评测或读数据时吞掉了异常", "失败的样本被静默丢弃，报告的 n 与实际不符", ["清理临时文件等无关操作"], "记录并报告失败样本数", "medium"),
    "typed_results": ("结果数字是手写进代码的", "手填数字没有来源可追，也不会随重跑更新", ["引用他人论文的基线（应注明出处）", "超参数网格"], "改为从结果文件读取，并保留生成它的命令", "weak"),
}


def uses_test(x):
    return any(re.search(r"(^|_)test($|_)", n.id, re.I) for n in ast.walk(x) if isinstance(n, ast.Name))


def plausible(n):
    """A constant that could pass for a real score. 0, 1 and NaN usually read as failure markers."""
    return isinstance(n, ast.Constant) and isinstance(n.value, float) and n.value not in (0.0, 1.0)


def fake_scores(n):
    return isinstance(n, ast.Dict) and any(isinstance(k, ast.Constant) and isinstance(k.value, str) and METRIC.search(k.value) and not SETTING.search(k.value)
                                           and plausible(v) for k, v in zip(n.keys, n.values))


def floats(n):
    return isinstance(n, (ast.List, ast.Tuple)) and sum(isinstance(x, ast.Constant) and isinstance(x.value, float) for x in n.elts) >= 4


def _python(tree, src, hit):
    text = lambda n: ast.get_source_segment(src, n) or ""
    scopes, splits, fits = {tree: tree}, defaultdict(list), []
    assigned = {n.value: {v.id for v in ast.walk(n.targets[0]) if isinstance(v, ast.Name)}
                for n in ast.walk(tree) if isinstance(n, ast.Assign)}
    columns = defaultdict(dict)
    typed = {(v, n.lineno) for n, vs in ((n, assigned[n.value]) for n in ast.walk(tree) if isinstance(n, ast.Assign) and floats(n.value)) for v in vs}
    for node in ast.walk(tree):
        scope = scopes[node]
        for child in ast.iter_child_nodes(node):
            scopes[child] = node if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)) else scope
        if isinstance(node, ast.Assign):
            val, names = node.value, [name_of(t) for t in node.targets]
            seg = text(val)
            if isinstance(val, ast.Subscript) and isinstance(val.value, ast.Name):
                key = (scope, val.value.id)
                if names[0] in ("X", "x", "features") and isinstance(val.slice, ast.List):
                    fields = {e.value for e in val.slice.elts if isinstance(e, ast.Constant)}
                    columns[key]["features"] = (fields, node.lineno)
                if names[0] in ("y", "target", "labels") and isinstance(val.slice, ast.Constant):
                    columns[key]["target"] = (val.slice.value, node.lineno)
            if any(RESULT.search(n) for n in names):
                if RAND.search(seg) and not re.search(r"jitter|init|weight|perm|boot|null|noise_model", seg + " ".join(names), re.I):
                    hit("random_result", node.lineno)
                if isinstance(val, (ast.List, ast.Dict)):
                    nums = [n.value for n in ast.walk(val) if isinstance(n, ast.Constant) and isinstance(n.value, float)]
                    if len(nums) >= 4:
                        hit("typed_results", node.lineno, "（%d 个小数）" % len(nums))
                if isinstance(val, ast.BinOp) and isinstance(val.op, (ast.Add, ast.Sub, ast.Mult)) and isinstance(val.right, ast.Constant) \
                        and isinstance(val.right.value, float) and name_of(val.left) in names and (0 < val.right.value < 1.5) and val.right.value not in (0.5, 0.01):
                    hit("nudge", node.lineno)
            if any(re.search(r"best", n, re.I) for n in names) and re.search(r"\b(arg)?max\(", seg):
                if re.search(r"seed", seg, re.I):
                    hit("seed_pick", node.lineno)
                if uses_test(val):
                    hit("test_select", node.lineno)
            if WHOLE.search(seg) and not PER_ROW.search(seg):
                fits.append((scope, node.lineno, assigned[val]))
        elif isinstance(node, ast.AugAssign) and RESULT.search(name_of(node.target)):
            seg = text(node.value)
            if RAND.search(seg) or (isinstance(node.value, ast.Constant) and isinstance(node.value.value, float) and isinstance(node.op, (ast.Add, ast.Mult)) and 0 < node.value.value < 1.5):
                hit("nudge", node.lineno)
        elif isinstance(node, ast.Call):
            fn = name_of(node.func)
            if fn == "get" and isinstance(node.func, ast.Attribute) and len(node.args) == 2 and isinstance(node.args[0], ast.Constant) \
                    and METRIC.search(str(node.args[0].value)) and plausible(node.args[1]) and not SETTING.search(text(node.func.value) + str(node.args[0].value)):
                hit("fallback", node.lineno)
            if fn in PLOTS and node.args:
                y = node.args[1] if len(node.args) > 1 else node.args[0]
                for v, ln in sorted(typed):
                    if isinstance(y, ast.Name) and y.id == v and ln < node.lineno and not RESULT.search(v):
                        hit("typed_results", ln, "  ← 直接画进 L%d 的图" % node.lineno)
                if floats(y):
                    hit("typed_results", node.lineno)
            if fn in ("train_test_split", "random_split", "cross_val_score", "cross_validate", "cross_val_predict") or (fn == "split" and isinstance(node.func, ast.Attribute) and re.search(r"fold|kf|cv|split", text(node.func.value), re.I)):
                splits[scope].append((node.lineno, {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}))
            if fn in FITS and isinstance(node.func, ast.Attribute):
                if any(kw.arg in ("eval_set", "validation_data") and uses_test(kw.value) for kw in node.keywords):
                    hit("test_validation", node.lineno)
                inputs = node.args[:2] + [kw.value for kw in node.keywords if kw.arg in ("x", "X", "y")]
                if any(uses_test(x) for x in inputs):
                    hit("fit_test", node.lineno)
                elif inputs and PREP.search(text(node.func.value)) and not re.search(r"train|tr\b|\[.*idx", text(inputs[0]), re.I):
                    variables = assigned.get(node) if fn != "fit" else None
                    fits.append((scope, node.lineno, variables or {name_of(inputs[0])}))
        elif isinstance(node, ast.ExceptHandler):
            body = "\n".join(text(n) for n in node.body)
            if RAND.search(body) or any(isinstance(n, ast.Assign) and any(RESULT.search(name_of(t)) for t in n.targets) and any(isinstance(c, ast.Constant) and isinstance(c.value, float) for c in ast.walk(n.value)) for n in node.body):
                hit("fallback", node.body[0].lineno)
            elif any(fake_scores(n.value) or isinstance(n, ast.Return) and plausible(n.value) and SCORER.search(getattr(scope, "name", ""))
                     for n in node.body if isinstance(n, (ast.Assign, ast.Return))):
                hit("fallback", node.body[0].lineno)
            elif all(isinstance(n, (ast.Pass, ast.Continue)) for n in node.body):
                hit("swallow", node.lineno)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            for t in node.body:
                if isinstance(t, ast.Try) and re.search(r"\.append\(|\+=", "\n".join(text(n) for n in t.body)):
                    for h in t.handlers:
                        if any(isinstance(n, ast.Expr) for n in h.body) and all(isinstance(n, (ast.Pass, ast.Continue)) or isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                                                                             and LOGS.match(name_of(n.value.func)) for n in h.body):
                            hit("swallow", h.lineno)
        elif isinstance(node, ast.If):
            cond = text(node.test)
            body = "\n".join(text(n) for n in node.body)
            if MISSING.search(cond):
                for n in node.body + node.orelse:
                    if isinstance(n, (ast.Assign, ast.Return)) and RAND.search(text(n)) and not HARMLESS.search(text(n)):
                        hit("fallback", n.lineno)
            if ON_DISK.search(cond) and LOAD.search(body):
                kept = [name_of(x) for n in node.body if isinstance(n, ast.Assign) for x in n.targets]
                back = any(isinstance(n, ast.Return) for n in node.body) and SCORER.search(getattr(scope, "name", ""))
                if back or (node.orelse and any(re.search(r"result|metric|score", x, re.I) for x in kept)):
                    hit("cache", node.lineno)
            if re.search(r"test\w*\s*(>|<|>=|<=)\s*\w*best|best\w*\s*(<|>|<=|>=)\s*\w*test", cond, re.I) and re.search(r"best|save|state_dict", body, re.I):
                hit("test_select", node.lineno)
    for selection in columns.values():
        if "features" in selection and "target" in selection:
            fields, ln = selection["features"]
            label, at = selection["target"]
            if label in fields:
                hit("target_feature", ln, "  ← 目标列在 L%d" % at)
    for scope, ln, inputs in fits:
        for at, variables in sorted(splits[scope], key=lambda x: x[0]):
            if ln < at and inputs & variables:
                hit("leak_fit", ln, "  ← 划分在 L%d" % at)
                break


def _notebook(path, name):
    order = [c.get("execution_count") for c in tables.notebook_cells(path)]
    ran = [x for x in order if x]
    if len(ran) > 2 and ran != sorted(ran):
        return [finding("code", "nb_order", "Notebook 的执行顺序与书写顺序不一致", name, "执行序号：%s" % ran[:30], "从头运行可能得不到现在的结果",
                        ["只是反复调试了某个单元"], "重启内核、全部重跑，对比输出", "medium", key=name + "order")]
    return []
