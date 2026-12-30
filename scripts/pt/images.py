"""Image reuse screen: whole-image duplicates and copied regions, including rotated or mirrored ones.

Needs NumPy and Pillow. It finds candidates; whether two panels should differ is a question for the legend.
"""
import base64
import io
import re
import zipfile

from .core import finding, rel, walk

IMG = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
SIDE, TILE, STEP = 512, 32, 8
TURNS = ("原方向", "旋转90°", "旋转180°", "旋转270°", "左右镜像", "镜像+旋转90°", "上下镜像", "镜像+旋转270°")


def available():
    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except ImportError:
        return False


def collect(paths, root):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 400_000_000
    out, skipped = [], []

    def add(name, fh):
        try:
            im = Image.open(fh)
            im.load()
        except Exception as e:
            skipped.append("%s（%s）" % (name, str(e)[:40]))
            return
        if min(im.size) >= 80:
            out.append((name, im))
    for p in paths:
        for f in walk(p):
            ext, name = f.suffix.lower(), rel(f, root)
            if ext in IMG:
                add(name, f)
            elif ext in (".docx", ".pptx"):
                with zipfile.ZipFile(f) as z:
                    for n in z.namelist():
                        if re.search(r"/media/.*\.(png|jpe?g|tiff?|bmp)$", n, re.I):
                            add(name + "›" + n.split("/")[-1], io.BytesIO(z.read(n)))
            elif ext == ".pdf":
                try:
                    import pymupdf
                except ImportError:
                    skipped.append(name + "（提取 PDF 内图片需要 pymupdf）")
                    continue
                doc, seen = pymupdf.open(str(f)), set()
                for pg in doc:
                    for x in pg.get_images():
                        if x[0] not in seen:
                            seen.add(x[0])
                            add("%s›p%d-img%d" % (name, pg.number + 1, x[0]), io.BytesIO(doc.extract_image(x[0])["image"]))
    return out, skipped


def _gray(im):
    import numpy as np
    g = im.convert("L")
    k = SIDE / max(g.size)
    if k < 1:
        g = g.resize((max(1, round(g.width * k)), max(1, round(g.height * k))))
    return np.asarray(g, dtype=np.float32)


def _turn(a, t):
    import numpy as np
    return np.rot90(a if t < 4 else a[:, ::-1], t % 4)


def _tiles(a):
    """Contrast-normalised 8×8 thumbnails of textured tiles, with their positions."""
    import numpy as np
    h, w = a.shape
    if h < TILE or w < TILE:
        return np.zeros((0, 64), np.float32), np.zeros((0, 2), int)
    ii = np.pad(a, ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)
    ys, xs = np.arange(0, h - TILE + 1, STEP), np.arange(0, w - TILE + 1, STEP)
    c = TILE // 8
    Y, X = np.meshgrid(ys, xs, indexing="ij")
    d = np.empty((Y.size, 64), np.float32)
    for r in range(8):
        for s in range(8):
            y, x = Y.ravel() + r * c, X.ravel() + s * c
            d[:, r * 8 + s] = (ii[y + c, x + c] - ii[y, x + c] - ii[y + c, x] + ii[y, x]) / (c * c)
    d -= d.mean(1, keepdims=True)
    n = np.linalg.norm(d, axis=1)
    keep = n / 8 > 9                                         # flat background carries no evidence
    return d[keep] / n[keep, None], np.stack([Y.ravel(), X.ravel()], 1)[keep]


def _region(a, b, same):
    """Largest group of matching tiles that agree on one displacement."""
    import numpy as np
    da, pa = a
    db, pb = b
    if len(da) < 12 or len(db) < 12:
        return None
    sim = da @ db.T
    if same:
        far = np.abs(pa[:, None, :] - pb[None, :, :]).max(2) < TILE * 1.5
        sim[far] = -1
    j = sim.argmax(1)
    ok = sim[np.arange(len(j)), j] > 0.965
    if ok.sum() < 12:
        return None
    shift = pb[j[ok]] - pa[ok]
    keys, inv, cnt = np.unique(shift // (STEP * 2), axis=0, return_inverse=True, return_counts=True)
    best = cnt.argmax()
    if cnt[best] < 12:
        return None
    sel = np.flatnonzero(ok)[inv.ravel() == best]
    return int(cnt[best]), pa[sel], pb[j[sel]], float(sim[sel, j[sel]].mean())


def _grain(a):
    """Fine texture: what is left after removing a 3×3 local mean."""
    import numpy as np
    p = np.pad(a, 1, mode="edge")
    m = sum(p[i:i + a.shape[0], j:j + a.shape[1]] for i in range(3) for j in range(3)) / 9
    r = np.clip(a - m, -20, 20)                              # clip edges so that shared outlines do not dominate
    return r - r.mean()


def _textured(p, q):
    """Is there camera noise or tissue texture away from the edges? Drawings, flat fills and borders have none to share."""
    import numpy as np
    out = []
    for a in (p, q):
        if min(a.shape) < 3:
            return False
        w = np.lib.stride_tricks.sliding_window_view(a, (3, 3))
        span = w.max((2, 3)) - w.min((2, 3))
        inner = span < 30                                    # leave outlines out
        out.append((inner.mean() > 0.2) and float(np.mean(span[inner] > 4)) > 0.5)
    return all(out)


def _verify(ga, gb, pa, pb):
    """Full-resolution correlation of the matched boxes, searching a few pixels for alignment."""
    import numpy as np
    y0, x0 = pa.min(0)
    y1, x1 = pa.max(0) + TILE
    dy, dx = np.round(np.median(pb - pa, axis=0)).astype(int)
    p, best, at = ga[y0:y1, x0:x1], 0.0, None

    def corr(a, b):
        a, b = a - a.mean(), b - b.mean()
        den = float(np.sqrt((a * a).sum() * (b * b).sum()))
        return float((a * b).sum()) / den if den else 0.0
    cy, cx = max(0, p.shape[0] // 2 - 64), max(0, p.shape[1] // 2 - 64)
    core = p[cy:cy + 128, cx:cx + 128]                       # align on the middle, then confirm on everything
    for sy in range(-6, 7):
        for sx in range(-6, 7):
            v, u = y0 + dy + sy, x0 + dx + sx
            if v + cy < 0 or u + cx < 0:
                continue
            q = gb[v + cy:v + cy + core.shape[0], u + cx:u + cx + core.shape[1]]
            if q.shape == core.shape:
                c = corr(core, q)
                if c > best:
                    best, at = c, (v, u)
    if at is None:
        return 0.0, 0.0, (int(x0), int(y0), int(x1), int(y1)), (0, 0, 0, 0)
    v, u = at
    ty, tx = max(0, -v), max(0, -u)                          # trim whatever falls outside B
    q = gb[v + ty:v + p.shape[0], u + tx:u + p.shape[1]]
    p = p[ty:ty + q.shape[0], tx:tx + q.shape[1]]
    best, at = corr(p, q), q
    # A copy carries its noise along; two look-alike cells or bands do not.
    grain = corr(_grain(p), _grain(at))
    if not _textured(p, at):
        grain = 0.0
    return best, grain, (int(x0), int(y0), int(x1), int(y1)), (int(x0 + dx), int(y0 + dy), int(x1 + dx), int(y1 + dy))


def _crop_panel(page, rect):
    """Render a compact JPEG thumbnail of one PDF subplot frame with axes/title padding."""
    try:
        import pymupdf
        pr = page.rect
        clip = pymupdf.Rect(max(pr.x0, rect.x0 - 28), max(pr.y0, rect.y0 - 14),
                            min(pr.x1, rect.x1 + 10), min(pr.y1, rect.y1 + 18))
        pix = page.get_pixmap(clip=clip, dpi=140, alpha=False)
        try:
            from PIL import Image
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            if im.width > 360:
                im = im.resize((360, max(1, round(im.height * 360 / im.width))), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=82, optimize=True)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode("ascii")
    except Exception:
        return None


def _pair_thumb(im_a, im_b, turn, ba, bb):
    """Render a compact side-by-side JPEG showing matched red boxes on images A (oriented) and B."""
    try:
        import numpy as np
        from PIL import Image, ImageDraw

        def prep(im, t=0):
            rgb = im.convert("RGB")
            k = SIDE / max(rgb.size)
            if k < 1:
                rgb = rgb.resize((max(1, round(rgb.width * k)), max(1, round(rgb.height * k))))
            arr = np.asarray(rgb)
            if t:
                arr = np.rot90(arr if t < 4 else arr[:, ::-1], t % 4)
            return Image.fromarray(arr.copy())

        def draw_box(im, box):
            dr = ImageDraw.Draw(im)
            x0, y0, x1, y1 = [max(0, int(v)) for v in box]
            x1, y1 = min(im.width - 1, x1), min(im.height - 1, y1)
            if x1 > x0 and y1 > y0:
                dr.rectangle([max(0, x0 - 1), max(0, y0 - 1), min(im.width - 1, x1 + 1), min(im.height - 1, y1 + 1)], outline=(255, 255, 255), width=4)
                dr.rectangle([x0, y0, x1, y1], outline=(214, 54, 22), width=2)
            im.thumbnail((300, 230), Image.LANCZOS)
            return im

        a, b = draw_box(prep(im_a, turn), ba), draw_box(prep(im_b, 0), bb)
        gap = 12
        canvas = Image.new("RGB", (a.width + b.width + gap, max(a.height, b.height)), (248, 243, 235))
        canvas.paste(a, (0, (canvas.height - a.height) // 2))
        canvas.paste(b, (a.width + gap, (canvas.height - b.height) // 2))
        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=82, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def _vec_panels(page):
    """Extract linear-calibrated vector subplots, monotonic polylines, and shaded bands from a PDF page."""
    import numpy as np
    drawings = page.get_drawings()
    frames = []
    for d in drawings:
        r = d["rect"]
        if not (70 < r.width < 460 and 45 < r.height < 360):
            continue
        white = d.get("fill") == (1.0, 1.0, 1.0) and len(d["items"]) in (1, 4, 5)
        box = d.get("color") is not None and not d.get("fill") and len(d["items"]) in (1, 4, 5)
        if (white or box) and not any(abs(r.x0 - f.x0) < 2 and abs(r.y0 - f.y0) < 2 and abs(r.width - f.width) < 2 for f in frames):
            frames.append(r)
    words = page.get_text("words")
    frames.sort(key=lambda r: (round(r.y0 / 40), round(r.x0 / 40)))
    panels = []

    def cal(ticks, lines, tol):
        if len(ticks) < 3:
            return None
        pairs = []
        for pos, val in ticks:
            if lines:
                near = min(lines, key=lambda t: abs(t - pos))
                if abs(near - pos) < tol:
                    pairs.append((near, val))
                    continue
            pairs.append((pos, val))
        pairs = sorted(set((round(p, 2), v) for p, v in pairs))
        if len(pairs) < 3:
            return None
        px = np.array([p[0] for p in pairs], dtype=float)
        pv = np.array([p[1] for p in pairs], dtype=float)
        if np.ptp(px) < 10 or np.ptp(pv) == 0:
            return None
        a, b = np.polyfit(px, pv, 1)
        pred = a * px + b
        ss_tot = float(np.sum((pv - pv.mean()) ** 2))
        r2 = 1.0 - float(np.sum((pv - pred) ** 2)) / ss_tot if ss_tot else 0.0
        return (float(a), float(b), pv) if r2 > 0.999 else None

    for idx, f in enumerate(frames, 1):
        title = " ".join(w[4] for w in words if f.x0 - 5 <= 0.5 * (w[0] + w[2]) <= f.x1 + 5 and f.y0 - 9 <= w[3] <= f.y0 + 1 and not re.match(r"^(?:1e\d+|steps|\([a-z]\))$", w[4], re.I)).strip()
        x_scale, x_scale_tag, x_label_parts = 1.0, "", []
        for w in words:
            if f.x0 - 5 <= w[0] <= f.x1 + 14 and f.y1 - 1 <= w[1] <= f.y1 + 20:
                m_sc = re.fullmatch(r"1e([+-]?\d+)", w[4], re.I)
                if m_sc:
                    x_scale = float("1e" + m_sc.group(1))
                    x_scale_tag = w[4]
                elif f.y1 + 5 <= w[1] <= f.y1 + 15 and not re.fullmatch(r"[-+]?\d+(?:\.\d+)?|\([a-z]\)", w[4], re.I):
                    x_label_parts.append(w[4])
        x_label = " ".join(x_label_parts[:3]).strip()
        yticks, xticks = [], []
        for w in words:
            if "e" in w[4].lower():
                continue
            try:
                val = float(w[4])
            except ValueError:
                continue
            yc, xc = 0.5 * (w[1] + w[3]), 0.5 * (w[0] + w[2])
            if f.x0 - 32 <= w[2] <= f.x0 + 0.5 and f.y0 - 4 <= yc <= f.y1 + 1.5:
                yticks.append((yc, val))
            if f.x0 - 5 <= xc <= f.x1 + 5 and f.y1 - 1.0 <= w[1] <= f.y1 + 10:
                xticks.append((xc, val))
        y_lines = [d["rect"].y0 for d in drawings if abs(d["rect"].x1 - f.x0) < 2.0 and 1.0 <= d["rect"].width <= 6.0 and d["rect"].height < 0.8 and f.y0 - 2 <= d["rect"].y0 <= f.y1 + 2]
        x_lines = [d["rect"].x0 for d in drawings if abs(d["rect"].y0 - f.y1) < 2.0 and 1.0 <= d["rect"].height <= 6.0 and d["rect"].width < 0.8 and f.x0 - 2 <= d["rect"].x0 <= f.x1 + 2]
        cy, cx = cal(yticks, y_lines, 4.0), cal(xticks, x_lines, 5.0)
        if not cy or not cx:
            continue
        ay, by, yvals = cy
        ax, bx, _ = cx
        y_span = float(np.ptp(yvals))
        curves, bands = [], []
        for d in drawings:
            r = d["rect"]
            if r.x0 < f.x0 - 2 or r.x1 > f.x1 + 2 or r.y0 < f.y0 - 5 or r.y1 > f.y1 + 8:
                continue
            pts = []
            for it in d["items"]:
                if it[0] == "l":
                    if not pts:
                        pts.append((it[1].x, it[1].y))
                    pts.append((it[2].x, it[2].y))
            if len(pts) < 15:
                continue
            if len(pts) > 2 and abs(pts[-1][0] - pts[0][0]) < 1e-4 and abs(pts[-1][1] - pts[0][1]) < 1e-4 and d.get("color") and not d.get("fill"):
                pts = pts[:-1]
            arr = np.asarray(pts, dtype=float)
            xv, yv = (ax * arr[:, 0] + bx) * x_scale, ay * arr[:, 1] + by
            if d.get("color") and not d.get("fill"):
                dx = np.diff(xv)
                if np.sum(dx > 0) < 0.9 * len(dx):
                    continue
                rgb = tuple(round(c, 2) for c in d["color"])
                curves.append({"rgb": rgb, "x": xv, "y": yv, "raw_y": arr[:, 1]})
            elif d.get("fill") and len(pts) >= 30:
                rgb = tuple(round(c, 2) for c in d["fill"])
                bands.append({"rgb": rgb, "x": xv, "y": yv})
        if curves:
            panels.append({"title": title or ("子图%d" % idx), "rect": f, "x_scale": x_scale, "x_scale_tag": x_scale_tag, "x_label": x_label,
                           "y_min_tick": float(yvals.min()), "y_span": y_span, "y0_px": -by / ay, "curves": curves, "bands": bands})
    return panels


def _band_hw(panel, curve):
    """Estimate shaded error-band half-widths at curve x-coordinates when a matching RGB fill polygon exists."""
    import numpy as np
    for b in panel["bands"]:
        if sum(abs(a - c) for a, c in zip(b["rgb"], curve["rgb"])) > 0.08:
            continue
        bx, by = b["x"], b["y"]
        hw = []
        for x in curve["x"]:
            near = by[np.abs(bx - x) <= max(1e-6, 0.002 * float(np.ptp(curve["x"])))]
            if len(near) >= 2:
                hw.append(0.5 * float(near.max() - near.min()))
            else:
                hw.append(np.nan)
        arr = np.asarray(hw, dtype=float)
        if np.sum(np.isfinite(arr)) >= 15:
            return arr
    return None


def _check_vectors(paths, root):
    """Check PDF vector line charts for cross-panel constant vertical shifts and below-zero points on 0-based axes."""
    import numpy as np
    try:
        import pymupdf
    except ImportError:
        return [], 0, 0
    all_curves, below, n_panels, docs, crops = [], [], 0, {}, {}

    def get_crop(name, pno, rect):
        key = (name, pno, round(rect.x0, 1), round(rect.y0, 1))
        if key not in crops and name in docs:
            crops[key] = _crop_panel(docs[name][pno - 1], rect)
        return crops.get(key)

    for p in paths:
        for f in walk(p):
            if f.suffix.lower() != ".pdf":
                continue
            name = rel(f, root)
            try:
                doc = pymupdf.open(str(f))
            except Exception:
                continue
            docs[name] = doc
            for pg in doc:
                panels = _vec_panels(pg)
                n_panels += len(panels)
                for p_idx, pan in enumerate(panels):
                    tag = "%s›p%d(%s)" % (name, pg.number + 1, pan["title"])
                    for c_idx, c in enumerate(pan["curves"]):
                        y = c["y"]
                        # Non-linear wiggle check: skip flat lines and smooth monotonic ramps
                        t = np.arange(len(y), dtype=float)
                        slope, ic = np.polyfit(t, y, 1)
                        resid = y - (slope * t + ic)
                        dy = np.diff(y)
                        flips = int(np.sum((dy[:-1] * dy[1:]) < 0))
                        jagged = (float(np.ptp(y)) >= 0.05 * pan["y_span"] and float(np.std(resid)) >= 0.015 * pan["y_span"] and flips >= 6)
                        all_curves.append({"panel": (name, pg.number + 1, p_idx), "tag": tag, "c_idx": c_idx, "pan": pan, "c": c, "jagged": jagged, "hw": _band_hw(pan, c)})
                        # Below-zero check on 0-based y-axes (lowest labeled tick == 0)
                        if abs(pan["y_min_tick"]) < 1e-6 and float(y.min()) < -0.015 * pan["y_span"]:
                            k = int(np.argmin(y))
                            below.append((tag, (name, pg.number + 1, pan), c, float(y[k]), float(c["x"][k]), float(c["raw_y"][k] - pan["y0_px"])))

    def _pack(arr, idx):
        return [round(float(arr[k]), 3) for k in idx]

    out, same = [], {}
    # 1. Cross-panel curve copies: shifted, rescaled or identical
    for i in range(len(all_curves)):
        a = all_curves[i]
        if not a["jagged"]:
            continue
        for j in range(i + 1, len(all_curves)):
            b = all_curves[j]
            if not b["jagged"] or a["panel"] == b["panel"]:
                continue
            xa, ya, xb, yb = a["c"]["x"], a["c"]["y"], b["c"]["x"], b["c"]["y"]
            lo_raw, hi_raw = max(float(xa[0]), float(xb[0])), min(float(xa[-1]), float(xb[-1]))
            if hi_raw <= lo_raw:
                continue
            xtol = 0.004 * (hi_raw - lo_raw)
            sub_a = (xa >= lo_raw - xtol) & (xa <= hi_raw + xtol)
            sub_b = (xb >= lo_raw - xtol) & (xb <= hi_raw + xtol)
            na, nb = int(np.sum(sub_a)), int(np.sum(sub_b))
            direct = False
            if na == nb >= 15:
                step = float(np.median(np.diff(xb[sub_b]))) if nb > 1 else 1.0
                if step > 0 and float(np.max(np.abs(xa[sub_a] - xb[sub_b]))) <= 0.08 * step:
                    direct = True
            if direct:
                xg, y1, y2 = xb[sub_b], ya[sub_a], yb[sub_b]
            else:
                use_a = len(xa) <= len(xb)
                xg = xa[sub_a] if use_a else xb[sub_b]
                if len(xg) < 15 or len(xg) < 0.5 * min(len(xa), len(xb)):
                    continue
                y1 = np.interp(xg, xa, ya)
                y2 = np.interp(xg, xb, yb)
            if len(xg) < 15 or len(xg) < 0.5 * min(len(xa), len(xb)):
                continue
            diff = y2 - y1
            shift = float(np.median(diff))
            y_span = max(a["pan"]["y_span"], b["pan"]["y_span"])
            zero_shift = abs(shift) < 0.01 * y_span
            tol = max(0.0025 * y_span, 0.05) if not zero_shift else 0.0025 * y_span
            const_mask = np.abs(diff - shift) <= tol
            const_n = int(np.sum(const_mask))
            dy1, dy2 = np.diff(y1), np.diff(y2)
            r = float(np.corrcoef(y1, y2)[0, 1]) if np.std(y1) and np.std(y2) else 0.0
            r_diff = float(np.corrcoef(dy1, dy2)[0, 1]) if np.std(dy1) and np.std(dy2) else 0.0
            is_const = (const_n >= max(15, int(0.65 * len(xg))) and r_diff >= 0.85) or (const_n >= max(20, int(0.80 * len(xg))) and r >= 0.95)
            if zero_shift:                                   # often a shared baseline: one weak lead per file pair
                if const_n >= max(15, int(0.9 * len(xg))) and r_diff >= 0.95:
                    key = tuple(sorted({a["panel"][0], b["panel"][0]}))
                    same.setdefault(key, []).append((a["tag"], b["tag"], const_n, len(xg)))
                continue
            is_shape = len(xg) >= 20 and r >= 0.995 and r_diff >= 0.97
            if not (is_const or is_shape):
                continue
            scale = float(np.polyfit(y1, y2, 1)[0])
            if not is_const and abs(scale - 1) > 0.05:       # same shape on another scale, usually a unit change
                out.append(finding("images", "vector_curve_shift", "两条 PDF 矢量曲线形状相同，只差缩放",
                                   sorted({a["tag"], b["tag"]}), "重叠 %d 点，B ≈ %.4g × A，相关 r=%.4f、一阶差分相关 r_diff=%.4f" % (len(xg), scale, r, r_diff),
                                   "若两图写成不同实验，读者会问为什么连波动都一样",
                                   ["同一数据换了单位或做了归一化（图注、坐标轴是否写明？）"],
                                   "核对两条曲线读取的源文件和换算系数", "medium",
                                   key="vec_shift|" + "|".join(sorted({a["tag"], b["tag"]}))))
                continue
            apart = max(y1) < min(y2) or max(y2) < min(y1)   # ranges that never meet suggest another unit or zero point
            band_note, h1, h2, bm, bt, b_max = "", None, None, 0, 0, None
            if a["hw"] is not None and b["hw"] is not None:
                if direct:
                    h1, h2 = a["hw"][sub_a], b["hw"][sub_b]
                else:
                    h1, h2 = np.interp(xg, xa, a["hw"]), np.interp(xg, xb, b["hw"])
                ok_b = np.isfinite(h1) & np.isfinite(h2)
                if np.sum(ok_b) >= 15:
                    b_tol = max(0.002 * y_span, 0.05)
                    b_err = np.abs(h1[ok_b] - h2[ok_b])
                    bm, bt = int(np.sum(b_err <= b_tol)), int(np.sum(ok_b))
                    if bm >= int(0.6 * bt):
                        b_max = float(np.max(b_err[b_err <= b_tol])) if bm else None
                        band_note = "；阴影误差带半宽匹配 %d/%d 点" % (bm, bt)
            max_dev = float(np.max(np.abs(diff[const_mask] - shift))) if const_n else float(np.max(np.abs(diff - shift)))
            div_idx = [int(k) for k in np.flatnonzero(~const_mask)]
            # Preserve all points up to 120; if denser, downsample uniformly while keeping endpoints & divergences
            if len(xg) <= 120:
                keep = list(range(len(xg)))
            else:
                keep = sorted(set(np.linspace(0, len(xg) - 1, 100, dtype=int).tolist()) | set(div_idx[:12]) | {0, len(xg) - 1})
            vis = {
                "kind": "vector_shift",
                "label_a": a["tag"], "label_b": b["tag"],
                "rgb_a": list(a["c"]["rgb"]), "rgb_b": list(b["c"]["rgb"]),
                "x_label": b["pan"].get("x_label") or a["pan"].get("x_label") or "",
                "x": _pack(xg, keep), "y1": _pack(y1, keep), "y2": _pack(y2, keep),
                "const": [bool(const_mask[k]) for k in keep],
                "shift": round(shift, 3), "tol": round(tol, 3), "max_dev": round(max_dev, 4),
                "const_n": const_n, "total_n": len(xg), "r": round(r, 4), "r_diff": round(r_diff, 4),
                "crop_a": get_crop(a["panel"][0], a["panel"][1], a["pan"]["rect"]),
                "crop_b": get_crop(b["panel"][0], b["panel"][1], b["pan"]["rect"]),
            }
            if h1 is not None and h2 is not None and bm >= int(0.6 * max(1, bt)):
                vis["hw1"] = [round(float(h1[k]), 3) if np.isfinite(h1[k]) else 0.0 for k in keep]
                vis["hw2"] = [round(float(h2[k]), 3) if np.isfinite(h2[k]) else 0.0 for k in keep]
                vis["band_match"], vis["band_total"] = bm, bt
                if b_max is not None:
                    vis["band_max_err"] = round(b_max, 4)
            if div_idx:
                k0 = div_idx[0]
                vis["first_div"] = {"idx": k0 + 1, "x": round(float(xg[k0]), 3), "y1": round(float(y1[k0]), 3),
                                    "y2": round(float(y2[k0]), 3), "diff": round(float(diff[k0]), 3)}
            obs = "重叠 %d 点，中位纵轴偏移 %+.2f（%d/%d 点恒定在 ±%.2f 内，最大偏差 %.3f），相关 r=%.4f、一阶差分相关 r_diff=%.4f%s；配色 %s vs %s" % (
                len(xg), shift, const_n, len(xg), tol, max_dev, r, r_diff, band_note, a["c"]["rgb"], b["c"]["rgb"])
            out.append(finding("images", "vector_curve_shift", "两条 PDF 矢量曲线呈恒定纵轴平移或高度重合",
                               sorted({a["tag"], b["tag"]}), obs,
                               "不同实验设置的独立曲线几乎不可能在数十个采样点上保持恒定平移与相同高频波动；若被外部提取 PDF 矢量路径极易引发严重质疑",
                               ["同一数据换了单位、零点或参考值后重绘（图注是否写明？）", "绘图脚本误引用了同一份日志并叠加了人为偏移"],
                               "核对两条曲线对应的原始训练/实验日志、随机种子与绘图脚本", "medium" if apart else "strong",
                               key="vec_shift|" + "|".join(sorted({a["tag"], b["tag"]})), visual=vis))
    for names, pairs in same.items():
        out.append(finding("images", "vector_curve_same", "不同子图含相同的矢量曲线", sorted({t for p in pairs for t in p[:2]}),
                           ["%s ↔ %s：%d/%d 点相同" % p for p in pairs],
                           "共用基线很常见，但图注没写明时，读者会当成把同一条曲线用在了不同实验",
                           ["多个子图共用同一条基线或对照", "同一结果在主图和补图重复展示"],
                           "核对图注是否写明共用，再查作图脚本读取的文件", "weak", key="vec_same|" + "|".join(names)))
    # 2. Below-zero curves on 0-based y-axes
    if below:
        by_tag = {}
        for tag, meta, c, mn, xat, dy_px in below:
            by_tag.setdefault(tag, []).append((meta, c, mn, xat, dy_px))
        for tag, entries in by_tag.items():
            items, series = [], []
            name, pno, pan = entries[0][0]
            for _, c, mn, xat, dy_px in entries[:4]:
                items.append("配色 %s 最低值 %.2f（位于 x=%.4g，低于 y=0 刻度 %.2f pt）" % (c["rgb"], mn, xat, dy_px))
                idx = list(range(len(c["x"]))) if len(c["x"]) <= 120 else np.linspace(0, len(c["x"]) - 1, 100, dtype=int).tolist()
                series.append({"rgb": list(c["rgb"]), "x": _pack(c["x"], idx), "y": _pack(c["y"], idx),
                               "min_y": round(mn, 3), "min_x": round(xat, 3), "below_pt": round(dy_px, 2)})
            vis = {"kind": "vector_below_zero", "tag": tag, "x_label": pan.get("x_label") or "",
                   "y_span": round(pan["y_span"], 3), "series": series, "crop": get_crop(name, pno, pan["rect"])}
            out.append(finding("images", "vector_curve_below_zero", "矢量曲线跌破 0 刻度线",
                               [tag], "；".join(items),
                               "若纵轴指标在物理或定义上非负（如准确率、非负奖励、浓度、误差），低于 0 的矢量点说明可能存在异常平移或基线扣除错误",
                               ["纵轴指标本身允许取负值（如归一化差值、对数或带负奖励的任务）", "平滑样条过冲（overshoot）导致曲线短暂低于 0"],
                               "核对纵轴指标的定义域、原始数据最小值与绘图平滑/偏移代码", "medium",
                               key="vec_neg|" + tag, visual=vis))
    return out, n_panels, len(all_curves)


def check(paths, root, limit=60):
    if not available():
        return [], ["图像（需要 numpy 和 pillow；没有时请直接看图）"], 0
    ims, skipped = collect(paths, root)
    notes = []
    if len(ims) > limit:
        notes.append("图像：共 %d 张，只检查前 %d 张（用 --max-images 放宽）" % (len(ims), limit))
        ims = ims[:limit]
    out = []
    gray = [_gray(im) for _, im in ims]
    base = [_tiles(g) for g in gray]
    for i in range(len(ims)):
        turned = [_turn(gray[i], t) for t in range(8)]
        tiles = [base[i]] + [_tiles(t) for t in turned[1:]]
        for j in range(i, len(ims)):
            best = None
            for t in range(8):
                r = _region(tiles[t], base[j], i == j and t == 0)
                if r and (not best or r[0] > best[1][0]):
                    if i == j and t and r[0] < 20:           # symmetric objects match their own mirror
                        continue
                    best = (t, r)
            if not best:
                continue
            t, (n, pa, pb, _) = best
            ncc, grain, ba, bb = _verify(turned[t], gray[j], pa, pb)
            if ncc < 0.93 or (n < 40 and grain < 0.25):
                continue
            area = n * STEP * STEP
            share = area / min(gray[i].size, gray[j].size)
            whole = share > 0.45 and i != j
            thumb = _pair_thumb(ims[i][1], ims[j][1], t, ba, bb)
            vis = {"kind": "image_match", "label_a": ims[i][0], "label_b": ims[j][0], "turn": TURNS[t],
                   "tiles": n, "ncc": round(ncc, 3), "grain": round(grain, 2), "img": thumb} if thumb else None
            out.append(finding("images", "image_dup" if whole else "image_region", "两张图几乎相同" if whole else ("同一张图内有重复区域" if i == j else "两张图含相同区域"),
                               sorted({ims[i][0], ims[j][0]}), "变换：%s；匹配块 %d；区域相关 %.3f，噪声纹理相关 %.2f；A 框 %s（变换后坐标，长边 %d px），B 框 %s" % (TURNS[t], n, ncc, grain, ba, SIDE, bb),
                               "若图注把它们写成不同样本、时间点或视野，这就是最容易被 PubPeer 指出的问题",
                               ["同一视野的不同通道或放大图", "同一张对照图合理复用（图注是否写明？）", "坐标轴、标尺、图例等模板元素"],
                               "打开原始采集文件（.czi/.lif/.scn 等）核对文件名、时间戳和视野", "strong" if grain >= 0.25 or (whole and ncc > 0.98) else "medium" if n >= 80 else "weak", key="|".join(sorted({ims[i][0], ims[j][0]})), visual=vis))
    vec_out, n_panels, n_curves = _check_vectors(paths, root)
    out.extend(vec_out)
    if not ims and not n_curves:
        return out, ["图像（没有可读的图片或矢量曲线%s）" % ("；跳过 " + "、".join(skipped[:4]) if skipped else "")], 0
    notes.append("图像：两两比较 %d 张（8 种旋转/镜像）" % len(ims) + ("；矢量折线 %d 子图 %d 条" % (n_panels, n_curves) if n_curves else "") + ("；跳过 %s" % "、".join(skipped[:4]) if skipped else ""))
    return out, notes, len(ims) + n_curves
