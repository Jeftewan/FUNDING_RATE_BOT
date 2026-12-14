#!/usr/bin/env python3
"""Consenso v2 (label = neto del motor v2) y monto sugerido por par — LOCAL, read-only.

Pre-registro: reports/prereg_profit_v2_20261213.md §B y §C (commit previo). Entrada: cache/engine_v2.pkl
(`engine_v2.py --run`), variante con el D calibrado.

    python scripts/consensus_sizing_study.py --d 0.4    # → reports/consensus_sizing_study_YYYYMMDD.md
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import profit_study as PS  # noqa: E402
from analysis import analysts as A  # noqa: E402
from binance_dataset import OUT_CSV  # noqa: E402
from tail_filter_study import traj  # noqa: E402

ENGINE = ROOT / "cache" / "engine_v2.pkl"
ROWS = ROOT / "cache" / "consensus_rows.pkl"
CAPS = ((5_000, 500.0), (10_000, 1000.0))
FEATS = ["p_prod", "relw", "log_oi_usd", "volatility_7d", "daily", "rng24", "vol7", "cost_a", "cost_b", "ext_age"]
MIN_TRAIN = 4


def ext_age(df: pd.DataFrame) -> pd.Series:
    """Días seguidos con funding ≥ 0.30 %/día hasta el día anterior a la entrada."""
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "interval_hours", "funding_ts"])
    fr = fr[fr.symbol.isin(df.sym.unique())]
    fr["daily"] = fr.rate * 24 / fr.interval_hours * 100
    fr["day"] = pd.to_datetime(fr.funding_ts, unit="ms").dt.floor("D")
    d = fr.groupby(["symbol", "day"]).daily.mean().reset_index()
    ages = {}
    for s, g in d.groupby("symbol"):
        run, out = 0, {}
        for day, v in zip(g.day, g.daily):
            out[day + pd.Timedelta(days=1)] = run = run + 1 if v >= 0.30 else 0
        ages[s] = out
    day = pd.to_datetime(df.t_ms, unit="ms").dt.floor("D")
    return pd.Series([ages.get(s, {}).get(x, 0) for s, x in zip(df.sym, day)], index=df.index, dtype=float)


def load(d) -> pd.DataFrame:
    e = pd.read_pickle(ENGINE)
    from engine_v2 import D_SET
    e = e[e.vi == D_SET.index(d)].copy()
    c = pd.read_pickle(ROWS).rename(columns={"symbol": "sym"}).sort_values("funding_ts")
    e = e.sort_values("t_ms")
    m = pd.merge_asof(e, c[["sym", "funding_ts", "p_prod", "relw", "log_oi_usd", "volatility_7d"]].rename(
        columns={"p_prod": "p_prod_c"}), left_on="t_ms", right_on="funding_ts", by="sym",
        direction="nearest", tolerance=120_000)
    m["p_prod"] = m.p_prod_c.fillna(m.p_prod)
    m["cost_a"], m["cost_b"] = m.a, m.b
    m["ext_age"] = ext_age(m)
    m["month"] = pd.to_datetime(m.t_ms, unit="ms").dt.to_period("M")
    return m


def v1_score(m: pd.DataFrame) -> pd.Series:
    A.load_table()
    tbl = A.table()
    out = []
    for r in m[["p_prod", "relw", "log_oi_usd", "volatility_7d"]].itertuples(index=False):
        vals = {k: (None if pd.isna(v) else float(v)) for k, v in zip(("p_prod", "relw", "log_oi_usd", "volatility_7d"), r)}
        ev = A.evaluate(vals, tbl)
        out.append(ev["consensus"] if ev else None)
    return pd.Series(out, index=m.index, dtype=float)


def v2_score(m: pd.DataFrame) -> tuple:
    """Walk-forward mensual: cortes, dirección y peso estimados con los meses previos."""
    months = sorted(m.month.unique())
    score = pd.Series(np.nan, index=m.index)
    log = []
    fired = m[m.frac > 0]
    for i, mo in enumerate(months):
        if i < MIN_TRAIN:
            continue
        tr = fired[fired.month < mo]
        spec = {}
        for f in FEATS:
            ics = tr.groupby("month").apply(lambda g: g[f].corr(g.net, method="spearman") if g[f].nunique() > 2 else np.nan).dropna()
            if len(ics) < 3:
                continue
            mean = ics.mean()
            stable = (np.sign(ics) == np.sign(mean)).mean()
            if abs(mean) >= 0.03 and stable >= 0.75:
                lo, hi = tr[f].quantile([1 / 3, 2 / 3])
                if hi > lo:
                    spec[f] = (lo, hi, np.sign(mean), abs(mean))
        log.append({"mes": str(mo), "votan": ", ".join(f"{k}{'+' if v[2] > 0 else '−'}" for k, v in spec.items())})
        te = m.month == mo
        if not spec:
            continue
        num = den = 0.0
        for f, (lo, hi, sgn, w) in spec.items():
            x = m.loc[te, f]
            v = np.where(x >= hi, 1, np.where(x <= lo, -1, 0)) * sgn
            v = np.where(x.isna(), 0, v)
            num = num + w * v
            den += w
        score[te] = 5.5 + 4.5 * num / den
    return score, pd.DataFrame(log)


def mult_consensus(s: pd.Series) -> np.ndarray:
    return np.where(s >= 6, 1.25, np.where(s <= 5, 0.75, 1.0))


def sizing(m: pd.DataFrame, usd: float, cap: float) -> dict:
    """Multiplicadores C1/C2/C3 (≤ 1: el cupo es el tope). C2 con p1 por celda estimado walk-forward."""
    f = m.p_prod.clip(lower=0) * 30 / 365                       # % del nocional en un hold de 30 d
    with np.errstate(divide="ignore", invalid="ignore"):
        ustar = ((f - m.cost_a) / (2 * m.cost_b)).clip(lower=100)
    c1 = np.minimum(1.0, ustar.fillna(usd) / usd)
    c2 = pd.Series(1.0, index=m.index)
    fired = m[m.frac > 0]
    for i, mo in enumerate(sorted(m.month.unique())):
        if i < MIN_TRAIN:
            continue
        tr = fired[fired.month < mo]
        qf, qv = tr.daily.quantile([1 / 3, 2 / 3]).to_numpy(), tr.vol7.quantile([1 / 3, 2 / 3]).to_numpy()
        cell = lambda x: (np.searchsorted(qf, x.daily.to_numpy()), np.searchsorted(qv, x.vol7.fillna(0).to_numpy()))  # noqa: E731
        a, b = cell(tr)
        p1 = tr.assign(ca=a, cb=b).groupby(["ca", "cb"]).net.quantile(0.01)
        te = m.month == mo
        ta, tb = cell(m[te])
        L = np.array([abs(min(p1.get((x, y), tr.net.quantile(0.01)), -0.5)) for x, y in zip(ta, tb)])
        c2[te] = np.minimum(1.0, 0.015 * cap / (L / 100) / usd)
    return {"C1 óptimo por costo": c1.to_numpy(), "C2 presupuesto de cola": c2.to_numpy(),
            "C3 = min(C1, C2)": np.minimum(c1, c2).to_numpy()}


def evaluate(m: pd.DataFrame, mults: dict, base: str):
    rows = []
    res = {}
    for cap, usd in CAPS:
        g0 = m[m.usd == usd]
        for name, mult in mults.items():
            g = g0.copy()
            g["net"] = g.net * np.asarray(mult)[g0.index]       # m tiene índice 0..n−1
            r = traj(g, cap, PS.SLOTS)
            p1 = float(np.percentile(g[g.frac > 0].net, 1))
            res[(name, cap)] = (r, p1)
    for (name, cap), (r, p1) in res.items():
        b, bp1 = res[(base, cap)]
        qb = b["quarters"].reindex(r["quarters"].index)
        qw = int((r["quarters"] >= qb).sum())
        ok = (r["mean"] > b["mean"] and r["p10"] >= b["p10"] - 0.05 and p1 >= bp1 and r["dd"] <= b["dd"] and qw >= 3) if name != base else None
        rows.append({"variante": name, "capital": cap, "%/mes": r["mean"], "Δ": r["mean"] - b["mean"], "p10": r["p10"],
                     "DD %": r["dd"], "p1 op %": p1, "trim ≥ base": f"{qw}/{len(r['quarters'])}",
                     "pasa": "" if ok is None else ("sí" if ok else "no")})
    return pd.DataFrame(rows)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--d", type=float, default=0.4)
    a = ap.parse_args()
    m = load(a.d).reset_index(drop=True)
    m["v1"] = v1_score(m)
    m["v2"], log = v2_score(m)
    m = m[m.v2.notna()].reset_index(drop=True)                     # solo meses de test del walk-forward
    one = np.ones(len(m))
    B = evaluate(m, {"v1 (prod)": mult_consensus(m.v1.fillna(5.5)), "v2": mult_consensus(m.v2)}, "v1 (prod)")
    sz = sizing(m, 1000.0, 10_000)
    C = evaluate(m, {"B0 monto fijo": one, "C4 consenso v1": mult_consensus(m.v1.fillna(5.5)), **sz}, "B0 monto fijo")
    C4 = evaluate(m, {"C4 consenso v1": mult_consensus(m.v1.fillna(5.5)), **sz}, "C4 consenso v1")
    fired = m[m.frac > 0]
    buckets = fired.assign(cb=pd.cut(fired.v2, [0, 4, 5, 6, 7, 10])).groupby("cb", observed=True).agg(
        n=("net", "size"), net=("net", "mean"), p1=("net", lambda s: np.percentile(s, 1)),
        adl=("case", lambda s: (s == 5).mean() * 100)).reset_index()
    buckets1 = fired.assign(cb=pd.cut(fired.v1, [0, 4, 5, 6, 7, 8.5, 10])).groupby("cb", observed=True).agg(
        n=("net", "size"), net=("net", "mean"), p1=("net", lambda s: np.percentile(s, 1)),
        adl=("case", lambda s: (s == 5).mean() * 100)).reset_index()
    from extremes_study import md
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    out = ROOT / "reports" / f"consensus_sizing_study_{today}.md"
    L = [f"# Consenso v2 y monto sugerido — motor v2 (ADL D = {a.d}) — {today}", "",
         "Pre-registro: `reports/prereg_profit_v2_20261213.md` §B–C. Solo meses de test del walk-forward "
         f"(desde el mes {MIN_TRAIN + 1}). Sizing por multiplicador del neto (escala lineal: conservador al reducir).", "",
         "## B · Consenso v1 (prod) por tramo en el motor v2", md(buckets1.astype({"cb": str}).round(2)), "",
         "## B · Consenso v2 por tramo", md(buckets.astype({"cb": str}).round(2)), "",
         "## B · Analistas que votan por mes (v2)", md(log), "",
         "## B · Gate v2 vs v1", md(B.round(2)), "",
         "## C · Monto sugerido vs monto fijo", md(C.round(2)), "",
         "## C · Monto sugerido vs consenso v1 (prod)", md(C4.round(2))]
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {out}")
    for t in (buckets1, buckets, B, C, C4):
        print(t.round(2).to_string(index=False))
    print(log.tail(3).to_string(index=False))


if __name__ == "__main__":
    main()
