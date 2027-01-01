"""Reglas v2 del módulo Yield, una a la vez y combinadas — LOCAL, read-only.

  YIELD_COST=real YIELD_SMOOTH=1 python -u scripts/yield_rules.py                 # elección (periodo ya visto)
  ... scripts/yield_rules.py --held C1                                            # pool-día en posición, para releer
  ... scripts/yield_rules.py --halves C1                                          # mitades de activos
  YIELD_OUT=yield_prev YIELD_DAYS=44 ... scripts/yield_rules.py --exam C1         # examen, una vez

Pre-registro: `reports/prereg_yield_v2_20261231.md`.
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("YIELD_COST", "real")
os.environ.setdefault("YIELD_SMOOTH", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import yield_study as ys          # noqa: E402

R = {"R1": dict(robust=True), "R2": dict(max_swap=.002), "R3": dict(max_premium=.001), "R4": dict(fast_exit=1.0), "R5": dict(rotate=2.0), "R6": dict(width_k=1.5),
     "R7": dict(market_floor=1.0)}


def mix(*k):
    return {a: b for x in k for a, b in R[x].items()}


CASES = {"base": {}, **R, "C1": mix("R1", "R2", "R3", "R6"), "C2": mix("R1", "R2", "R3", "R6", "R5"), "C3": mix("R1", "R2", "R3", "R6", "R4", "R7"), "C4": mix(*R)}
SPANS = {"todo": (14, None), "14-60": (14, 60), "60-105": (60, 105), "105-150": (105, None)}


def job(a):
    case, st, end, rival, half, held = a
    S, sig, nd = ys._CACHE.get("t") or ys._CACHE.setdefault("t", ys.prepare("tradfi"))
    names = sorted({s["perp"] for s in S})
    k = [i for i, s in enumerate(S) if half is None or names.index(s["perp"]) % 2 == half]
    h = set() if held else None
    r = ys.run([S[i] for i in k], [sig[i] for i in k], replace(ys.BASE, **CASES[case]), 5000, st, end or nd, rival, held=h)
    fee = {s["id"]: s["fee_h"] for s in S}
    return [(i, ys.T0 + d * ys.DAY, [float(x) for x in fee[i][d * 24:d * 24 + 24]]) for i, d in h] if held else r


def table(rows):
    J = [(c, a + o, b, rv, hf, False) for _, c, a, b, rv, hf in rows for o in range(7)]
    with ProcessPoolExecutor(6) as ex:
        res = list(ex.map(job, J, chunksize=7))
    out = {}
    for n, (lab, *_) in enumerate(rows):
        z = out[lab] = ys.summarize(res[7 * n:7 * n + 7], 5000)
        print(f"{lab:16s} {z['apr']*100:6.1f}% [{z['lo']*100:6.1f},{z['hi']*100:6.1f}] peor {z['worst']*100:5.2f}% caída {z['dd']*100:5.2f}% sem<0 {z['weeks_neg']}/{z['weeks']} uso {z['use']*100:3.0f}% "
              f"abre {z['opens']:4.1f} horas {z['hold']:4.0f} {z['top'][:-4]} {z['top_share']*100:.0f}% {z['exits']}", flush=True)
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        o = table([(f"{c} {s}", c, *SPANS[s], 1.0, None) for c in CASES for s in SPANS] + [(f"{c} rival", c, 14, None, 1.5, None) for c in CASES])
        (ys.OUT / "rules.json").write_text(json.dumps(o, indent=1, default=float), encoding="utf-8")
        print("\ncaso    todo   14-60  60-105 105-150 | peor tramo | rival +50 % | cumple")
        for c in CASES:
            v = [o[f"{c} {s}"]["apr"] * 100 for s in SPANS]
            rv = o[f"{c} rival"]["apr"] * 100
            print(f"{c:5s} " + " ".join(f"{x:7.1f}" for x in v) + f" | {min(v[1:]):7.1f} | {rv:7.1f} | {rv >= 4.5}")
    elif a[0] == "--held":
        with ProcessPoolExecutor(6) as ex:
            H = {f"{i}|{d}": f for r in ex.map(job, [(a[1], 14 + o, None, rv, None, True) for o in range(7) for rv in (1.0, 1.5)]) for i, d, f in r}
        f = ys.OUT / "held.json"
        old = json.loads(f.read_text()) if f.exists() else {}
        f.write_text(json.dumps(old | H))
        print("pool-día del caso", len(H), "nuevos", len(set(H) - set(old)))
    elif a[0] == "--halves":
        table([(f"{c} mitad {h}", c, 14, None, 1.0, h) for c in ("base", a[1]) for h in (0, 1)])
    elif a[0] == "--exam":
        table([(f"{c} {n}", c, 14, None, rv, None) for c in ("base", a[1]) for n, rv in (("examen", 1.0), ("rival", 1.5))])
