"""Select inputs before any detector runs. Only the author view joins rounds."""
from pathlib import Path

from . import core


def files(roots, out):
    result = {}
    for root in roots:
        if not root.exists() or root.is_symlink():
            raise ValueError("材料不存在或为符号链接：" + str(root))
        for f in core.walk(root):
            if out not in f.resolve().parents:
                result[f.resolve()] = None
    return list(result)


def _resolve_arg(p, base, inside=False):
    if p.is_absolute():
        return p
    if inside:
        if p.exists():
            resolved = p.resolve()
            if resolved == base or base in resolved.parents:
                return p
        if (base / p).exists():
            return base / p
        return p
    if not p.exists() and (base / p).exists():
        return base / p
    return p


def select(a, ws):
    target = Path(a.target)
    if not target.exists() or target.is_symlink():
        raise ValueError("目标不存在或为符号链接")
    target = target.resolve()
    base = target if target.is_dir() else target.parent
    inside = a.stage in ("public", "recheck")
    papers = [_resolve_arg(p, base, inside) for p in (a.paper or [])] if a.paper else None
    includes = [_resolve_arg(p, base, inside) for p in (a.include or [])]
    evidences = [_resolve_arg(p, base, False) for p in (a.evidence or [])]
    stage = a.stage
    out = ws.root.resolve()
    if out == target or out in target.parents:
        raise ValueError("审计目录不能覆盖输入，请另选 --out")
    ws.check_archive()
    prev = ws.load_run()
    project = core.sha(str(target), 64)
    if prev and prev.get("project") != project:
        if getattr(a, "rebind", False) and prev.get("project"):
            ws.append("rebind", {"from": prev["project"], "to": project, "target": target.name})
        else:
            raise ValueError("工作区属于其他目标或旧版未绑定项目，请指定独立 --out 保留原台账；若仅移动或重命名同一项目目录，可加 --rebind")
    if prev and (stage == "combined") != (prev["stage"] == "combined"):
        raise ValueError("混合检查与分阶段检查需使用独立 --out")
    meta = {"stage": stage, "project": project}
    if stage == "combined":
        if a.online and evidences:
            raise ValueError("联网核验不能同时加载内部证据，请先指定公开稿件和引用库")
        if includes or a.package:
            raise ValueError("--include/--package 用于 public 或 recheck")
        primary = files([target], out)
        others = files(evidences, out)
        return list(dict.fromkeys(primary + others)), papers, meta

    if stage == "internal":
        if not prev or prev["stage"] == "combined" or not prev.get("public_files"):
            raise ValueError("先用 --stage public 冻结公开材料和问题")
        if includes or papers or a.package or a.online:
            raise ValueError("内部阶段自动使用冻结的公开清单，仅用 --evidence 指定内部材料，不联网")
        public = prev["public_files"]
        if any(core.changed(p, digest) for p, digest in public.items()):
            raise ValueError("公开材料已变化或缺失，先重新执行 public 或 recheck")
        for k in ("public_files", "public_digest", "manuscripts", "public_run"):
            meta[k] = prev[k]
        meta["frozen_through"] = prev.get("frozen_through", len(ws.events()))
        selected = list(map(Path, public))
        private = [f for f in files(evidences, out) if str(f) not in public]
        meta["internal_files"] = len(private)
        return selected + private, list(map(Path, meta["manuscripts"])), meta

    if evidences:
        raise ValueError("公开阶段禁止 --evidence")
    if stage == "recheck" and (not prev or prev["stage"] not in ("public", "internal", "recheck")):
        raise ValueError("公开复查前需先完成公开初查")
    roots = [target] if target.is_file() or a.package else (papers or []) + includes
    if not roots:
        raise ValueError("请用 --paper 指定公开稿件，--include 添加附件；整个目录均公开时用 --package")
    for p in set(roots + (papers or []) + includes):
        if (p.resolve() != base and base not in p.resolve().parents) or (target.is_file() and p.resolve() != target):
            raise ValueError("公开文件须在目标内：" + str(p))
    selected = files(roots, out)
    public = {str(p): core.file_sha(p) for p in sorted(selected)}
    meta.update(public_files=public, public_digest=core.sha(repr(public), 64),
                public_run=prev["run"] + 1 if prev else 1)
    return selected, papers, meta
