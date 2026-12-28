#!/usr/bin/env python3
"""Riesgo de cola en Alpha: ¿qué lo anticipa y conviene castigarlo? — LOCAL, read-only.

Pre-registro: reports/prereg_estrategias_20261228.md §1B. Requiere velas 1h (_bars), funding y cache/engine_v2.pkl.

    python -u scripts/tail_hazard_study.py --panel     # panel diario de todos los perps → cache/tail_panel.pkl
    python -u scripts/tail_hazard_study.py --h4        # re-simula la salida por riesgo → cache/tail_h4.pkl
    python -u scripts/tail_hazard_study.py             # informe → reports/tail_hazard_study_YYYYMMDD.md
"""
import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _bars as B  # noqa: E402
import _study as ST  # noqa: E402

PANEL = ROOT / "cache" / "tail_panel.pkl"
H4 = ROOT / "cache" / "tail_h4.pkl"
ENGINE = ROOT / "cache" / "engine_v2.pkl"
FEATS = ["rng24", "vol7", "lvol", "daily", "pre7", "abs7", "lage"]
DROP, WIN_H, HORIZON_D = 0.30, 4, 7
D_VI = 1                                # engine_v2.D_SET[1] = 0,30
PENALTY = 0.30 * 100 * 52               # H1: pierde 30 % del nocional si hay cola en 7 d, anualizado
Q_THR, THR_DAYS = 0.97, 180
CAPS = ((5_000, 500.0), (10_000, 1000.0))


def features_at(a: np.ndarray, i: np.ndarray) -> pd.DataFrame:
    """Factores en la apertura de la vela i con velas < i (nada posterior)."""
    ts, h, l, c, qv = a[:, 0], a[:, 2], a[:, 3], a[:, 4], a[:, 5]
    H, L, C = pd.Series(h), pd.Series(l), pd.Series(c)
    rng = ((H.rolling(24).max() / L.rolling(24).min() - 1) * 100).to_numpy()
    dlog = np.log(C).diff(24)
    # desviación de los 7 retornos diarios que terminan en la vela
    parts = np.column_stack([dlog.shift(24 * k).to_numpy() for k in range(7)])
    vol = np.full(len(a), np.nan)
    ok = ~np.isnan(parts).any(1)
    vol[ok] = parts[ok].std(1) * 100
    qv24 = pd.Series(qv).rolling(24).sum().to_numpy()
    r7 = ((C / C.shift(168) - 1) * 100).to_numpy()
    j = i - 1
    return pd.DataFrame({"t_ms": ts[i].astype(np.int64), "rng24": rng[j], "vol7": vol[j],
                         "lvol": np.log10(np.maximum(qv24[j], 1)), "pre7": r7[j], "abs7": np.abs(r7[j]),
                         "lage": np.log10(np.maximum((ts[i] - ts[0]) / ST.DAY, 1))})


def crash_label(a: np.ndarray, i: np.ndarray) -> np.ndarray:
    """1 si en los 7 d siguientes alguna vela marca un mínimo ≥ 30 % bajo el máximo de las 4 h previas; NaN sin datos."""
    prev = pd.Series(a[:, 2]).rolling(WIN_H, min_periods=1).max().shift(1).to_numpy()
    hit = (a[:, 3] <= prev * (1 - DROP)).astype(float)
    cs = np.r_[0, np.cumsum(hit)]
    n = HORIZON_D * 24
    e = i + n
    y = np.full(len(i), np.nan)
    ok = e <= len(a)
    y[ok] = (cs[e[ok]] - cs[i[ok]] > 0).astype(float)
    y[~ok & (cs[-1] - cs[np.minimum(i, len(a))] > 0)] = 1.0          # ya cayó aunque falten días
    return y


def one_symbol(job):
    sym, f_ts, daily = job
    a = B.load(f"{sym}USDT")
    if a is None or len(a) < 24 * 9:
        return None
    t = a[:, 0].astype(np.int64)
    i = np.flatnonzero((t % ST.DAY == 0) & (t >= pd.Timestamp("2024-01-01").value // 10**6))
    i = i[i >= 24 * 8]
    if not len(i):
        return None
    d = features_at(a, i)
    d["y"] = crash_label(a, i)
    k = np.searchsorted(f_ts, d.t_ms.to_numpy(), "right")
    lo = np.searchsorted(f_ts, d.t_ms.to_numpy() - ST.DAY, "right")
    cs = np.r_[0, np.cumsum(daily)]
    d["daily"] = np.where(k > lo, (cs[k] - cs[lo]) / np.maximum(k - lo, 1), np.nan)
    d.insert(0, "sym", sym)
    return d[d.lvol >= 5]


def tradfi() -> set:
    import json
    from refresh_data import exchange_info
    fut, _ = exchange_info()
    f = ROOT / "cache" / "binance" / "tradfi_all.json"
    s = sorted({x["baseAsset"] for x in fut if x.get("contractType") == "TRADIFI_PERPETUAL"})
    f.write_text(json.dumps(s))
    return set(s)


def build_panel(workers=8):
    from binance_dataset import OUT_CSV
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "interval_hours", "funding_ts"]).sort_values("funding_ts")
    fr = fr[~fr.symbol.isin(tradfi())]
    jobs = [(s, g.funding_ts.to_numpy(np.int64), (g.rate * 2400 / g.interval_hours).to_numpy())
            for s, g in fr.groupby("symbol")]
    with ProcessPoolExecutor(workers) as ex:
        out = [d for d in ex.map(one_symbol, jobs, chunksize=8) if d is not None]
    p = pd.concat(out, ignore_index=True).dropna(subset=FEATS)
    p.to_pickle(PANEL)
    print(f"panel: {len(p):,} filas, {p.sym.nunique()} perps, eventos {p.y.sum():.0f} ({p.y.mean() * 100:.2f} %)")


# ── Riesgo semanal ──────────────────────────────────────────────────────
class Hazard:
    """Logística estandarizada con recorte; un ajuste por semana con labels ya cerrados."""

    def __init__(self, panel):
        self.p = panel.sort_values("t_ms")
        self.t = self.p.t_ms.to_numpy()
        self.fits = {}

    def fit(self, week):
        if week not in self.fits:
            from sklearn.linear_model import LogisticRegression
            cut = week * ST.WEEK - (HORIZON_D * ST.DAY)
            tr = self.p.iloc[: np.searchsorted(self.t, cut)]
            tr = tr[tr.y.notna()]
            X = tr[FEATS].to_numpy(float)
            lo, hi = np.percentile(X, 1, axis=0), np.percentile(X, 99, axis=0)
            X = np.clip(X, lo, hi)
            mu, sd = X.mean(0), X.std(0) + 1e-9
            m = LogisticRegression(max_iter=300).fit((X - mu) / sd, tr.y.to_numpy(int))
            self.fits[week] = (lo, hi, mu, sd, m.coef_[0], float(m.intercept_[0]))
        return self.fits[week]

    def predict(self, df):
        out = np.full(len(df), np.nan)
        week = (df.t_ms // ST.WEEK).to_numpy()
        X = df[FEATS].to_numpy(float)
        for w in np.unique(week):
            lo, hi, mu, sd, b, b0 = self.fit(int(w))
            k = week == w
            out[k] = 1 / (1 + np.exp(-(b0 + ((np.clip(X[k], lo, hi) - mu) / sd) @ b)))
        return out


def ops_features(e: pd.DataFrame) -> pd.DataFrame:
    """Añade los factores 1h a cada operación del motor (el mismo cálculo que el panel)."""
    from binance_dataset import OUT_CSV
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "interval_hours", "funding_ts"]).sort_values("funding_ts")
    keys = e[["sym", "t_ms"]].drop_duplicates()
    out = []
    for sym, g in keys.groupby("sym"):
        a = B.load(f"{sym}USDT")
        if a is None:
            continue
        i = np.searchsorted(a[:, 0], g.t_ms.to_numpy(), "right") - 1      # vela en curso: solo se usan las anteriores
        i = np.maximum(i, 1)
        d = features_at(a, i)
        d["t_ms"] = g.t_ms.to_numpy()
        f = fr[fr.symbol == sym]
        ft, dv = f.funding_ts.to_numpy(np.int64), (f.rate * 2400 / f.interval_hours).to_numpy()
        k, lo = np.searchsorted(ft, d.t_ms, "right"), np.searchsorted(ft, d.t_ms - ST.DAY, "right")
        cs = np.r_[0, np.cumsum(dv)]
        d["daily"] = np.where(k > lo, (cs[k] - cs[lo]) / np.maximum(k - lo, 1), np.nan)
        d.insert(0, "sym", sym)
        out.append(d)
    return pd.concat(out, ignore_index=True)


def thresholds(op: pd.DataFrame, col: str) -> pd.Series:
    """Percentil 97 de los candidatos de los 180 d previos a la semana de la decisión."""
    d = op.sort_values("t_ms")
    t, x = d.t_ms.to_numpy(), d[col].to_numpy()
    out = {}
    for w in np.unique(t // ST.WEEK):
        a, b = np.searchsorted(t, [w * ST.WEEK - THR_DAYS * ST.DAY, w * ST.WEEK])
        out[w] = np.nanpercentile(x[a:b], Q_THR * 100) if b - a >= 500 else np.inf
    return (op.t_ms // ST.WEEK).map(out)


def h4_work(job):
    """Re-simula cada operación cerrándola el primer día en que el riesgo supera su umbral."""
    import engine_v2 as V2
    import profit_study as PS
    import _exec_engine as E
    sym, months, fund, cost, ops, hz_t, hz_hit = job
    d = E.load(sym, months)
    if d is None:
        return []
    S = E.Sym(sym, d, fund, cost)
    v = V2.prod_var(0.30)
    out = []
    for r in ops.itertuples():
        k = np.searchsorted(hz_t, r.in_ms, "right")
        hit = np.flatnonzero(hz_hit[k:] & (hz_t[k:] < r.out_ms))
        if not len(hit):
            continue
        t = int(np.searchsorted(S.ts, r.t_ms))
        hold = int((hz_t[k + hit[0]] - r.t_ms) // 60_000)
        if t + hold >= S.n - PS.MTM_TAIL:
            continue
        x = PS.lifecycle(S, t, r.usd, v, hold)
        if x:
            out.append((sym, r.t_ms, r.usd, x["net"], int(S.ts[min(x["t_out"], S.n - 1)]), x["case"]))
    return out


def load_ops():
    e = pd.read_pickle(ENGINE)
    e = e[(e.vi == D_VI) & (e.frac > 0)].copy()
    f = ops_features(e)
    e = e.drop(columns=["rng24", "vol7", "daily"]).merge(f, on=["sym", "t_ms"], how="left")
    return e


def export(hz):
    """Artefacto de producción (analysis/tail_risk.py): logística de la semana en curso y descuento ajustado."""
    import json
    from exit_study import LOSS_ADL, P_ADL, PENALTY as ADJUSTED
    week = int(time.time() * 1000 // ST.WEEK)
    lo, hi, mu, sd, b, b0 = hz.fit(week)
    out = {"version": datetime.now(timezone.utc).strftime("%Y%m%d"), "feats": FEATS, "horizon_days": HORIZON_D, "drop": DROP,
           "p_adl": P_ADL, "loss_adl_pct": LOSS_ADL, "penalty": round(ADJUSTED, 4), "b0": b0,
           **{k: [float(x) for x in v] for k, v in (("lo", lo), ("hi", hi), ("mu", mu), ("sd", sd), ("coef", b))}}
    (ROOT / "models" / "tail_risk.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"→ models/tail_risk.json (semana {week}, descuento {out['penalty']})")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", action="store_true")
    ap.add_argument("--h4", action="store_true")
    ap.add_argument("--export", action="store_true", help="coeficientes de esta semana → models/tail_risk.json")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    t0 = time.time()
    if a.panel:
        return build_panel(a.workers)
    panel = pd.read_pickle(PANEL)
    hz = Hazard(panel)
    if a.export:
        return export(hz)
    e = load_ops()
    e["P"] = hz.predict(e.fillna({k: 0 for k in FEATS}))
    # ¿la logística aporta sobre rng24? Fuera de muestra: 2026 en el panel de todos los perps
    oos = panel[(panel.t_ms >= pd.Timestamp("2026-01-01").value // 10**6) & panel.y.notna()].copy()
    oos["P"] = hz.predict(oos)
    a_log, a_rng = ST.auc(oos.P, oos.y), ST.auc(oos.rng24, oos.y)
    col = "P" if a_log >= a_rng + 0.01 else "rng24"
    u1 = e.drop_duplicates(["sym", "t_ms"])[["sym", "t_ms", col]]
    e = e.merge(u1.assign(U=thresholds(u1, col))[["sym", "t_ms", "U"]], on=["sym", "t_ms"], how="left")
    e["risky"] = e[col] > e.U
    if a.h4:
        import _exec_engine as E
        syms = E.cached_symbols()
        fund, cost = E.funding_table(syms), E.cost_table()
        px = panel[panel.sym.isin(e.sym.unique())].copy()
        px["R"] = hz.predict(px) if col == "P" else px.rng24
        u = e.assign(w=e.t_ms // ST.WEEK).groupby("w").U.first()
        px["hit"] = px.R > (px.t_ms // ST.WEEK).map(u).fillna(np.inf)
        jobs = []
        for s, g in e.groupby("sym"):
            h = px[px.sym == s].sort_values("t_ms")
            if h.hit.any() and s in fund:
                jobs.append((s, syms[s], fund[s], cost(s), g[["t_ms", "in_ms", "out_ms", "usd"]],
                             h.t_ms.to_numpy(), h.hit.to_numpy()))
        with ProcessPoolExecutor(a.workers) as ex:
            rows = [r for x in ex.map(h4_work, jobs) for r in x]
        pd.DataFrame(rows, columns=["sym", "t_ms", "usd", "net4", "out4", "case4"]).to_pickle(H4)
        print(f"h4: {len(rows)} operaciones cambian de salida ({time.time() - t0:.0f}s)")
        return
    report(panel, oos, e, a_log, a_rng, col)


def report(panel, oos, e, a_log, a_rng, col):
    e = e.merge(pd.read_pickle(H4), on=["sym", "t_ms", "usd"], how="left")
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    L = [f"# Riesgo de cola en Alpha — {today}", "", "Pre-registro: `reports/prereg_estrategias_20261228.md` §1B.", "",
         f"Panel: {len(panel):,} días-perp, {panel.sym.nunique()} perps, {panel.y.mean() * 100:.2f} % con caída ≥ 30 % en 4 h "
         f"en los 7 d siguientes. Operaciones del motor (D 0,3): {len(e):,}, {e.sym.nunique()} tokens, entradas "
         f"{pd.to_datetime(e.t_ms.min(), unit='ms'):%Y-%m-%d} → {pd.to_datetime(e.t_ms.max(), unit='ms'):%Y-%m-%d}.", ""]
    # 1. factores
    q = oos[oos.t_ms >= ST.Q0]
    e["tail"] = ((e.net <= -4) | (e.case == 5)).astype(int)
    e["loss"] = (e.net <= -4).astype(int)
    g = e[e.usd == 1000].assign(w=lambda d: d.t_ms // ST.WEEK).groupby(["sym", "w"])
    tw = g[FEATS + ["P"]].mean().assign(loss=g.loss.max(), t_ms=g.t_ms.min()).reset_index()
    twq = tw[tw.t_ms >= ST.Q0]
    rows = [{"factor": k, "caída, 2026": ST.auc(oos[k], oos.y), "caída, Q": ST.auc(q[k], q.y),
             "pérdida motor, C": ST.auc(tw[tw.t_ms < ST.Q0][k], tw[tw.t_ms < ST.Q0].loss),
             "pérdida motor, Q": ST.auc(twq[k], twq.loss)} for k in FEATS + ["P"]]
    fac = pd.DataFrame(rows).sort_values("caída, Q", ascending=False)
    L += ["## 1. ¿Qué anticipa la cola? (AUC; 0,5 = azar)",
          f"Eventos: {int(oos.y.sum())} días-perp en 2026, {int(q.y.sum())} en Q; token-semanas con pérdida del motor en Q: "
          f"{int(twq.loss.sum())} de {len(twq)}.", "", ST.md(fac), "",
          f"Logística {a_log:.3f} frente a `rng24` {a_rng:.3f} → se usa **{col}**.", ""]
    # 2. por tramo de riesgo
    b = e[(e.usd == 1000)].copy()
    rk = b[col].rank(pct=True)
    b["tramo"] = pd.cut(rk, [0, .25, .5, .75, .9, .97, 1], labels=["0–25", "25–50", "50–75", "75–90", "90–97", "97–100"])
    for name, x in (("C", b[b.t_ms < ST.Q0]), ("Q", b[b.t_ms >= ST.Q0])):
        t = x.groupby("tramo", observed=True).agg(n=("net", "size"), neto=("net", "mean"), p1=("net", lambda s: s.quantile(.01)),
                                                 perdida=("loss", lambda s: s.mean() * 100),
                                                 adl=("case", lambda s: (s == 5).mean() * 100)).reset_index()
        L += [f"## 2{'a' if name == 'C' else 'b'}. Neto del motor por percentil de riesgo — {name}", ST.md(t), ""]
    # 3. variantes
    def variants(x):
        r = x.copy()
        r["score"] = r.p_prod
        h1 = r.assign(score=r.p_prod - PENALTY * r.P, size=lambda d: (d.score > 0).astype(float))
        h2 = r.assign(size=(~r.risky).astype(float))
        h3 = r.assign(size=np.where(r.risky, 0.5, 1.0))
        k = r.net4.notna()
        h4 = r.assign(net=r.net4.where(k, r.net), out_ms=r.out4.where(k, r.out_ms), case=r.case4.where(k, r.case))
        return {"base": r, "H1 castigo": h1, "H2 bloquear": h2, "H3 medio tamaño": h3, "H4 salida": h4}

    verdict = {}
    for cap, usd in CAPS:
        vs = variants(e[e.usd == usd])
        res = {}
        for name, r in vs.items():
            s = r.assign(net=np.where((r.case == 5) & (r.net < 0), 2 * r.net, r.net))
            res[name] = {(lab, st): ST.simulate(x, "score", t0=a_, t1=b_)
                         for st, x in (("n", r), ("s", s)) for lab, a_, b_ in (("C", None, ST.Q0), ("Q", ST.Q0, None))}
        b0, tab = res["base"], []
        if cap == 10_000:                                     # serie del carry vigente, para correlaciones y cartera
            pd.to_pickle({(n, st): pd.concat([r[("C", st)]["daily"], r[("Q", st)]["daily"]]).groupby(level=0).sum() / 100
                          for n, r in res.items() for st in "ns"}, ROOT / "cache" / "alpha_daily.pkl")
        qb = pd.concat([ST.quarters(b0[("C", "s")]["daily"]), ST.quarters(b0[("Q", "s")]["daily"])])
        for name, r in res.items():
            qs = pd.concat([ST.quarters(r[("C", "s")]["daily"]), ST.quarters(r[("Q", "s")]["daily"])])
            ok_a = all(r[(p, "s")]["month"] >= b0[(p, "s")]["month"] for p in "CQ")
            ok_b = all(r[(p, "n")]["month"] >= b0[(p, "n")]["month"] - 0.10 for p in "CQ")
            pool = lambda z: np.concatenate([z[(p, "s")]["taken"].net.to_numpy() for p in "CQ"])  # noqa: E731
            e1 = lambda v: float(np.sort(v)[: max(1, int(np.ceil(len(v) * .01)))].mean())  # noqa: E731
            es_r, es_b = e1(pool(r)), e1(pool(b0))
            ok_c = es_r >= 0.75 * es_b
            wins = int((qs.reindex(qb.index) >= qb - 1e-9).sum())
            ok_d = wins >= 0.75 * len(qb)
            ok = name != "base" and ok_a and ok_b and ok_c and ok_d
            verdict.setdefault(name, []).append(ok)
            tab.append({"variante": name, "C": r[("C", "n")]["month"], "Q": r[("Q", "n")]["month"],
                        "C estrés": r[("C", "s")]["month"], "Q estrés": r[("Q", "s")]["month"],
                        "peor 1 % estrés": es_r, "caída C": r[("C", "s")]["dd"], "caída Q": r[("Q", "s")]["dd"],
                        "ops Q": r[("Q", "n")]["ops"], "trim ≥ base": f"{wins}/{len(qb)}",
                        "gate a/b/c/d": "".join("✓" if z else "✗" for z in (ok_a, ok_b, ok_c, ok_d)),
                        "pasa": "—" if name == "base" else ("sí" if ok else "no")})
        L += [f"## 3. Cartera de {cap:,} USD (%/mes sobre el capital, 5 cupos, 1x)", ST.md(pd.DataFrame(tab)), ""]
    win = [k for k, v in verdict.items() if k != "base" and all(v)]
    L += [f"**Veredicto: {'pasa ' + ', '.join(win) if win else 'ninguna variante pasa'}.**"]
    out = ROOT / "reports" / f"tail_hazard_study_{today}.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
