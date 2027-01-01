"""Predictor que anticipa pools, contra C1 — LOCAL, read-only. Pre-registro: `reports/prereg_yield_v3_predictor.md`.

  python -u scripts/yield_predict.py
"""
import json
import math
import os
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

os.environ.setdefault("YIELD_COST", "real")
os.environ.setdefault("YIELD_SMOOTH", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import yield_ml as ym                         # noqa: E402
from scripts import yield_rules as yr                      # noqa: E402
from scripts import yield_study as ys                      # noqa: E402
from yieldfarm import features as ft                       # noqa: E402

warnings.filterwarnings("ignore")
C1 = replace(ys.BASE, **yr.CASES["C1"])


def job(a):
    score, start, end, rival = a
    S, sig, _ = ys._CACHE.get("p") or ys._CACHE.setdefault("p", ys.prepare("tradfi"))
    # el modelo predice el margen sin rivales extra: se diluye igual que la regla
    return ys.run(S, sig, C1, 5000, start, end, rival, None if score is None else score / rival, None, score is not None)


def clf(X, y, T, nd):
    from sklearn.ensemble import HistGradientBoostingClassifier as HGB
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    M = {"logistica": lambda: make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=2000)),
         "hgb": lambda: HGB(max_iter=150, learning_rate=.04, max_leaf_nodes=8, min_samples_leaf=40, l2_regularization=5, random_state=0)}
    P = {n: np.full(len(y), np.nan) for n in M}
    for t in range(ft.MIN_DAYS + ym.H + ym.MIN_TRAIN, nd, 7):
        tr, te = (T + ym.H <= t) & ~np.isnan(y), (T >= t) & (T < t + 7)
        if te.any() and tr.sum() > 150 and 10 < y[tr].sum() < tr.sum() - 10:
            for n, mk in M.items():
                P[n][te] = mk().fit(X[tr], y[tr]).predict_proba(X[te])[:, 1]
    return P


def main():
    from sklearn.metrics import roc_auc_score as auc
    t0 = time.time()
    A, B = ys.prepare("tradfi"), ys.prepare("crypto")
    nd, S, sig = A[2], A[0] + B[0], A[1] + B[1]
    X, y, T, I = ym.table(S, nd)
    first, cut = ft.MIN_DAYS + ym.H + ym.MIN_TRAIN, nd - ym.HOLD
    parts = {"adelante": (first, cut), "reservado": (cut, nd)}
    out = {}
    g = np.array([sig[i][d] for i, d in zip(I, T)])
    rule = ys.pol.expected_margin(g[:, 6], ys.BASE)
    notyet = np.array([S[i]["kind"] == "tradfi" and S[i]["swap"] <= .002 and ys.pol.eligible(z[4], z[5], ys.BASE) for i, z in zip(I, g)]) & (rule < 1.3)
    hit = np.where(np.isnan(y), np.nan, np.exp(y) > 1.5)
    # se entrena con todos los que hoy no son buenos; se evalúa en los operables
    low = rule < 1.3
    pa = {n: np.full(len(y), np.nan) for n in ("logistica", "hgb")}
    for n, v in clf(X[low], hit[low], T[low], nd).items():
        pa[n][low] = v
    pa["orden m14"], pa["orden m3"] = X[:, ft.FEATURE_NAMES.index("m14")], g[:, 7]
    print("A · anticipar: pools que hoy no son buenos")
    for part, (a, b) in parts.items():
        m = notyet & (T >= a) & (T < b - (ym.H if part == "adelante" else 0)) & ~np.isnan(hit) & np.all([~np.isnan(v) for v in pa.values()], 0)
        base = hit[m].mean()
        for n, v in pa.items():
            top = v[m] >= np.quantile(v[m], .9)
            r = out[f"A|{part}|{n}"] = dict(n=int(m.sum()), base=float(base), auc=float(auc(hit[m], v[m])), top=float(hit[m][top].mean()), lift=float(hit[m][top].mean() / base))
            print(f"  {part:10s} {n:10s} n {r['n']:4d} base {base*100:4.1f}% AUC {r['auc']:.3f} acierto 10 % alto {r['top']*100:4.1f}% ({r['lift']:.2f}x)", flush=True)
    P = ym.walk(X, y, T, nd)
    jobs, key = [], []
    for part, (a, b) in parts.items():
        mats = {"C1": None}
        for n in ("ridge", "hgb"):
            full, veto = (np.full((len(A[0]), nd), np.nan) for _ in range(2))
            for i, d, v, r in zip(I, T, P[n], rule):
                if i < len(A[0]) and not math.isnan(v):
                    full[i, d], veto[i, d] = math.exp(v), min(math.exp(v), r) if not math.isnan(r) else np.nan
            mats[f"predictor {n}"], mats[f"veto {n}"] = full, veto
        for n, sc in mats.items():
            for rv in (1.0, 1.5):
                for o in range(7):
                    jobs.append((sc, a + o, b, rv))
                    key.append((part, n, rv))
    with ProcessPoolExecutor(6) as ex:
        res = list(ex.map(job, jobs, chunksize=4))
    print("B · cartera")
    for k in dict.fromkeys(key):
        z = ys.summarize([r for q, r in zip(key, res) if q == k], 5000)
        out["B|" + "|".join(map(str, k))] = {x: z[x] for x in ("apr", "worst", "dd", "use", "opens", "weeks_neg", "weeks", "top")}
        print(f"  {k[0]:10s} {k[1]:16s} rival {k[2]} {z['apr']*100:6.1f}% peor {z['worst']*100:5.2f}% caída {z['dd']*100:5.2f}% sem<0 {z['weeks_neg']}/{z['weeks']} uso {z['use']*100:3.0f}% abre {z['opens']:.1f} {z['top'][:-4]}")
    (ys.OUT / "predict.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    print(f"{time.time()-t0:.0f} s")


if __name__ == "__main__":
    main()
