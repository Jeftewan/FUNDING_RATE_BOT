"""Selector de pools: regla de 14 días contra ridge y HistGB — LOCAL, read-only.

  python -u scripts/yield_ml.py

Pre-registro §6: validación hacia adelante con purga de 7 días; las 4 últimas semanas quedan reservadas. La cartera es la misma del estudio
(`yield_study.run`) y solo cambia el margen esperado.
"""
import json
import math
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts import yield_study as ys                       # noqa: E402
from yieldfarm import features as ft                        # noqa: E402

H, HOLD, MIN_TRAIN = 7, 28, 35
warnings.filterwarnings("ignore")


def table(S, nd):
    X, y, T, I = [], [], [], []
    for i, s in enumerate(S):
        q = ft.daily(s, nd)
        for d in range(ft.MIN_DAYS, nd):
            v = ft.build(q, d)
            if v is None:
                continue
            a = slice(d, d + H)
            full = d + H <= nd and not np.isnan(s["D"][a]).all() and not np.isnan(s["var"][a]).any()
            X.append(v)
            y.append(ft.log_margin(s["fee_d"][a], np.where(np.isinf(s["Dt"][a]), np.nan, s["Dt"][a]), s["var"][a]) if full else np.nan)
            T.append(d)
            I.append(i)
    return np.array(X), np.array(y), np.array(T), np.array(I)


def models():
    from sklearn.ensemble import HistGradientBoostingRegressor as HGB
    from sklearn.linear_model import RidgeCV
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return {"ridge": lambda: make_pipeline(StandardScaler(), RidgeCV(np.logspace(-1, 4, 12))),
            "hgb": lambda: HGB(max_iter=150, learning_rate=.04, max_leaf_nodes=8, min_samples_leaf=60, l2_regularization=5, random_state=0)}


def walk(X, y, T, nd):
    """Predicción de cada día con un modelo entrenado solo con objetivos ya cerrados (`T + 7 ≤ t`)."""
    k14 = ft.FEATURE_NAMES.index("m14")
    P = {"regla": np.log(np.maximum(.05, 1 + ys.BASE.shrink * (np.exp(X[:, k14]) - 1)))}
    for n, mk in models().items():
        P[n] = np.full(len(y), np.nan)
        for t in range(ft.MIN_DAYS + H + MIN_TRAIN, nd, 7):
            tr = (T + H <= t) & ~np.isnan(y)
            te = (T >= t) & (T < t + 7)
            if tr.sum() > 150 and te.any():
                P[n][te] = mk().fit(X[tr], y[tr]).predict(X[te])
    return P


def _job(a):
    score, start, end = a
    S, sig, _ = ys._CACHE.get("tradfi") or ys._CACHE.setdefault("tradfi", ys.prepare("tradfi"))
    return ys.run(S, sig, ys.BASE, 5000, start, end, 1.0, score)


def export():
    """Modelo en sombra para producción: HistGB con todas las filas cerradas. No decide nada (`reports/yield_predictor_20261231.md`)."""
    import joblib
    A, B = ys.prepare("tradfi"), ys.prepare("crypto")
    X, y, _, _ = table(A[0] + B[0], A[2])
    ok = ~np.isnan(y)
    v = "yield_" + time.strftime("%Y%m%d", time.gmtime(ys.T0 + A[2] * 86400))
    out = Path(__file__).resolve().parent.parent / "models" / "yield_model.joblib"
    joblib.dump({"model": models()["hgb"]().fit(X[ok], y[ok]), "version": v, "features": ft.FEATURE_NAMES, "rows": int(ok.sum())}, out)
    print(out.name, v, int(ok.sum()), "filas", out.stat().st_size, "bytes")


def main():
    t0 = time.time()
    A, B = ys.prepare("tradfi"), ys.prepare("crypto")
    nd, S = A[2], A[0] + B[0]
    X, y, T, I = table(S, nd)
    P = walk(X, y, T, nd)
    from scipy.stats import spearmanr
    first, cut = ft.MIN_DAYS + H + MIN_TRAIN, nd - HOLD
    tradfi = np.array([S[i]["kind"] == "tradfi" for i in I])
    out = {"filas": len(y), "pools": int(len(set(I)))}
    jobs, key = [], []
    for part, (a, b) in {"adelante": (first, cut), "reservado": (cut, nd)}.items():
        for n, p in P.items():
            m = (T >= a) & (T < b - (H if part == "adelante" else 0)) & ~np.isnan(y) & ~np.isnan(p) & tradfi
            ic = [spearmanr(p[m & (T == d)], y[m & (T == d)])[0] for d in sorted(set(T[m])) if (m & (T == d)).sum() >= 6]
            out[f"{part}|{n}"] = {"n": int(m.sum()), "mae": float(np.abs(p[m] - y[m]).mean()), "ic": float(np.nanmean(ic)) if ic else None}
            sc = np.full((len(A[0]), nd), np.nan)
            for i, d, v in zip(I, T, p):
                if i < len(A[0]) and not math.isnan(v):
                    sc[i, d] = math.exp(v)
            for o in range(7):
                jobs.append((sc, a + o, b))
                key.append(f"{part}|{n}")
    with ProcessPoolExecutor(6) as ex:
        res = list(ex.map(_job, jobs))
    print(f"filas {len(y)} pools {len(set(I))}; margen medio de los modelos en {len(ft.FEATURE_NAMES)} variables")
    for k in dict.fromkeys(key):
        r = ys.summarize([z for q, z in zip(key, res) if q == k], 5000)
        out[k] |= {"apr": r["apr"], "worst": r["worst"], "dd": r["dd"], "use": r["use"], "top": r["top"]}
        z = out[k]
        print(f"{k:20s} n {z['n']:5d} MAE {z['mae']:.3f} IC {z['ic'] or float('nan'):.3f} | {z['apr']*100:5.1f}% peor {z['worst']*100:5.2f}% caída {z['dd']*100:5.2f}% uso {z['use']*100:.0f}% {z['top']}")
    for n in ("ridge", "hgb"):
        g = {p: out[f"{p}|{n}"]["mae"] <= .95 * out[f"{p}|regla"]["mae"] and out[f"{p}|{n}"]["apr"] >= out[f"{p}|regla"]["apr"]
             and out[f"{p}|{n}"]["worst"] >= out[f"{p}|regla"]["worst"] for p in ("adelante", "reservado")}
        out[f"puerta|{n}"] = g
        print("PUERTA", n, g, "→", "PASA" if all(g.values()) else "SOMBRA")
    from sklearn.inspection import permutation_importance as pi
    tr, te = (T + H <= cut) & ~np.isnan(y), (T >= cut) & ~np.isnan(y)
    mdl = models()["ridge"]().fit(X[tr], y[tr])
    if te.sum() > 30:
        q = pi(mdl, X[te], y[te], n_repeats=5, random_state=0).importances_mean
        out["importancia"] = {ft.FEATURE_NAMES[i]: round(float(q[i]), 3) for i in np.argsort(-q)[:8]}
        print("importancia", out["importancia"])
    (ys.OUT / "ml.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    print(f"{time.time()-t0:.0f} s")


if __name__ == "__main__":
    export() if "--export" in sys.argv else main()
