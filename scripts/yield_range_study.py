"""Ancho del rango en Yield, con la regla C1 — LOCAL, read-only.

  python -u scripts/yield_range_study.py --parity        # reproduce base, C1 y C4
  python -u scripts/yield_range_study.py --paired        # parte 2: mismas entradas, distinto rango
  python -u scripts/yield_range_study.py --port          # parte 3: cartera completa
  python -u scripts/yield_range_study.py --held A B      # pool-día en posición, para releer su liquidez
  YIELD_OUT=yield_prev YIELD_DAYS=41 ... --exam A B      # jul–ago, informativo

Pre-registro: `reports/prereg_yield_range_20270101.md`.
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
import numpy as np                              # noqa: E402

from scripts import yield_rules as yr, yield_study as ys      # noqa: E402
from yieldfarm import decide, policy as pol     # noqa: E402

C1 = pol.RULES["C1"]
R7, LEN, SLOT = 7 ** .5, 14, 1700              # días por comparación pareada; capital de un cupo de 5.000 USD
KS = (1.0, 1.25, 1.75, 2.0, 2.5, 3.0)
CASES = [f"k{k:g}" for k in KS] + ["A2", "A3", "S1"]
NEAR = {"k1": ["k1.25"], "k1.25": ["k1"], "k1.75": ["k2"], "k2": ["k1.75", "k2.5"], "k2.5": ["k2", "k3"], "k3": ["k2.5"],
        "A2": ["A2x0.85", "A2x1.15"], "A3": ["A3x0.85", "A3x1.15"], "S1": ["S12h", "S48h"]}
WAIT = {"S1": 24, "S12h": 12, "S48h": 48}
SPANS = yr.SPANS


def best_width(m, D, sg, fund, swap, size, up, P, n=41):
    """A2: el medio rango entre 1,0 y 3,0 · σ · √7 con más neto esperado."""
    W = np.clip(np.linspace(1, 3, n) * sg * R7, P.width_min, P.width_max)
    return float(W[int(np.argmax([pol.net_apr(m, D, sg, fund, swap, size, up, P, w)["net"] for w in W]))])


def widths(S, sig, nd, case, rival=1.0, capital=5000):
    """Medio rango por pool y día, con datos hasta el cierre de `d−1`."""
    name, _, f = case.partition("x")
    f = float(f or 1)
    W = np.full((len(S), nd), np.nan)
    for i, s in enumerate(S):
        for d in range(ys.WARM, nd):
            g = sig[i][d]
            sg = g[decide.SIGMA]
            if np.isnan(sg):
                continue
            w = pol.width(sg, C1)
            if name[0] == "k":
                w = float(np.clip(float(name[1:]) * sg * R7, C1.width_min, C1.width_max))
            elif name == "A3":
                w = pol.width(max(sg, float(np.sqrt(np.nanmean(s["var"][d - 5:d])))), C1)
            elif name == "A2" and not np.isnan(g[decide.MARGIN_ROBUST]) and s["swap"] <= C1.max_swap and g[decide.DENSITY] >= C1.min_density:
                size = capital * C1.slot_frac / pol.capital_ratio(pol.leverage(w, g[decide.UP24], C1), C1)
                w = best_width(pol.expected_margin(g[decide.MARGIN_ROBUST] / rival, C1), g[decide.DENSITY] * rival, sg, g[decide.FUNDING], s["swap"], size, g[decide.UP24], C1)
            W[i, d] = np.clip(w * f, C1.width_min, C1.width_max)
    return W


def data():
    return ys._CACHE.get("t") or ys._CACHE.setdefault("t", ys.prepare("tradfi"))


def W_of(case, rival=1.0, capital=5000):
    k = ("W", case, rival, capital)
    return ys._CACHE.get(k) if k in ys._CACHE else ys._CACHE.setdefault(k, widths(*data(), case, rival, capital))


# ── Parte 2 ───────────────────────────────────────────────────────
def starts():
    S, sig, nd = data()
    return [(i, d) for d in range(ys.WARM, nd - LEN + 1) for i, s in enumerate(S) if decide.check(s, sig[i][d], d * 24, C1, 5000)[0] is None]


def paired(case):
    """Ganancia en USD de 14 días con un solo pool, por entrada."""
    S, sig, nd = data()
    P, out = replace(C1, slots=1), []
    W = None if case == "A0" else W_of(case)
    for i, d in starts():
        eq, _, st = ys.run([S[i]], [sig[i]], P, 5000, d, d + LEN, Wpos=None if W is None else W[i:i + 1], wait=WAIT.get(case, 0))
        out.append((eq[-1] - 5000, st.get("open", 0), st["slot_h"], st.get("fees", 0), st.get("lower", 0) + st.get("upper", 0)))
    return case, np.array(out, float)


def ci(x, groups, n=4000, seed=7):
    """IC 90 % de la media remuestreando grupos completos."""
    rng, G = np.random.default_rng(seed), np.unique(groups)
    a = np.array([(x[groups == g].sum(), (groups == g).sum()) for g in G], float)
    b = a[rng.integers(0, len(G), (n, len(G)))].sum(1)
    return np.percentile(b[:, 0] / b[:, 1], [5, 95])


def run_paired():
    S, _, _ = data()
    at = starts()
    sym = np.array([S[i]["perp"] for i, _ in at])
    blk = np.array([(d - ys.WARM) // 14 for _, d in at])
    names = sorted(set(sym))
    half = np.array([names.index(x) % 2 for x in sym])
    todo = ["A0"] + sorted({*CASES, *(z for v in NEAR.values() for z in v)})
    with ProcessPoolExecutor(int(os.environ.get("WORKERS", "5"))) as ex:
        R = dict(ex.map(paired, todo))
    k, out = 365 / LEN / SLOT * 100, {}
    print(f"{len(at)} entradas, {len(names)} activos, {len(set(blk))} bloques | A0: {R['A0'][:, 0].mean() * k:.1f} % anual sobre el cupo")
    for c in todo:
        x = (R[c][:, 0] - R["A0"][:, 0]) * k
        A = [ci(x, blk), ci(x, sym)]
        lo, hi = max(A, key=lambda z: z[1] - z[0])
        h = [x[half == j].mean() for j in (0, 1)]
        out[c] = dict(dif=x.mean(), lo=lo, hi=hi, mitades=h, abre=R[c][:, 1].mean(), horas=R[c][:, 2].mean(), comis=R[c][:, 3].mean(), bordes=R[c][:, 4].mean())
        print(f"{c:8s} {x.mean():+6.1f} pts [{lo:+6.1f}, {hi:+6.1f}] mitades {h[0]:+6.1f} {h[1]:+6.1f} | operaciones {out[c]['abre']:.2f} bordes {out[c]['bordes']:.2f} horas {out[c]['horas']:.0f} comisiones {out[c]['comis']:.1f} USD", flush=True)
    (ys.OUT / "range_paired.json").write_text(json.dumps(out, indent=1, default=float))


# ── Parte 3 ───────────────────────────────────────────────────────
def job(a):
    case, st, end, rival, half, capital, held = a
    S, sig, nd = data()
    names = sorted({s["perp"] for s in S})
    k = [i for i, s in enumerate(S) if half is None or names.index(s["perp"]) % 2 == half]
    W = None if case in ("A0", *WAIT) else W_of(case, rival, capital)[k]
    h = set() if held else None
    r = ys.run([S[i] for i in k], [sig[i] for i in k], C1, capital, st, end or nd, rival, held=h, W=W, wait=WAIT.get(case, 0))
    fee = {s["id"]: s["fee_h"] for s in S}
    return [(i, ys.T0 + d * ys.DAY, [float(x) for x in fee[i][d * 24:d * 24 + 24]]) for i, d in h] if held else r


def port(cases, rows=None):
    rows = rows or [(s, *SPANS[s], 1.0, None, 5000) for s in SPANS] + [("rival", 14, None, 1.5, None, 5000), ("mitad0", 14, None, 1.0, 0, 5000), ("mitad1", 14, None, 1.0, 1, 5000), ("850usd", 14, None, 1.0, None, 850)]
    J = [(c, a + o, b, rv, hf, cap, False) for c in cases for _, a, b, rv, hf, cap in rows for o in range(7)]
    with ProcessPoolExecutor(int(os.environ.get("WORKERS", "5"))) as ex:
        res = list(ex.map(job, J, chunksize=7 * len(rows)))
    out, n = {}, 0
    print("caso     " + " ".join(f"{r[0]:>8s}" for r in rows) + " | peor sem  caída  IC 90 %         abre horas uso  salidas")
    for c in cases:
        z = out[c] = {}
        for lab, *_, cap in rows:
            z[lab] = ys.summarize(res[n:n + 7], cap)
            n += 7
        t = z[rows[0][0]]
        print(f"{c:8s} " + " ".join(f"{z[r[0]]['apr'] * 100:8.1f}" for r in rows) + f" | {t['worst'] * 100:6.2f} {t['dd'] * 100:6.2f}  [{t['lo'] * 100:5.1f},{t['hi'] * 100:6.1f}] {t['opens']:5.1f} {t['hold']:5.0f} {t['use'] * 100:3.0f}%  {t['exits']}", flush=True)
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "--parity":
        r = yr.table([(f"{c}", c, 14, None, 1.0, None) for c in ("base", "C1", "C4")])
        print({k: round(v["apr"] * 100, 3) for k, v in r.items()})
        W = port(["A0", "k1.5"], [("todo", 14, None, 1.0, None, 5000)])
        print("C1 por la ruta nueva:", {k: round(v["todo"]["apr"] * 100, 3) for k, v in W.items()})
    elif a[0] == "--paired":
        run_paired()
    elif a[0] == "--port":
        o = port(["A0"] + (a[1:] or sorted({*CASES, *(z for v in NEAR.values() for z in v)})))
        (ys.OUT / f"range_port{'_2' if a[1:] else ''}.json").write_text(json.dumps(o, indent=1, default=float))
    elif a[0] == "--exam":
        port(["A0", *a[1:]], [("examen", 14, None, 1.0, None, 5000), ("rival", 14, None, 1.5, None, 5000)])
    elif a[0] == "--held":
        with ProcessPoolExecutor(int(os.environ.get("WORKERS", "5"))) as ex:
            H = {f"{i}|{d}": f for r in ex.map(job, [(c, 14 + o, None, rv, None, 5000, True) for c in ["A0", *a[1:]] for o in range(7) for rv in (1.0, 1.5)]) for i, d, f in r}
        f = ys.OUT / "held.json"
        old = json.loads(f.read_text()) if f.exists() else {}
        f.write_text(json.dumps(old | H))
        print("pool-día", len(H), "nuevos", len(set(H) - set(old)))
