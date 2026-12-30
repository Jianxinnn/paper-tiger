"""Seeded random-number fingerprints: do published values replay a common generator call?

The statistic (rounding tolerance, affine fit, bits after correcting for the search size) follows
Dan Elton's rngdetect (Apache-2.0). This is an independent, small re-implementation for authors
checking their own files.
"""
import bisect
import functools
import math
import random
from array import array
from statistics import NormalDist

SEEDS = sorted(set(list(range(0, 101)) + [42, 77, 88, 99, 100, 101, 111, 123, 128, 200, 256, 314, 321, 333, 404, 500, 512, 520,
                   666, 777, 888, 999, 1000, 1024, 1111, 1234, 1337, 2048, 3407, 4096, 5489, 10086, 12345, 31415, 65535,
                   114514, 123456, 20200101, 19260817] + list(range(2008, 2028))))
COMMON = {0, 1, 2, 3, 10, 42, 100, 123, 1234, 12345, 2020, 2021, 2022, 2023, 2024, 2025, 2026, 5489}
DEPTH, DEEP = 600, 3000                                     # draws indexed per seed; common seeds go deeper
MIN_BITS = 36.0
MAX_HITS, MAX_HITS_COARSE = 60_000, 200_000                 # index positions one lookup may inspect
MAX_COARSE = 60                                             # coarse columns per run that get the slower, longer windows


def _init_genrand(seed):
    mt = [seed & 0xFFFFFFFF]
    for i in range(1, 624):
        mt.append((1812433253 * (mt[-1] ^ (mt[-1] >> 30)) + i) & 0xFFFFFFFF)
    return mt


def _from_state(mt):
    r = random.Random()
    r.setstate((3, tuple(mt) + (624,), None))
    return r


def numpy_legacy(seed):
    return _from_state(_init_genrand(seed))


def numpy_uniform(seed, n):
    r = numpy_legacy(seed)
    return [r.random() for _ in range(n)]


def numpy_normal(seed, n):
    r, out = numpy_legacy(seed), []
    while len(out) < n:
        while True:
            a, b = 2 * r.random() - 1, 2 * r.random() - 1
            q = a * a + b * b
            if 0 < q < 1:
                break
        f = math.sqrt(-2 * math.log(q) / q)
        out += [f * b, f * a]
    return out[:n]


def python_uniform(seed, n):
    r = random.Random(seed)
    return [r.random() for _ in range(n)]


def python_gauss(seed, n):
    r = random.Random(seed)
    return [r.gauss(0, 1) for _ in range(n)]


def _r_unif(seed):
    s = seed & 0xFFFFFFFF
    for _ in range(50):
        s = (69069 * s + 1) & 0xFFFFFFFF
    st = []
    for _ in range(625):
        s = (69069 * s + 1) & 0xFFFFFFFF
        st.append(s)
    g = _from_state(st[1:])
    return lambda: min(max(g.getrandbits(32) * 2.3283064365386963e-10, 2.328306437080797e-10), 1 - 2.328306437080797e-10)


def r_runif(seed, n):
    u = _r_unif(seed)
    return [u() for _ in range(n)]


def r_rnorm(seed, n):
    u, inv, big = _r_unif(seed), NormalDist().inv_cdf, 134217728
    return [inv((int(big * u()) + u()) / big) for _ in range(n)]


GENERATORS = {
    "np.random.seed({s}); np.random.rand/uniform（MATLAB rng({s}); rand 同流）": numpy_uniform,
    "np.random.seed({s}); np.random.normal/randn": numpy_normal,
    "random.seed({s}); random.random/uniform": python_uniform,
    "random.seed({s}); random.gauss": python_gauss,
    "R set.seed({s}); runif": r_runif,
    "R set.seed({s}); rnorm": r_rnorm,
}
try:                                   # NumPy, when present, adds its modern generator
    import numpy as _np
    GENERATORS["np.random.default_rng({s}).random/uniform"] = lambda s, n: _np.random.default_rng(s).random(n).tolist()
    GENERATORS["np.random.default_rng({s}).normal"] = lambda s, n: _np.random.default_rng(s).standard_normal(n).tolist()
except ImportError:
    _np = None


def capped(y):
    """(low, high) limits where values pile up, as np.clip or min(x, cap) leaves them; None on an open side."""
    count, out = {}, []
    for v in y:
        count[v] = count.get(v, 0) + 1
    ks = sorted(count)
    for end, near in ((ks[0], ks[1:2]), (ks[-1], ks[-2:-1])):     # a tail thins out; a cap stacks up
        out.append(end if count[end] >= 5 and near and count[end] > 1.3 * count[near[0]] else None)
    return tuple(out)


def _wanders(y):
    """Neighbours that resemble each other rule out one independent draw per row."""
    n = len(y)
    m = sum(y) / n
    den = sum((v - m) ** 2 for v in y)
    return not den or abs(sum((a - m) * (b - m) for a, b in zip(y, y[1:])) / den) > max(0.3, 3 / math.sqrt(n))


class Index:
    """Streams indexed by the affine invariant (x1-x0)/(x2-x0), so each lookup is a range query."""

    def __init__(self, extra_seeds=()):
        extra = {int(s) for s in extra_seeds if 0 <= int(s) < 2 ** 32}
        self.streams, keys, ref = [], array("d"), array("q")
        for seed in sorted(set(SEEDS) | extra):
            hot = seed in COMMON or seed in extra
            for name, fn in GENERATORS.items():
                full = fn(seed, DEEP if hot else DEPTH)
                for stride in (1, 2, 3, 4) if hot else (1,):         # stride k: k groups drawn in turn, row by row
                    for lane in range(stride):
                        x = full[lane::stride]
                        sid = len(self.streams)
                        self.streams.append((name + ("，每 %d 个取 1 个" % stride if stride > 1 else ""), seed, x, (name, stride, lane)))
                        for o in range(min(len(x) - 2, DEEP if stride == 1 else 1200 // stride)):
                            d = x[o + 2] - x[o]
                            keys.append((x[o + 1] - x[o]) / d if d else math.inf)
                            ref.append(sid * DEEP + o)
        order = sorted(range(len(keys)), key=keys.__getitem__)
        self.keys = array("d", (keys[i] for i in order))
        self.ref = array("q", (ref[i] for i in order))
        self.size, self.coarse, self.skipped = len(keys), 0, 0

    def best(self, y, dec, n_series=1, win=12):
        """Whole series first; then windows, because one column often stacks several groups with their own mean and SD."""
        cap = capped(y) if len(y) >= 24 else (None, None)
        m = self.search(y, dec, n_series, cap) if len(y) <= DEEP else None
        if m or len(y) < win + 4:
            return m and dict(m, a=0, b=len(y))
        need = self._window(y, dec, n_series * 4)
        if need > win:
            return self._coarse(y, dec, n_series * 4, need)
        if any(c is not None for c in cap):
            win = min(len(y), max(win, math.ceil(win / max(0.4, 1 - sum(v in cap for v in y) / len(y))) + 2))
        step = max(win // 2, len(y) // 80)
        for s in range(0, len(y) - win + 1, step):
            m = self.search(y[s:s + win], dec, n_series * 4, cap)
            if m:
                e = s + win
                while e + 4 <= len(y):                               # extend while the same call still fits
                    k = self.search(y[s:e + 4], dec, n_series * 4, cap)
                    if not k or k["call"] != m["call"]:
                        break
                    m, e = k, e + 4
                return self._extend(y, dec, m, s, e, cap) if e - s >= 24 else dict(m, a=s, b=e)
        return None

    def _window(self, y, dec, n_series):
        """Rows needed before a match outweighs the search; coarse rounding needs more of them."""
        n, sds = len(y), []                                      # spread within groups, not between them
        for s in range(0, n - 23, max(24, n // 9)):
            w = y[s:s + 24]
            m = sum(w) / 24
            sds.append(math.sqrt(sum((v - m) ** 2 for v in w) / 24))
        sd = sorted(sds)[len(sds) // 2] if sds else 0
        per = 2 * 1.5 * 0.5 * 10 ** -dec / (sd * math.sqrt(2 * math.pi)) if sd else 1
        return math.ceil((MIN_BITS + math.log2(self.size * max(1, n_series))) / -math.log2(per)) + 3 if per < 0.5 else n + 1

    def _coarse(self, y, dec, n_series, win):
        """Few, longer windows for columns whose rounding is large next to their spread."""
        cap = capped(y)
        win = math.ceil(win / max(0.5, 1 - sum(v in cap for v in y) / len(y))) + 4    # capped rows carry no scale information
        starts = [s for s in sorted({0, (len(y) - win) // 2, len(y) - win}) if s >= 0 and not _wanders(y[s:s + win])]
        if win > min(len(y), 90) or not starts:
            return None
        if self.coarse >= MAX_COARSE:
            self.skipped += 1
            return None
        self.coarse += 1
        for s in starts:
            m = self.search(y[s:s + win], dec, n_series, cap, MAX_HITS_COARSE)
            if m:
                return self._extend(y, dec, m, s, s + win, cap)
        return None

    def _extend(self, y, dec, m, s, e, cap=(None, None)):
        """Regenerate the matched call past the indexed depth and follow it as far as it still fits."""
        name, stride, lane = m["stream"]
        lead = m["offset"] - s                                   # stream position of row 0
        full = GENERATORS[name](m["seed"], (max(0, lead) + len(y) + 1) * stride)[lane::stride]
        tol = 1.5 * 0.5 * 10 ** -dec
        first = max(0, -lead)
        a, b = m["scale"], m["shift"]

        def fits(i):
            v = a * full[lead + i] + b
            return abs(v - y[i]) <= tol or (y[i] == cap[1] and v >= y[i] - tol) or (y[i] == cap[0] and v <= y[i] + tol)
        while True:
            s0, e0 = s, e
            while e < len(y) and fits(e):
                e += 1
            while s > first and fits(s - 1):
                s -= 1
            if (s, e) == (s0, e0):
                break
            free = [i for i in range(s, e) if y[i] not in cap]       # a longer run pins the scale more tightly
            a, b = _fit([full[lead + i] for i in free], [y[i] for i in free])
        bits = m["bits"] * (e - s) / max(1, m["n"])
        return dict(m, a=s, b=e, offset=lead + s, scale=a, shift=b, bits=bits, replayed=[round(a * full[lead + i] + b, dec) for i in range(s, min(e, s + 6))],
                    capped=[c for c in cap if c is not None and c in y[s:e]])

    def search(self, y, dec, n_series=1, cap=(None, None), limit=MAX_HITS):
        """Best match for series y printed to `dec` decimals, or None."""
        n = len(y)
        lo, hi = min(y), max(y)
        if n < 8 or hi == lo or len(set(y)) < 6:
            return None
        mean = sum(y) / n
        sd = math.sqrt(sum((v - mean) ** 2 for v in y) / n)
        tol = max(1.5 * 0.5 * 10 ** -dec, 1e-7 * (hi - lo))
        per = 2 * tol / (sd * math.sqrt(2 * math.pi))
        if per >= 1:
            return None
        free = [k for k in range(n) if y[k] not in cap]
        if len(free) < 8:
            return None
        bits = -(len(free) - 2) * math.log2(per) - math.log2(self.size * max(1, n_series))
        if bits < MIN_BITS:
            return None
        # anchor on the triple whose invariant leaves the fewest candidate positions
        e, pick = 2 * tol, None
        wide = sorted(range(n - 2), key=lambda u: -abs(y[u + 2] - y[u]))[:12] if limit > MAX_HITS else []
        for u in [*range(0, n - 2, max(1, (n - 2) // 24)), *wide]:
            d2, d1 = y[u + 2] - y[u], y[u + 1] - y[u]
            if abs(d2) <= 2 * e or y[u] in cap or y[u + 1] in cap or y[u + 2] in cap:
                continue
            ends = [(d1 + s1 * e) / (d2 + s2 * e) for s1 in (-1, 1) for s2 in (-1, 1)]
            i, stop = bisect.bisect_left(self.keys, min(ends)), bisect.bisect_right(self.keys, max(ends))
            if pick is None or stop - i < pick[0]:
                pick = (stop - i, u, i, stop)
        if pick is None or pick[0] > limit:
            return None
        _, t, i, stop = pick
        d2 = y[t + 2] - y[t]
        probe = sorted(free, key=lambda k: -abs(y[k] - y[t]))[:4]
        while i < stop:
            sid, o = divmod(self.ref[i], DEEP)
            i += 1
            start = o - t
            x = self.streams[sid][2]
            if start < 0 or start + n > len(x):
                continue
            dx = x[o + 2] - x[o]
            a = d2 / dx
            slack = tol * (1 + 2 / abs(dx))
            b = y[t] - a * x[o]
            if any(abs(a * x[start + k] + b - y[k]) > slack + slack * abs(x[start + k] - x[o]) for k in probe):
                continue
            seg = x[start:start + n]
            a, b = _fit([seg[k] for k in free], [y[k] for k in free])
            if all(abs(a * v + b - w) <= tol or (w == cap[1] and a * v + b >= w - tol) or (w == cap[0] and a * v + b <= w + tol) for v, w in zip(seg, y)):
                name, seed, _, stream = self.streams[sid]
                return {"call": name.replace("{s}", str(seed)), "seed": seed, "offset": start, "scale": a, "shift": b, "n": n, "stream": stream,
                        "bits": bits, "replayed": [round(a * v + b, dec) for v in seg[:6]],
                        "capped": [c for c in cap if c is not None and c in y]}
        return None


def _fit(x, y):
    """Least-squares scale and shift."""
    mx, my = sum(x) / len(x), sum(y) / len(y)
    a = sum((v - mx) * (w - my) for v, w in zip(x, y)) / sum((v - mx) ** 2 for v in x)
    return a, my - a * mx


@functools.lru_cache(maxsize=2)
def index(extra_seeds=()):
    return Index(extra_seeds)
