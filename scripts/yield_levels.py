"""¿Los soportes y resistencias mantienen el precio más tiempo dentro de un rango? — LOCAL, read-only.

  python -u scripts/yield_levels.py --fetch     # velas de Yahoo a cache/yield_levels
  python -u scripts/yield_levels.py [--daily]   # prueba

Pre-registro: `reports/prereg_yield_range_20270101.md`, parte 1. Sin niveles falsos a la misma distancia no se puede concluir nada: un borde
lejano dura más por estar lejos. Por eso los bordes (en σ) se barajan entre fechas del mismo activo y trimestre.
"""
import json
import sys
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = ROOT / "cache" / "yield_levels"
KINDS = ("N1", "N2", "N3")
K0, LO, HI, PAD = 1.5, .75, 2.5, .25          # · σ · √7; el margen tras el nivel va en σ
R7 = 7 ** .5
CAP, WARM, MIN_DAYS = 20, 61, 120             # sesiones


# ── Niveles (funciones puras) ─────────────────────────────────────
def daily(c, v, day):
    """Máximo, mínimo y cierre de cada sesión, y dónde empieza y termina."""
    end = np.r_[np.flatnonzero(np.diff(day)), len(day) - 1] + 1
    beg = np.r_[0, end[:-1]]
    return np.array([c[a:b].max() for a, b in zip(beg, end)]), np.array([c[a:b].min() for a, b in zip(beg, end)]), c[end - 1], beg, end


def sigma(close, t, n=14):
    r = np.diff(close[t - n:t + 1])
    return float(np.sqrt((r ** 2).mean()))


def levels(kind, t, s, c, v, D):
    """Niveles (en log-precio) visibles al cierre de la sesión `t`. `c` en log; `D` = `daily(...)`."""
    hi, lo, _, beg, end = D
    if kind == "N3":
        return np.array([hi[t - 19:t + 1].max(), lo[t - 19:t + 1].min()])
    if kind == "N1":
        p = []
        for j in range(t - 59, t - 2):                          # el extremo se confirma 3 sesiones después
            a = slice(max(0, j - 3), j + 4)
            if hi[j] == hi[a].max():
                p.append(hi[j])
            if lo[j] == lo[a].min():
                p.append(lo[j])
        p, out, g = np.sort(p), [], []
        for x in p:
            if g and x - g[0] > .25 * s:
                if len(g) >= 2:
                    out.append(np.mean(g))
                g = []
            g.append(x)
        if len(g) >= 2:
            out.append(np.mean(g))
        return np.array(out)
    a = slice(beg[t - 29], end[t])
    x, w = c[a], v[a]
    b = ((x - x.min()) / (.25 * s)).astype(int)
    h = np.bincount(b, weights=w)
    h = np.convolve(np.r_[0, h, 0], np.ones(3) / 3, "same")
    k = np.flatnonzero((h[1:-1] >= h[:-2]) & (h[1:-1] > h[2:]) & (h[1:-1] >= 1.5 * h[1:-1].mean()))
    return x.min() + (k + .5) * .25 * s


def edges(lv, x, s):
    """(abajo, arriba, hay nivel abajo, hay nivel arriba) en σ: cada borde, 0,25 σ tras el nivel más cercano que quepa en la banda."""
    out, has = [], []
    for sgn in (-1, 1):
        d = sgn * (lv - x) / s
        d = d[d > 0] + PAD
        d = d[(d >= LO * R7) & (d <= HI * R7)]
        out.append(d.min() if len(d) else K0 * R7)
        has.append(len(d) > 0)
    return (*out, *has)


# ── Duración ──────────────────────────────────────────────────────
def paths(c, D, ts, sg, cap=CAP):
    """Por entrada: máximo y mínimo acumulados del recorrido en σ, y su largo en barras."""
    _, _, close, _, end = D
    return [(np.maximum.accumulate(z), np.maximum.accumulate(-z), len(z)) for t, s in zip(ts, sg) for z in [(c[end[t]:end[t + cap]] - close[t]) / s]]


def stay(P, a, b):
    """Barras hasta el primer cierre fuera de `(−a, b)`; `a` y `b` admiten varios valores."""
    up, dn, n = P
    return np.minimum(np.minimum(np.searchsorted(up, b), np.searchsorted(dn, a)) + 1, n)


def bounce(P, z, at):
    """¿Revierte 0,5 σ antes de pasar 0,5 σ del nivel situado en `at` (σ, con signo)? None si no lo toca o no se resuelve."""
    y = z if at > 0 else -z
    k = np.flatnonzero(y >= abs(at))
    if not len(k):
        return None
    r = y[k[0]:]
    i, j = np.flatnonzero(r <= abs(at) - .5), np.flatnonzero(r >= abs(at) + .5)
    i, j = i[0] if len(i) else 10 ** 9, j[0] if len(j) else 10 ** 9
    return None if i == j else bool(i < j)


def study(c, v, day, kind, reps=200, seed=7):
    """Un activo. → [(mes, duración real, duración media con bordes barajados, toques: real, barajado)]."""
    rng = np.random.default_rng(seed)
    c = np.log(c)
    D = daily(c, v, day)
    close = D[2]
    T = [t for t in range(WARM, len(close) - CAP)]
    E, keep, sg = [], [], []
    for t in T:
        s = sigma(close, t)
        if not s > 0:
            continue
        e = edges(levels(kind, t, s, c, v, D), close[t], s)
        if e[2] or e[3]:
            E.append(e)
            keep.append(t)
            sg.append(s)
    if len(keep) < 30:
        return []
    E, per = np.array(E, float), paths(c, D, keep, sg)
    d0 = np.array([int(day[D[3][t]]) for t in keep])            # días desde 1970
    q, mon = d0 // 91, d0 // 30
    out = []
    for g in np.unique(q):
        k = np.flatnonzero(q == g)
        if len(k) < 5:
            continue
        idx = np.array([rng.permutation(len(k)) for _ in range(reps)])
        for n, i in enumerate(k):
            sh = E[k[idx[:, n]]]
            z = (c[D[4][keep[i]]:D[4][keep[i] + CAP]] - close[keep[i]]) / sg[i]
            bz = [bounce(per[i], z, sg_ * (E[i][m] - PAD)) for m, sg_ in ((0, -1), (1, 1)) if E[i][m + 2]]
            bs = [bounce(per[i], z, sg_ * (r[m] - PAD)) for r in sh[:20] for m, sg_ in ((0, -1), (1, 1)) if r[m + 2]]
            out.append((int(mon[i]), float(stay(per[i], E[i][0], E[i][1])), float(stay(per[i], sh[:, 0], sh[:, 1]).mean()),
                        sum(b is True for b in bz), sum(b is not None for b in bz), sum(b is True for b in bs), sum(b is not None for b in bs)))
    return out


def gain(r):
    return r[:, 1].mean() / r[:, 2].mean() - 1


def verdict(R, n=4000, seed=7):
    """`R`: {activo: filas}. → ganancia de duración, IC 96,7 % por mes, mitades y rebotes."""
    names = sorted(a for a in R if len(R[a]))
    X = np.concatenate([np.c_[np.array(R[a], float), np.full(len(R[a]), i)] for i, a in enumerate(names)])
    rng, ms = np.random.default_rng(seed), np.unique(X[:, 0])
    A = np.array([X[X[:, 0] == m][:, 1:3].sum(0) for m in ms])
    b = A[rng.integers(0, len(ms), (n, len(ms)))].sum(1)
    b = b[:, 0] / b[:, 1] - 1
    mid = np.median(X[:, 0])
    half = [gain(X[X[:, 0] <= mid]), gain(X[X[:, 0] > mid]), gain(X[X[:, 7] % 2 == 0]), gain(X[X[:, 7] % 2 == 1])]
    lo, hi = np.percentile(b, [100 / 60, 100 - 100 / 60])
    return dict(n=len(X), activos=len(names), meses=len(ms), horas=X[:, 1].mean(), control=X[:, 2].mean(), ganancia=gain(X), lo=lo, hi=hi, mitades=half,
                rebote=X[:, 3].sum() / max(1, X[:, 4].sum()), rebote_control=X[:, 5].sum() / max(1, X[:, 6].sum()), toques=int(X[:, 4].sum()),
                pasa=bool(gain(X) >= .10 and lo > 0 and min(half) > 0))


# ── Datos ─────────────────────────────────────────────────────────
def yahoo(s, q):
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{s}?{q}"
    for _ in range(3):
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20))["chart"]["result"][0]
            z = r["indicators"]["quote"][0]
            return [[t, a, b or 0] for t, a, b in zip(r["timestamp"], z["close"], z["volume"]) if a]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(3)
        except Exception:
            time.sleep(2)
    return None


def fetch():
    from yieldfarm import sources as so
    OUT.mkdir(exist_ok=True)
    mk = {x["symbol"]: float(x["markPrice"]) for x in so.http(so.FAPI + "/fapi/v1/premiumIndex")}
    perps = sorted({p["perp"] for p in json.loads((ROOT / "cache/yield/pools.json").read_text())["pools"] if p["kind"] == "tradfi"})
    ok, no = [], []
    for p in perps:
        s = {"XAUUSDT": "GC=F"}.get(p, p[:-4])
        h = yahoo(s, "interval=1h&range=730d")
        time.sleep(.4)
        if not h or len({t // 86400 for t, *_ in h}) < MIN_DAYS or abs(h[-1][1] / mk.get(p, 1e9) - 1) > .10:
            no.append(f"{p[:-4]}({0 if not h else len({t // 86400 for t, *_ in h})} d{'' if not h else f', {h[-1][1] / mk.get(p, 1e9) - 1:+.0%}'})")
            continue
        d = yahoo(s, "interval=1d&range=10y")
        time.sleep(.4)
        (OUT / f"{p[:-4]}.json").write_text(json.dumps({"h": h, "d": d or []}))
        ok.append(p[:-4])
    print(len(ok), "activos:", *ok)
    print("fuera:", *no)


def _one(a):
    f, kind, key = a
    b = np.array(json.loads(Path(f).read_text())[key], float)
    return Path(f).stem, kind, study(b[:, 1], b[:, 2], (b[:, 0] // 86400).astype(int), kind) if len(b) > 200 else []


if __name__ == "__main__":
    if "--fetch" in sys.argv:
        fetch()
        sys.exit()
    key = "d" if "--daily" in sys.argv else "h"
    jobs = [(str(f), k, key) for k in KINDS for f in sorted(OUT.glob("*.json")) if f.stem != "result"]
    with ProcessPoolExecutor(6) as ex:
        got = list(ex.map(_one, jobs))
    res = {}
    for k in KINDS:
        r = res[k] = verdict({a: z for a, kk, z in got if kk == k})
        print(f"{k} n={r['n']} activos={r['activos']} meses={r['meses']} | dura {r['horas']:.1f} vs {r['control']:.1f} barras: {r['ganancia']:+.1%} [{r['lo']:+.1%}, {r['hi']:+.1%}] | "
              f"mitades {' '.join(f'{x:+.1%}' for x in r['mitades'])} | rebote {r['rebote']:.1%} vs {r['rebote_control']:.1%} ({r['toques']} toques) | {'PASA' if r['pasa'] else 'no pasa'}", flush=True)
    (ROOT / "cache" / f"yield_levels_{key}.json").write_text(json.dumps(res, indent=1, default=float))
