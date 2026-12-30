"""Distribution functions and consistency arithmetic (no SciPy needed)."""
import math

EPS = 1e-15


def _betacf(a, b, x):
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 500):
        m2 = 2 * m
        for aa in (m * (b - m) * x / ((a + m2 - 1) * (a + m2)), -(a + m) * (a + b + m) * x / ((a + m2) * (a + m2 + 1))):
            d = 1.0 + aa * d
            d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
            c = 1.0 + aa / c
            c = c if abs(c) > 1e-300 else 1e-300
            h *= d * c
        if abs(d * c - 1.0) < EPS:
            break
    return h


def betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    return bt * _betacf(a, b, x) / a if x < (a + 1) / (a + b + 2) else 1.0 - bt * _betacf(b, a, 1 - x) / b


def gammaq(a, x):
    if x <= 0:
        return 1.0
    if x < a + 1:
        s = t = 1.0 / a
        n = a
        for _ in range(1000):
            n += 1
            t *= x / n
            s += t
            if t < s * EPS:
                break
        return max(0.0, 1.0 - s * math.exp(-x + a * math.log(x) - math.lgamma(a)))
    b, c = x + 1 - a, 1e300
    d = 1 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1 / (d if abs(d) > 1e-300 else 1e-300)
        c = b + an / c
        c = c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        if abs(d * c - 1) < EPS:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def p_t(t, df):
    return betainc(df / 2.0, 0.5, df / (df + t * t))


def p_f(f, d1, d2):
    return betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f)) if f > 0 else 1.0


def p_chi2(x, df):
    return gammaq(df / 2.0, x / 2.0)


def p_z(z):
    return math.erfc(abs(z) / math.sqrt(2))


def p_r(r, df):
    return 0.0 if abs(r) >= 1 else p_t(r * math.sqrt(df / (1 - r * r)), df)


def decimals(s):
    s = str(s).strip().rstrip("%")
    if "e" in s.lower():
        return 0
    return len(s.split(".")[1]) if "." in s else 0


def half(s):
    """Half a unit in the last printed place, with slack for either rounding convention."""
    return 0.5 * 10 ** -decimals(s) * (1 + 1e-9) + 1e-12


def grim(mean, n, items=1):
    """Can a mean of n*items integers print as `mean`? Returns (possible, nearest attainable mean)."""
    m, total = float(mean), n * items
    h = half(mean)
    cand = [k / total for k in (math.floor(m * total), math.ceil(m * total))]
    best = min(cand, key=lambda c: abs(c - m))
    return abs(best - m) <= h, best


def grim_testable(mean, n, items=1):
    return n * items < 10 ** decimals(mean)


def grimmer(mean, sd, n):
    """GRIMMER for single-item integers: does an integer sum of squares with the right parity exist?"""
    if not grim(mean, n)[0]:
        return False
    m, s, hm, hs = float(mean), float(sd), half(mean), half(sd)
    for total in range(math.ceil((m - hm) * n - 1e-9), math.floor((m + hm) * n + 1e-9) + 1):
        lo, hi = max(0.0, s - hs), s + hs
        for div in (n - 1, n):                      # sample or population SD
            a = lo * lo * div + total * total / n
            b = hi * hi * div + total * total / n
            for ss in range(math.ceil(a - 1e-7), math.floor(b + 1e-7) + 1):
                if (ss - total) % 2 == 0:           # x and x^2 have equal parity
                    return True
    return False


def two_group(m1, s1, n1, m2, s2, n2):
    """Range of |t| that the printed means and SDs allow, across pooled and Welch versions."""
    if n1 < 1 or n2 < 1 or n1 + n2 <= 2:
        raise ValueError("每组样本量须为正且总样本量须大于 2")
    f = [float(x) for x in (m1, s1, m2, s2)]
    d, hd = abs(f[0] - f[2]), half(m1) + half(m2)
    out = []
    for sign in (-1, 1):
        a, b = max(0.0, f[1] - sign * half(s1)), max(0.0, f[3] - sign * half(s2))
        diff = max(0.0, d + sign * hd)
        pooled = math.sqrt(((n1 - 1) * a * a + (n2 - 1) * b * b) / (n1 + n2 - 2) * (1 / n1 + 1 / n2))
        welch = math.sqrt(a * a / n1 + b * b / n2)
        out += [diff / x if x > 0 else math.inf for x in (pooled, welch)]
    return min(out), max(out)
