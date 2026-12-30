"""Self-contained SVG charts and embedded evidence visuals for single-file HTML reports (stdlib only)."""
import base64
import html
import math
import re
from pathlib import Path

VISUAL_CSS = """
:root{--vblue:#2563a6;--vhot:#c8421a}
@media(prefers-color-scheme:dark){:root{--vblue:#68a8f0;--vhot:#ff8357}}
.vis-wrap{margin-top:14px;display:flex;flex-direction:column;gap:12px}
.vis-card{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.vis-head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:6px 12px;margin:0 0 10px}
.vis-head b{font-size:14.5px;color:var(--ink)}.vis-head span{font-size:12.5px;color:var(--mute)}
.vis-top{display:grid;grid-template-columns:minmax(0,1fr) 232px;gap:12px;align-items:stretch}
.vis-stat{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:12.5px;line-height:1.55;display:flex;flex-direction:column;gap:5px}
.vis-stat h4{margin:0 0 2px;font-size:13px;color:var(--ink);border-bottom:1px solid var(--line);padding-bottom:4px}
.vis-stat .row{display:flex;justify-content:space-between;gap:8px;color:var(--mute)}.vis-stat .row span{white-space:nowrap}.vis-stat .row b{color:var(--ink);text-align:right;font-variant-numeric:tabular-nums}
.vis-stat .alert{color:var(--hot);font-weight:700}.vis-stat .foot{margin-top:auto;padding-top:6px;border-top:1px dashed var(--line);font-size:11.5px;color:var(--mute)}
.vis-svg{display:block;width:100%;height:auto;background:var(--card);border:1px solid var(--line);border-radius:8px}
.vis-diff{margin-top:10px}
.vis-crops{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-top:10px}
.vis-crop{margin:0;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px;text-align:center}
.vis-crop img,.vis-img{display:block;max-width:100%;height:auto;margin:0 auto;border-radius:4px}
.vis-svg-inline svg{display:block;max-width:100%;height:auto;margin:0 auto}
.vis-crop figcaption,.vis-figcap{margin-top:6px;font-size:12px;color:var(--mute);line-height:1.45;word-break:break-word}
.vis-pts{margin-top:10px}
.vis-pts summary{padding:7px 10px;font-size:13px;background:var(--card)}
.vis-tbl{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:6px;background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden;font-variant-numeric:tabular-nums}
.vis-tbl th,.vis-tbl td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:right}.vis-tbl th:first-child,.vis-tbl td:first-child{text-align:center}
.vis-tbl th{color:var(--mute);font-weight:600;background:var(--bg)}.vis-tbl tr:last-child td{border-bottom:none}
.vis-tbl tr.div-row{background:color-mix(in srgb,var(--hot) 10%,transparent);font-weight:600}.vis-tbl tr.div-row td:last-child{color:var(--hot)}
@media(max-width:680px){.vis-top{grid-template-columns:1fr}}
"""

TXT = {
    "zh": {
        "shift_title": "PDF 矢量曲线叠加与逐点差值核对",
        "diff_title": "逐点差值（曲线 B − 曲线 A）",
        "stat_head": "核对结果",
        "pts": "采样点",
        "const_pts": "恒定平移点",
        "mean_diff": "中位纵轴差",
        "max_dev": "恒差最大偏差",
        "band_hw": "误差带半宽",
        "band_err": "误差带最大偏差",
        "first_div": "首个分叉点",
        "corr": "相关系数",
        "vec_note": "数据源：论文 PDF 矢量路径逐点标定，非像素估计。",
        "const_annot": "%d 个采样点：差值恒为 %+.2f（最大偏差 %.2g）",
        "div_annot": "第 %d 点 (%s): %+.2f",
        "tbl_summary": "关键采样点对照表（共 %d 个代表点）",
        "th_idx": "点号",
        "th_x": "横坐标",
        "th_a": "曲线 A",
        "th_b": "曲线 B",
        "th_d": "差值 (B−A)",
        "crop_a": "原 PDF 局部：曲线 A（%s）",
        "crop_b": "原 PDF 局部：曲线 B（%s）",
        "neg_title": "PDF 矢量曲线跌破 0 刻度线核对",
        "neg_stat": "负值检测",
        "zero_line": "y = 0 刻度线",
        "below_pt": "低于零线 %.2f pt",
        "crop_orig": "原 PDF 对应面板（%s）",
        "img_title": "位图相似区域红框对照（左：A 经变换 · 右：B）",
        "img_meta": "变换：%s ｜ 匹配块：%d ｜ 区域相关：%.3f ｜ 噪声纹理相关：%.2f",
        "fig_default": "核验附图",
        "pt_fmt": "第 %d 点",
        "curve_a": "曲线 A",
        "curve_b": "曲线 B",
    },
    "en": {
        "shift_title": "PDF Vector Curve Overlay & Pointwise Difference",
        "diff_title": "Pointwise difference (Curve B − Curve A)",
        "stat_head": "Verification summary",
        "pts": "Sample points",
        "const_pts": "Constant-shift pts",
        "mean_diff": "Median y-shift",
        "max_dev": "Max shift dev.",
        "band_hw": "Error-band match",
        "band_err": "Max band dev.",
        "first_div": "First divergence",
        "corr": "Correlation",
        "vec_note": "Source: calibrated PDF vector paths, not pixel estimates.",
        "const_annot": "%d points: constant diff %+.2f (max dev %.2g)",
        "div_annot": "Pt #%d (%s): %+.2f",
        "tbl_summary": "Key sample points (%d representative rows)",
        "th_idx": "#",
        "th_x": "X",
        "th_a": "Curve A",
        "th_b": "Curve B",
        "th_d": "Diff (B−A)",
        "crop_a": "Original PDF crop: A (%s)",
        "crop_b": "Original PDF crop: B (%s)",
        "neg_title": "PDF Vector Curve Below-Zero Audit",
        "neg_stat": "Below-zero check",
        "zero_line": "y = 0 tick line",
        "below_pt": "%.2f pt below y=0",
        "crop_orig": "Original PDF panel (%s)",
        "img_title": "Matched Bitmap Region (Left: A oriented · Right: B)",
        "img_meta": "Transform: %s | Tiles: %d | Region r: %.3f | Noise grain r: %.2f",
        "fig_default": "Evidence figure",
        "pt_fmt": "#%d",
        "curve_a": "Curve A",
        "curve_b": "Curve B",
    },
}


def _rgb_hex(rgb, fallback="#2b6cb0"):
    if not rgb or len(rgb) != 3:
        return fallback
    r, g, b = [max(0.0, min(1.0, float(c))) for c in rgb]
    # Darken very pale strokes so they stay crisp on light backgrounds
    if 0.299 * r + 0.587 * g + 0.114 * b > 0.78:
        r, g, b = r * 0.65, g * 0.65, b * 0.65
    return "#%02x%02x%02x" % (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


def _nice_ticks(lo, hi, count=5):
    span = hi - lo
    if span <= 0 or not math.isfinite(span):
        return [lo]
    raw = span / max(2, count - 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = min((1, 2, 2.5, 5, 10), key=lambda m: abs(m * mag - raw)) * mag
    start = math.ceil((lo - 1e-9 * span) / step) * step
    ticks, val = [], start
    while val <= hi + 1e-9 * span and len(ticks) < 12:
        ticks.append(0.0 if abs(val) < 1e-9 * step else round(val, 6))
        val += step
    return ticks or [lo, hi]


def _fmt_axis(v, span):
    av = abs(v)
    if av == 0:
        return "0"
    if av >= 1_000_000:
        s = "%.2f" % (v / 1_000_000)
        return s.rstrip("0").rstrip(".") + "M"
    if av >= 10_000:
        s = "%.1f" % (v / 1_000)
        return s.rstrip("0").rstrip(".") + "k"
    if span >= 20 and abs(v - round(v)) < 1e-4:
        return str(int(round(v)))
    return "%.4g" % v


def _fmt_x_exact(v):
    if abs(v) >= 1000:
        return f"{int(round(v)):,}"
    return "%.4g" % v


def _short_tag(tag):
    # Trim file prefix when showing compact in-chart legend labels
    return tag.split("›", 1)[-1] if "›" in tag else tag


def _sample_indices(n, const_flags, max_rows=7):
    if n <= max_rows:
        return list(range(n))
    picks = {0, n - 1}
    const_idx = [i for i, ok in enumerate(const_flags) if ok]
    div_idx = [i for i, ok in enumerate(const_flags) if not ok]
    if div_idx:
        picks.add(div_idx[0])
        if div_idx[0] > 0:
            picks.add(div_idx[0] - 1)
    if const_idx:
        picks.add(const_idx[-1])
    # Fill evenly across the full span up to max_rows
    slots = max(2, max_rows - len(picks) + 2)
    for k in range(1, slots):
        picks.add(int(round(k * (n - 1) / slots)))
    return sorted(picks)[:max_rows + 1]


def render_vector_shift(v, lang="zh", open_table=False):
    t = TXT.get(lang, TXT["zh"])
    e = html.escape
    xs, y1, y2 = v["x"], v["y1"], v["y2"]
    n = len(xs)
    if n < 2:
        return ""
    const = v.get("const") or [True] * n
    hw1, hw2 = v.get("hw1"), v.get("hw2")
    col_a = _rgb_hex(v.get("rgb_a"), "#2b6cb0")
    col_b = _rgb_hex(v.get("rgb_b"), "#7c4dab")
    tag_a, tag_b = _short_tag(v.get("label_a", t["curve_a"])), _short_tag(v.get("label_b", t["curve_b"]))
    if tag_a == tag_b:
        tag_a, tag_b = t["curve_a"], t["curve_b"]

    # --- 1. Overlay SVG (540 x 252) ---
    W, H = 540, 252
    L, R, T, B = 48, 524, 18, 214
    x_min, x_max = min(xs), max(xs)
    if x_min > 0 and x_min < 0.12 * x_max:
        x_min = 0.0
    x_span = max(x_max - x_min, 1e-9)
    all_y = list(y1) + list(y2)
    if hw1 and hw2:
        all_y += [y + h for y, h in zip(y1, hw1)] + [y - h for y, h in zip(y1, hw1)]
        all_y += [y + h for y, h in zip(y2, hw2)] + [y - h for y, h in zip(y2, hw2)]
    y_lo, y_hi = min(all_y), max(all_y)
    if y_lo > 0 and y_lo < 0.15 * y_hi:
        y_lo = 0.0
    pad = max(0.06 * (y_hi - y_lo), 1e-6)
    y_lo, y_hi = y_lo - (pad if y_lo < 0 else 0.0), y_hi + pad
    y_span = max(y_hi - y_lo, 1e-9)

    def sx(x):
        return L + (x - x_min) / x_span * (R - L)

    def sy(y):
        return B - (y - y_lo) / y_span * (B - T)

    grid = []
    for yt in _nice_ticks(y_lo, y_hi, 5):
        py = sy(yt)
        if T - 2 <= py <= B + 2:
            grid.append(f'<line x1="{L}" y1="{py:.1f}" x2="{R}" y2="{py:.1f}" stroke="var(--line)" stroke-dasharray="3 3"/>')
            grid.append(f'<text x="{L - 6}" y="{py + 3.5:.1f}" text-anchor="end" font-size="10.5" fill="var(--mute)">{e(_fmt_axis(yt, y_span))}</text>')
    for xt in _nice_ticks(x_min, x_max, 6):
        px = sx(xt)
        if L - 2 <= px <= R + 2:
            grid.append(f'<line x1="{px:.1f}" y1="{T}" x2="{px:.1f}" y2="{B}" stroke="var(--line)" stroke-opacity=".55" stroke-dasharray="2 3"/>')
            grid.append(f'<text x="{px:.1f}" y="{B + 15}" text-anchor="middle" font-size="10.5" fill="var(--mute)">{e(_fmt_axis(xt, x_span))}</text>')
    if v.get("x_label"):
        grid.append(f'<text x="{0.5 * (L + R):.1f}" y="{H - 6}" text-anchor="middle" font-size="11" fill="var(--mute)">{e(v["x_label"])}</text>')

    shapes = []
    if hw1 and hw2:
        for ys, hws, col in ((y1, hw1, col_a), (y2, hw2, col_b)):
            top_pts = " ".join(f"{sx(x):.1f},{sy(y + h):.1f}" for x, y, h in zip(xs, ys, hws))
            bot_pts = " ".join(f"{sx(x):.1f},{sy(y - h):.1f}" for x, y, h in zip(reversed(xs), reversed(ys), reversed(hws)))
            shapes.append(f'<polygon points="{top_pts} {bot_pts}" fill="{col}" fill-opacity="0.16"/>')
    pts_a = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in zip(xs, y1))
    pts_b = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in zip(xs, y2))
    shapes.append(f'<polyline fill="none" stroke="{col_a}" stroke-width="2.1" points="{pts_a}"/>')
    shapes.append(f'<polyline fill="none" stroke="{col_b}" stroke-width="2.1" points="{pts_b}"/>')

    # Smart legend placement: bottom-right if tail is in upper half, else top-right
    tail_avg = sum(y1[-max(3, n // 4):] + y2[-max(3, n // 4):]) / (2 * max(3, n // 4))
    leg_y = B - 44 if (tail_avg - y_lo) / y_span > 0.45 else T + 8
    leg_w = min(220, max(135, 7 * max(len(tag_a), len(tag_b)) + 34))
    leg_x = R - leg_w - 8
    legend = (
        f'<g><rect x="{leg_x:.1f}" y="{leg_y:.1f}" width="{leg_w}" height="38" rx="5" fill="var(--card)" fill-opacity="0.92" stroke="var(--line)"/>'
        f'<line x1="{leg_x + 8:.1f}" y1="{leg_y + 13:.1f}" x2="{leg_x + 24:.1f}" y2="{leg_y + 13:.1f}" stroke="{col_a}" stroke-width="2.4"/>'
        f'<text x="{leg_x + 30:.1f}" y="{leg_y + 16.5:.1f}" font-size="10.5" fill="var(--ink)">{e(tag_a[:28])}</text>'
        f'<line x1="{leg_x + 8:.1f}" y1="{leg_y + 28:.1f}" x2="{leg_x + 24:.1f}" y2="{leg_y + 28:.1f}" stroke="{col_b}" stroke-width="2.4"/>'
        f'<text x="{leg_x + 30:.1f}" y="{leg_y + 31.5:.1f}" font-size="10.5" fill="var(--ink)">{e(tag_b[:28])}</text></g>'
    )
    svg_top = (
        f'<svg class="vis-svg" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="{L}" y="{T}" width="{R - L}" height="{B - T}" fill="none" stroke="var(--line)"/>'
        + "".join(grid) + "".join(shapes) + legend + "</svg>"
    )

    # --- 2. Right Summary Card ---
    shift, max_dev = v["shift"], v["max_dev"]
    stat_rows = [
        (t["pts"], f'{_fmt_axis(xs[0], x_span)}–{_fmt_axis(xs[-1], x_span)} ({v["total_n"]})'),
        (t["const_pts"], f'{v["const_n"]} / {v["total_n"]}'),
        (t["mean_diff"], f'{shift:+.2f}'),
        (t["max_dev"], f'{max_dev:.3g}'),
    ]
    if v.get("band_total"):
        stat_rows.append((t["band_hw"], f'{v["band_match"]} / {v["band_total"]}'))
        if v.get("band_max_err") is not None:
            stat_rows.append((t["band_err"], f'{v["band_max_err"]:.3g}'))
    stat_rows.append((t["corr"], f'r={v["r"]:.4f} · rΔ={v["r_diff"]:.3f}'))
    div_html = ""
    if v.get("first_div"):
        fd = v["first_div"]
        div_html = (
            f'<div class="row"><span>{e(t["first_div"])}</span>'
            f'<b class="alert">{e(t["pt_fmt"] % fd["idx"])} ({e(_fmt_axis(fd["x"], x_span))}): {fd["diff"]:+.2f}</b></div>'
        )
    stat_html = (
        f'<aside class="vis-stat"><h4>{e(t["stat_head"])}</h4>'
        + "".join(f'<div class="row"><span>{e(k)}</span><b>{e(val)}</b></div>' for k, val in stat_rows)
        + div_html
        + f'<div class="foot">{e(t["vec_note"])}</div></aside>'
    )

    # --- 3. Pointwise Difference Scatter SVG (760 x 162) ---
    DW, DH = 760, 162
    DL, DR, DT, DB = 52, 742, 26, 130
    diffs = [b - a for a, b in zip(y1, y2)]
    d_lo, d_hi = min(min(diffs), shift, 0.0), max(max(diffs), shift, 0.0)
    d_pad = max(0.18 * (d_hi - d_lo), abs(shift) * 0.25, 2.0)
    d_lo, d_hi = d_lo - d_pad, d_hi + d_pad
    d_span = max(d_hi - d_lo, 1e-9)

    def dsx(x):
        return DL + (x - x_min) / x_span * (DR - DL)

    def dsy(d):
        return DB - (d - d_lo) / d_span * (DB - DT)

    d_elems = [
        f'<text x="{DL}" y="17" font-size="11.5" font-weight="700" fill="var(--ink)">{e(t["diff_title"])}</text>',
        f'<rect x="{DL}" y="{DT}" width="{DR - DL}" height="{DB - DT}" fill="none" stroke="var(--line)"/>',
    ]
    for yt in _nice_ticks(d_lo, d_hi, 4):
        py = dsy(yt)
        if DT - 2 <= py <= DB + 2:
            d_elems.append(f'<line x1="{DL}" y1="{py:.1f}" x2="{DR}" y2="{py:.1f}" stroke="var(--line)" stroke-dasharray="3 3"/>')
            d_elems.append(f'<text x="{DL - 6}" y="{py + 3.5:.1f}" text-anchor="end" font-size="10.5" fill="var(--mute)">{e(_fmt_axis(yt, d_span))}</text>')
    if d_lo < 0 < d_hi:
        zpy = dsy(0.0)
        d_elems.append(f'<line x1="{DL}" y1="{zpy:.1f}" x2="{DR}" y2="{zpy:.1f}" stroke="var(--mute)" stroke-opacity=".45" stroke-width="1"/>')
    spy = dsy(shift)
    d_elems.append(f'<line x1="{DL}" y1="{spy:.1f}" x2="{DR}" y2="{spy:.1f}" stroke="var(--vblue)" stroke-opacity=".6" stroke-dasharray="5 3"/>')
    for xt in _nice_ticks(x_min, x_max, 6):
        px = dsx(xt)
        if DL - 2 <= px <= DR + 2:
            d_elems.append(f'<text x="{px:.1f}" y="{DB + 16}" text-anchor="middle" font-size="10.5" fill="var(--mute)">{e(_fmt_axis(xt, x_span))}</text>')
    # Dots (blue constant-shift, red divergence)
    for x, d, ok in zip(xs, diffs, const):
        px, py = dsx(x), dsy(d)
        if ok:
            d_elems.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="var(--vblue)" fill-opacity=".92"/>')
        else:
            d_elems.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.6" fill="var(--vhot)" stroke="var(--card)" stroke-width="1.2"/>')
    # Callout for constant shift line with soft pill backdrop so zero-line/gridlines never clash
    annot_txt = t["const_annot"] % (v["const_n"], shift, max_dev)
    annot_y = spy - 12 if spy > 0.5 * (DT + DB) else spy + 18
    annot_y = max(DT + 16, min(DB - 6, annot_y))
    pill_w = min(DR - DL - 20, max(180, len(annot_txt) * 8.5 + 16))
    pill_x = 0.5 * (DL + DR) - 0.5 * pill_w
    d_elems.append(f'<rect x="{pill_x:.1f}" y="{annot_y - 12.5:.1f}" width="{pill_w:.1f}" height="16.5" rx="4" fill="var(--card)" fill-opacity="0.92"/>')
    d_elems.append(
        f'<text x="{0.5 * (DL + DR):.1f}" y="{annot_y:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="var(--vblue)">'
        f'{e(annot_txt)}</text>'
    )
    if v.get("first_div"):
        fd = v["first_div"]
        fx, fy = dsx(fd["x"]), dsy(fd["diff"])
        right_side = fx > 0.62 * (DL + DR)
        tx = fx - 9 if right_side else fx + 9
        anchor = "end" if right_side else "start"
        ty = max(DT + 13, min(DB - 6, fy + (14 if fy < DT + 20 else -8)))
        d_elems.append(
            f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" font-size="11" font-weight="700" fill="var(--vhot)">'
            f'{e(t["div_annot"] % (fd["idx"], _fmt_axis(fd["x"], x_span), fd["diff"]))}</text>'
        )
    svg_diff = f'<svg class="vis-svg vis-diff" viewBox="0 0 {DW} {DH}" xmlns="http://www.w3.org/2000/svg">' + "".join(d_elems) + "</svg>"

    # --- 4. Original PDF panel crops (when available) ---
    crops_html = ""
    if v.get("crop_a") or v.get("crop_b"):
        items = []
        if v.get("crop_a"):
            items.append(f'<figure class="vis-crop"><img src="{v["crop_a"]}" alt="{e(tag_a)}"/><figcaption>{e(t["crop_a"] % tag_a)}</figcaption></figure>')
        if v.get("crop_b"):
            items.append(f'<figure class="vis-crop"><img src="{v["crop_b"]}" alt="{e(tag_b)}"/><figcaption>{e(t["crop_b"] % tag_b)}</figcaption></figure>')
        crops_html = '<div class="vis-crops">' + "".join(items) + "</div>"

    # --- 5. Key sampling points table ---
    idxs = _sample_indices(n, const, max_rows=7)
    rows_html = []
    for k in idxs:
        cls = "" if const[k] else ' class="div-row"'
        dval = y2[k] - y1[k]
        rows_html.append(
            f'<tr{cls}><td>{k + 1}</td><td>{e(_fmt_x_exact(xs[k]))}</td>'
            f'<td>{y1[k]:.2f}</td><td>{y2[k]:.2f}</td><td>{dval:+.2f}</td></tr>'
        )
    open_attr = " open" if open_table else ""
    tbl_html = (
        f'<details class="vis-pts"{open_attr}><summary>{e(t["tbl_summary"] % len(idxs))}</summary>'
        f'<table class="vis-tbl"><thead><tr><th>{e(t["th_idx"])}</th><th>{e(t["th_x"])}</th>'
        f'<th>{e(t["th_a"])}</th><th>{e(t["th_b"])}</th><th>{e(t["th_d"])}</th></tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody></table></details>'
    )

    return (
        f'<div class="vis-card"><div class="vis-head"><b>{e(t["shift_title"])}</b>'
        f'<span>{e(tag_a)} vs {e(tag_b)}</span></div>'
        f'<div class="vis-top">{svg_top}{stat_html}</div>{svg_diff}{crops_html}{tbl_html}</div>'
    )


def render_vector_below_zero(v, lang="zh"):
    t = TXT.get(lang, TXT["zh"])
    e = html.escape
    series = v.get("series") or []
    if not series:
        return ""
    tag = _short_tag(v.get("tag", ""))
    W, H = 540, 224
    L, R, T, B = 48, 524, 18, 190
    all_x = [x for s in series for x in s["x"]]
    all_y = [y for s in series for y in s["y"]] + [0.0]
    x_min, x_max = min(all_x), max(all_x)
    if x_min > 0 and x_min < 0.12 * x_max:
        x_min = 0.0
    x_span = max(x_max - x_min, 1e-9)
    y_lo, y_hi = min(all_y), max(all_y)
    pad = max(0.08 * (y_hi - y_lo), abs(y_lo) * 0.3, 5.0)
    y_lo, y_hi = y_lo - pad, y_hi + pad * 0.6
    y_span = max(y_hi - y_lo, 1e-9)

    def sx(x):
        return L + (x - x_min) / x_span * (R - L)

    def sy(y):
        return B - (y - y_lo) / y_span * (B - T)

    zpy = sy(0.0)
    elems = [
        f'<rect x="{L}" y="{zpy:.1f}" width="{R - L}" height="{max(0.0, B - zpy):.1f}" fill="var(--vhot)" fill-opacity="0.11"/>',
        f'<rect x="{L}" y="{T}" width="{R - L}" height="{B - T}" fill="none" stroke="var(--line)"/>',
    ]
    for yt in _nice_ticks(y_lo, y_hi, 5):
        py = sy(yt)
        if T - 2 <= py <= B + 2:
            elems.append(f'<line x1="{L}" y1="{py:.1f}" x2="{R}" y2="{py:.1f}" stroke="var(--line)" stroke-dasharray="3 3"/>')
            elems.append(f'<text x="{L - 6}" y="{py + 3.5:.1f}" text-anchor="end" font-size="10.5" fill="var(--mute)">{e(_fmt_axis(yt, y_span))}</text>')
    for xt in _nice_ticks(x_min, x_max, 6):
        px = sx(xt)
        if L - 2 <= px <= R + 2:
            elems.append(f'<text x="{px:.1f}" y="{B + 15}" text-anchor="middle" font-size="10.5" fill="var(--mute)">{e(_fmt_axis(xt, x_span))}</text>')
    elems.append(f'<line x1="{L}" y1="{zpy:.1f}" x2="{R}" y2="{zpy:.1f}" stroke="var(--vhot)" stroke-width="1.6" stroke-dasharray="5 3"/>')
    elems.append(f'<text x="{R - 6}" y="{zpy - 5:.1f}" text-anchor="end" font-size="10.5" font-weight="700" fill="var(--vhot)">{e(t["zero_line"])}</text>')

    stat_rows = []
    for idx, s in enumerate(series):
        col = _rgb_hex(s.get("rgb"), "#2b6cb0")
        pts = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in zip(s["x"], s["y"]))
        elems.append(f'<polyline fill="none" stroke="{col}" stroke-width="2" points="{pts}"/>')
        mx, my = sx(s["min_x"]), sy(s["min_y"])
        elems.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="4.5" fill="var(--vhot)" stroke="var(--card)" stroke-width="1.2"/>')
        lbl_x = mx + 8 if mx < 0.7 * R else mx - 8
        anc = "start" if mx < 0.7 * R else "end"
        lbl_y = min(B - 4, max(T + 12, my + (12 if idx % 2 else -6)))
        elems.append(f'<text x="{lbl_x:.1f}" y="{lbl_y:.1f}" text-anchor="{anc}" font-size="10.5" font-weight="700" fill="var(--vhot)">{s["min_y"]:.2f}</text>')
        swatch = f'<span style="display:inline-block;width:9px;height:9px;border-radius:2px;background:{col};margin-right:5px;vertical-align:middle"></span>'
        stat_rows.append(
            f'<div class="row"><span>{swatch}x={e(_fmt_axis(s["min_x"], x_span))}</span>'
            f'<b class="alert">{s["min_y"]:.2f}</b></div>'
            f'<div class="row"><span></span><span>{e(t["below_pt"] % s["below_pt"])}</span></div>'
        )
    svg = f'<svg class="vis-svg" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">' + "".join(elems) + "</svg>"
    stat = f'<aside class="vis-stat"><h4>{e(t["neg_stat"])}</h4>{"".join(stat_rows)}<div class="foot">{e(t["vec_note"])}</div></aside>'
    crop = ""
    if v.get("crop"):
        crop = f'<div class="vis-crops"><figure class="vis-crop"><img src="{v["crop"]}" alt="{e(tag)}"/><figcaption>{e(t["crop_orig"] % tag)}</figcaption></figure></div>'
    return (
        f'<div class="vis-card"><div class="vis-head"><b>{e(t["neg_title"])}</b><span>{e(tag)}</span></div>'
        f'<div class="vis-top">{svg}{stat}</div>{crop}</div>'
    )


def render_image_match(v, lang="zh"):
    t = TXT.get(lang, TXT["zh"])
    e = html.escape
    if not v.get("img"):
        return ""
    meta = t["img_meta"] % (v.get("turn", ""), v.get("tiles", 0), v.get("ncc", 0.0), v.get("grain", 0.0))
    cap = f'{_short_tag(v.get("label_a", ""))}  ↔  {_short_tag(v.get("label_b", ""))}'
    return (
        f'<div class="vis-card"><div class="vis-head"><b>{e(t["img_title"])}</b><span>{e(meta)}</span></div>'
        f'<figure class="vis-crop"><img src="{v["img"]}" alt="{e(cap)}"/><figcaption>{e(cap)}</figcaption></figure></div>'
    )


def render_figure_file(fig, lang="zh"):
    t = TXT.get(lang, TXT["zh"])
    e = html.escape
    path = Path(fig.get("path", ""))
    if not path.is_file():
        return ""
    ext = path.suffix.lower()
    cap = fig.get("caption") or fig.get("ref") or t["fig_default"]
    sha = f' (sha256 {fig["sha256"][:12]}…)' if fig.get("sha256") else ""
    if ext == ".svg":
        raw = path.read_text(encoding="utf-8", errors="replace")
        raw = re.sub(r"<\s*script\b[^>]*>.*?<\s*/\s*script\s*>", "", raw, flags=re.I | re.S)
        raw = re.sub(r"\s+on[a-z]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+)", "", raw, flags=re.I)
        body = f'<div class="vis-svg-inline">{raw}</div>'
    else:
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext, "image/png")
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        body = f'<img class="vis-img" src="data:{mime};base64,{b64}" alt="{e(cap)}"/>'
    return f'<div class="vis-card"><figure class="vis-crop">{body}<figcaption class="vis-figcap">{e(cap + sha)}</figcaption></figure></div>'


def render_finding(f, lang="zh"):
    blocks = []
    raw_vis = f.get("visuals") or ([f["visual"]] if f.get("visual") else [])
    for v in raw_vis:
        if not isinstance(v, dict):
            continue
        kind = v.get("kind")
        if kind == "vector_shift":
            blocks.append(render_vector_shift(v, lang))
        elif kind == "vector_below_zero":
            blocks.append(render_vector_below_zero(v, lang))
        elif kind == "image_match":
            blocks.append(render_image_match(v, lang))
    j = f.get("judgement") or {}
    for fig in j.get("figures") or []:
        blocks.append(render_figure_file(fig, lang))
    blocks = [b for b in blocks if b]
    return '<div class="vis-wrap">' + "".join(blocks) + "</div>" if blocks else ""
