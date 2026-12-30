"""Findings, run files and the append-only evidence ledger."""
import datetime
import hashlib
import json
import os
from pathlib import Path

STATUS = {
    "candidate": "待判读",
    "confirmed": "确认错误",
    "disclosure": "合理但披露不足",
    "insufficient": "证据不足",
    "cleared": "已排除误报",
}
IMPACT = {"core": "动摇核心结论", "supporting": "影响支撑结果", "peripheral": "仅影响边缘内容", "none": "不影响结论"}
STRENGTH = ("strong", "medium", "weak")
LANES = ("data", "stats", "refs", "code", "images", "trace", "read")


def sha(text, n=8):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:n]


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def finding(lane, check, title, where, observed, why, benign=(), verify="", strength="medium", key=None, bits=None, visual=None):
    """One lead. `key` must stay stable across revisions so that a recheck can match it."""
    where = [where] if isinstance(where, str) else list(where)
    if lane in ("stats", "refs") and key:
        key = where[0] + "|" + key
    f = {
        "id": "T-" + sha("|".join([lane, check, key or "|".join(where)])),
        "lane": lane, "check": check, "title": title, "where": where,
        "observed": [observed] if isinstance(observed, str) else list(observed),
        "why": why, "benign": list(benign), "verify": verify, "strength": strength,
    }
    if bits is not None:
        f["bits"] = round(bits, 1)
    if visual is not None:
        f["visual"] = visual
    f["snapshot"] = snapshot(f)
    return f


def snapshot(f):
    return sha(json.dumps([f["where"], f["observed"]], ensure_ascii=False), 12)


class Workspace:
    """Everything Paper Tiger writes lives here; source files are only ever read."""

    def __init__(self, root):
        self.root = Path(root).absolute()
        self.runs = self.root / "runs"
        self.ledger = self.root / "ledger.jsonl"

    def output(self, name):
        path = self.root / name
        if self.root.is_symlink() or path.is_symlink() or path.parent.is_symlink() or (path.is_file() and path.stat().st_nlink > 1):
            raise ValueError("审计输出不允许使用链接：" + str(path))
        return path

    def create(self):
        self.output("ledger.jsonl")
        self.output("runs")
        self.runs.mkdir(parents=True, exist_ok=True)
        gi = self.output(".gitignore")
        if not gi.exists():
            gi.write_text("# 未发表材料的审计痕迹，默认不进版本库\n*\n", encoding="utf-8")
        return self

    # ---- ledger -------------------------------------------------------
    def events(self):
        if not self.ledger.exists():
            return []
        return [json.loads(x) for x in self.ledger.read_text(encoding="utf-8").splitlines() if x.strip()]

    def append(self, kind, payload):
        self.create()
        ev = self.events()
        body = {"seq": len(ev) + 1, "ts": now(), "kind": kind, "payload": payload,
                "prev": ev[-1]["hash"] if ev else "0" * 64}
        body["hash"] = self._hash(body)
        with open(self.ledger, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(body, ensure_ascii=False) + "\n")
        return body

    @staticmethod
    def _hash(body):
        core = {k: body[k] for k in ("seq", "ts", "kind", "payload", "prev")}
        return hashlib.sha256(json.dumps(core, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def check_chain(self):
        prev, bad = "0" * 64, []
        for i, e in enumerate(self.events(), 1):
            if not isinstance(e, dict) or not {"seq", "ts", "kind", "payload", "prev", "hash"} <= e.keys():
                return bad + [i]
            if e["seq"] != i or e["prev"] != prev or e["hash"] != self._hash(e):
                bad.append(i)
            prev = e["hash"]
        return bad

    # ---- runs ---------------------------------------------------------
    def run_files(self):
        return sorted(self.runs.glob("*.json")) if self.runs.exists() else []

    def check_archive(self):
        if self.check_chain():
            raise ValueError("台账校验失败，请恢复原始审计目录")
        runs = [e["payload"] for e in self.events() if e["kind"] == "run"]
        if len(runs) != len(self.run_files()):
            raise ValueError("历史轮次文件缺失或未登记")
        for entry, path in zip(runs, self.run_files()):
            if path.name != "%04d.json" % entry["run"] or changed(path, entry["sha256"]):
                raise ValueError("历史轮次已变化：" + path.name)
            if entry.get("provenance") and changed(self.root / "provenance" / path.name, entry["provenance"]):
                raise ValueError("历史溯源已变化：" + path.name)

    def save_run(self, run, provenance=()):
        self.create()
        n = len(self.run_files()) + 1
        run["run"] = n
        path = self.output("runs/%04d.json" % n)
        latest = self.output("provenance.json")
        archive = self.output("provenance/" + path.name)
        archive.parent.mkdir(exist_ok=True)
        content = json.dumps(provenance, ensure_ascii=False, indent=1)
        archive.write_text(content, encoding="utf-8")
        latest.write_text(content, encoding="utf-8")
        path.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        self.append("run", {"run": n, "sha256": file_sha(path), "provenance": file_sha(archive), "lanes": run["lanes"], "findings": len(run["findings"])})
        return path

    def load_run(self, n=-1):
        files = self.run_files()
        if not files:
            return None
        try:
            return json.loads(files[n].read_text(encoding="utf-8"))
        except IndexError:
            return None

    def merged(self):
        """Author view. Absence from a later scan is not a disposition."""
        self.check_archive()
        run = self.load_run()
        if not run:
            return None, [], {}
        events = self.events()
        history, judged = {}, {}
        previous = {}
        stages, stage_runs = {}, {}
        public_changed = any(changed(path, digest) for path, digest in run.get("public_files", {}).items())
        if public_changed:
            run["unchecked"].append("冻结的公开材料已经改变，请重新扫描")

        n = 0
        for event in events:
            item, kind = event["payload"], event["kind"]
            if kind == "run":
                n = item["run"]
                batch = self.load_run(n - 1)
                stages[batch.get("stage", "combined")] = "第%d轮%s" % (n, "" if batch["lanes"] else "（无有效覆盖）")
                stage_runs[batch.get("stage", "combined")] = n if batch["lanes"] else 0
                for f in batch["findings"]:
                    history[f["id"]] = f
                    if n == run["run"] - 1:
                        previous[f["id"]] = f
            elif kind == "add":
                history[item["id"]] = item
            elif kind == "judge":
                judged[item["id"]] = dict(item, ts=event["ts"], run=n)
        run["stage_runs"] = stage_runs
        if run.get("stage", "combined") != "combined":
            run["notes"].insert(0, " · ".join("%s %s" % (name, stages.get(key, "未运行"))
                for key, name in (("public", "公开初查"), ("internal", "内部扫描"), ("recheck", "公开复查"))))
        current = {f["id"] for f in run["findings"]}
        gone = [dict(f, last=judged.get(i)) for i, f in previous.items()
                if i not in current and f["lane"] in run["lanes"]]
        out = []
        for i, old in history.items():
            f = dict(old, status="candidate", impact=None)
            j = judged.get(i)
            stale = []
            if i in current:
                f["delta"] = "persist" if i in previous else "new"
            elif f["lane"] != "read":
                if f["lane"] not in run["lanes"] and (not j or j["run"] < run["run"]):
                    stale.append("本轮未覆盖该通道")
                elif not j or j["run"] < run["run"]:
                    stale.append("本轮未再检出，尚未验证修正")
            if j:
                if j["snapshot"] != f["snapshot"]:
                    stale.append("观察内容已变化")
                if any(changed(e["path"], e["sha256"]) for e in j["evidence"] + j.get("figures", []) if e.get("path")):
                    stale.append("判读证据已修改或缺失")
                if public_changed or j.get("public_digest") != run.get("public_digest"):
                    stale.append("公开材料已变化")
                if j["status"] != "insufficient" and not any(e.get("path") for e in j["evidence"]):
                    stale.append("旧判读缺少可复核文件")
                if stale:
                    f.update(impact=j["impact"], prior=j["status"], title=j.get("title") or old["title"])
                else:
                    f.update(status=j["status"], impact=j["impact"], judgement=j, title=j.get("title") or old["title"])
            if stale:
                f["stale"] = "需重核：" + "；".join(stale) + ("（原判读：" + STATUS[j["status"]] + "）" if j else "")
                f["verify"] = f["verify"] or "找回原记录并核对修订前后差异"
            out.append(f)
        return run, out, {"gone": gone, "had_previous": run["run"] > 1}


def changed(path, digest):
    try:
        return Path(path).is_symlink() or not Path(path).is_file() or file_sha(path) != digest
    except OSError:
        return True


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


SKIP_DIRS = {".git", ".paper-tiger", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".ipynb_checkpoints", "site-packages"}


def walk(path):
    path = Path(path)
    if path.is_symlink():
        return
    if path.is_file():
        yield path
        return
    for base, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".paper-tiger"))
        for name in sorted(files):
            if not name.startswith((".", "~$")):
                f = Path(base) / name
                if f.is_file() and not f.is_symlink():
                    yield f


def rel(path, root):
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve() if Path(root).is_dir() else Path(root).resolve().parent))
    except ValueError:
        return str(path)
