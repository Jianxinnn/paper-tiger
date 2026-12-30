#!/usr/bin/env python3
"""Reproduce the numbers in the README. Needs network; files go to a temporary folder and are not redistributed.

    python tests/benchmark.py hdac6       # retracted Nature paper: panels named in the notice vs panels we flag
    python tests/benchmark.py replay      # fixed published-value columns, excluding generated values
    python tests/benchmark.py controls    # 300 public teaching datasets: how often does a strong lead appear?
"""
import csv
import hashlib
import http.client
import io
import os
import random
import re
import sys
import tempfile
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pt import data, tables  # noqa: E402

NAMED = ["Fig.4c", "Fig.4f", "ED Fig.5c", "ED Fig.5f", "ED Fig.6c", "ED Fig.6m", "ED Fig.9i", "ED Fig.10b", "ED Fig.10d", "ED Fig.10h", "ED Fig.10n"]
SPRINGER = "https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-024-08248-5/MediaObjects/41586_2024_8248_MOESM{}_ESM.xlsx"
REV = "1dcc2bf5f955cc1224a3e1307256e1fe86b68dae"
RDATA = "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/" + REV + "/datasets.csv"


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
        return r.read()


def hdac6():
    with tempfile.TemporaryDirectory() as d:
        def one(i):                                         # MOESM4 holds omics supplementary tables, not figure data
            p = Path(d) / ("%d.xlsx" % i)
            p.write_bytes(get(SPRINGER.format(i)))
            return tables.load_sheets(p, "MOESM%d" % i)
        with ThreadPoolExecutor(6) as ex:
            sheets = [s for part in ex.map(one, range(5, 18)) for s in part]
    found, _ = data.check(sheets)
    best, rank = {}, {"strong": 0, "medium": 1, "weak": 2}
    for f in found:
        for w in f["where"]:
            m = re.search(r"（((?:ED )?Fig\.\d+\w)", w)
            if m and rank[f["strength"]] < rank.get(best.get(m[1]), 3):
                best[m[1]] = f["strength"]
    for p in NAMED:
        print("%-11s %s" % (p, best.get(p, "—")))
    print("%d / %d named panels flagged; also flagged: %s" % (sum(p in best for p in NAMED), len(NAMED), ", ".join(sorted(set(best) - set(NAMED)))))


def _fetch(url):
    for _ in range(3):
        try:
            return url, get(url).decode("utf-8", "replace")
        except (OSError, http.client.HTTPException):         # dropped connections are common on long lists
            continue
    return url, None


def _control(job):
    url, text = job
    fd, name = tempfile.mkstemp(".csv")
    with io.open(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    try:
        return url, [(f["check"], f["observed"][0][:140]) for f in data.check(tables.load_sheets(name, url.split("/csv/")[1]))[0] if f["strength"] == "strong"]
    finally:
        os.unlink(name)


def controls(n=300, seed=1):
    rows = [r for r in csv.DictReader(io.StringIO(get(RDATA).decode())) if int(r["n_numeric"]) >= 3 and 20 <= int(r["Rows"]) <= 5000]
    random.Random(seed).shuffle(rows)
    with ThreadPoolExecutor(12) as ex:
        jobs = []
        for url, text in ex.map(_fetch, [r["CSV"] for r in rows[300:300 + n]]):
            if text is None:
                print("unavailable:", url)
            else:
                jobs.append((url, text))
    with ProcessPoolExecutor(min(8, os.cpu_count() or 2)) as ex:
        res = list(ex.map(_control, jobs, chunksize=4))
    for url, hits in res:
        for h in hits:
            print(url.split("/csv/")[1], *h)
    print("%d datasets, %d with a strong lead, %d seed-fingerprint matches" % (len(res), sum(bool(h) for _, h in res), sum(h[0] == "rng_fingerprint" for _, hs in res for h in hs)))


def replay():
    """One hit per comparison file. Do not feed replayed values, seeds or differences to the detector."""
    with (Path(__file__).parent / "fixtures/replay.csv").open(encoding="utf-8") as fh:
        manifest = list(csv.DictReader(fh))

    def fetch(row):
        url = "https://raw.githubusercontent.com/Metascience-Observatory-Reproductions/%s/main/compare.csv" % row["repo"]
        try:
            raw = get(url)
        except OSError:
            return None
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            return None
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        keep = [i for i, key in enumerate(rows[0]) if key.lower().split("_")[-1] == "published"]
        return tables.Sheet("published", "", [[r[i] if i < len(r) else "" for i in keep] for r in rows])

    hits = tested = 0
    with ThreadPoolExecutor(6) as ex:
        for row, sheet in zip(manifest, ex.map(fetch, manifest)):
            if not sheet:
                print("unavailable or changed:", row["repo"])
                continue
            tested += 1
            found = any(f["check"] == "rng_fingerprint" for f in data.check([sheet])[0])
            hits += found
            print("hit" if found else "miss", row["repo"])
    print("%d/%d files flagged, %d unavailable or changed" % (hits, tested, len(manifest) - tested))


if __name__ == "__main__":
    {"hdac6": hdac6, "controls": controls, "replay": replay}[sys.argv[1]]()
