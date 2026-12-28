#!/usr/bin/env python3
"""§1A · ¿Recalibrar o re-entrenar el modelo? M0–M4 en el trimestre reciente (Q) y en el historial (C).

Label al corte: una fila cuya salida aún no ocurrió en el corte usa el funding acumulado hasta ese momento, y se exigen
≥ 7 d de vida a todas. Así los últimos meses no quedan llenos solo de salidas rápidas (malas).

    python -u scripts/ml_recalib_study.py --preds     # entrena los folds → cache/recalib_preds.pkl
    python -u scripts/ml_recalib_study.py             # gate → reports/ml_recalib_study_YYYYMMDD.md
"""
import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _study as ST  # noqa: E402
import ml_binance as mb  # noqa: E402
import ml_v2  # noqa: E402
from analysis.ml_features import FEATURE_NAMES  # noqa: E402
from analysis.signal_features import SIGNAL_FEATURES, signal_features  # noqa: E402

PREDS = ROOT / "cache" / "recalib_preds.pkl"
SIG_CSV = ROOT / "cache" / "binance" / "signals_1h.csv"
ENGINE = ROOT / "cache" / "engine_v2.pkl"
DAY = ST.DAY
MIN_AGE = 7 * DAY
M0_END = pd.Timestamp("2026-10-09").value // 10**6
C0 = pd.Timestamp("2025-10-01").value // 10**6
SIG0 = pd.Timestamp("2026-02-01").value // 10**6
SPECS = {   # nombre: (pagos ≤ 0 para salir, tope en días, ventana en días, vida media, columnas)
    "M0r": (2, 14, 91, None, FEATURE_NAMES),            # receta del vigente (2.º pago, 14 d, 3 meses)
    "M2": (3, 30, None, None, FEATURE_NAMES),
    "M3": (3, 30, None, 90, FEATURE_NAMES),
    "M4": (3, 30, None, 90, FEATURE_NAMES + SIGNAL_FEATURES),
}


# ── Labels al corte ─────────────────────────────────────────────────────
class Labels:
    """Salida y funding acumulado por fila; `at(cut)` valora a mercado lo que seguía abierto en `cut`."""

    def __init__(self, df, fr, k, max_days):
        self.exit_ms = np.full(len(df), np.iinfo(np.int64).max)
        self.k0 = np.zeros(len(df), int)
        self.fund = np.full(len(df), np.nan)
        self.t = df.funding_ts.to_numpy(np.int64)
        self.fee = np.where(df.alpha.to_numpy() == 1, ml_v2.FEE_ALPHA, ml_v2.FEE_CEX)
        self.groups = []
        pos = df.groupby("symbol").indices
        for sym, g in fr.groupby("symbol"):
            if sym not in pos:
                continue
            ix = pos[sym]
            ts, r = g.funding_ts.to_numpy(np.int64), g.rate.to_numpy(float)
            cs = np.r_[0.0, np.cumsum(r)]
            neg = np.r_[0, np.cumsum(r <= 0)]
            n = len(r)
            m = np.arange(n)
            run = np.zeros(n, bool)
            run[k - 1:] = (neg[k:] - neg[:-k]) == k                     # k pagos seguidos ≤ 0 que terminan en m
            nxt = np.minimum.accumulate(np.where(run, m, n)[::-1])[::-1]
            i = np.searchsorted(ts, self.t[ix], "right") - 1             # pago de la fila; se cobra desde i+1
            a = np.where(i + k < n, nxt[np.minimum(i + k, n - 1)], n)
            b = np.searchsorted(ts, self.t[ix] + max_days * DAY, "right") - 1
            b = np.where(self.t[ix] + max_days * DAY <= ts[-1], b, n)    # tope aún no alcanzado
            e = np.minimum(a, b)
            ok = e < n
            self.exit_ms[ix[ok]] = ts[e[ok]]
            self.fund[ix[ok]] = cs[e[ok] + 1] - cs[i[ok] + 1]
            self.k0[ix] = i + 1
            self.groups.append((ix, ts, cs))

    def at(self, cut):
        """(net_frac, días, válido) con lo conocido en `cut` (ms)."""
        closed = self.exit_ms <= cut
        fund = np.where(closed, self.fund, np.nan)
        days = np.where(closed, (np.minimum(self.exit_ms, cut) - self.t) / DAY, (cut - self.t) / DAY)
        for ix, ts, cs in self.groups:
            o = ix[~closed[ix] & (self.t[ix] < cut)]
            if len(o):
                fund[o] = cs[np.searchsorted(ts, cut, "right")] - cs[self.k0[o]]
        return fund - self.fee, days, np.isfinite(fund) & (self.t <= cut - MIN_AGE)


def y_rate(net, days):
    return np.clip(net / np.maximum(days, 1 / 3) * 36500, -200, 400)


# ── Datos ───────────────────────────────────────────────────────────────
def attach_signals(df):
    """Señales con la misma función de producción, símbolo a símbolo (la tabla completa no cabe como dicts)."""
    out = np.full((len(df), len(SIGNAL_FEATURES)), np.nan)
    sig = pd.read_csv(SIG_CSV)
    pos = df.groupby("symbol").indices
    for sym, g in sig.groupby("symbol"):
        if sym not in pos:
            continue
        rs = g.sort_values("ts_hour").to_dict("records")
        keys = np.array([r["ts_hour"] for r in rs])
        ix = pos[sym]
        t = df.funding_ts.to_numpy(np.int64)[ix] // 1000
        lo, hi = np.searchsorted(keys, t - 80 * 3600), np.searchsorted(keys, t, "right")
        for j, a, b, s in zip(ix, lo, hi, t):
            if b > a:
                f = signal_features(rs[a:b], int(s))
                out[j] = [np.nan if f[c] is None else f[c] for c in SIGNAL_FEATURES]
    return pd.concat([df.reset_index(drop=True), pd.DataFrame(out, columns=SIGNAL_FEATURES)], axis=1)


def load_rows():
    old = pd.read_pickle(ml_v2.ROWS_CACHE)
    new = pd.read_pickle(ml_v2.CAND_CACHE)
    keep = ["symbol", "t", "funding_ts", "alpha", "daily_rate", *FEATURE_NAMES]
    cut = pd.Timestamp(ml_v2.CAND_FROM, tz="UTC")
    df = pd.concat([old.loc[old.t < cut, keep], new.loc[new.t >= cut, keep]], ignore_index=True)
    return df.sort_values("funding_ts").reset_index(drop=True)


def folds(now):
    m = [int(x.value // 10**6) for x in pd.date_range("2025-10-01", "2026-10-01", freq="MS")]
    w = list(range(M0_END, now, ST.WEEK))
    return [("C", a, b) for a, b in zip(m, m[1:])] + [("Q", a, min(a + ST.WEEK, now + 1)) for a in w]


def make_preds():
    import joblib
    t0 = time.time()
    df = load_rows()
    fr = pd.read_csv(mb.DATA, usecols=["symbol", "rate", "funding_ts"]).sort_values(["symbol", "funding_ts"])
    now = int(fr.funding_ts.max())
    df = attach_signals(df)
    print(f"filas {len(df):,}, señales {df[SIGNAL_FEATURES[0]].notna().mean() * 100:.0f} % ({time.time() - t0:.0f}s)",
          flush=True)
    lab = {(k, d): Labels(df, fr, k, d) for k, d, *_ in SPECS.values()}
    t = df.funding_ts.to_numpy(np.int64)
    df["p_M0"] = joblib.load(ROOT / "models" / "scoring_model.joblib")["model"].predict(df[FEATURE_NAMES].to_numpy())
    for name, (k, md, win, hl, cols) in SPECS.items():
        p = np.full(len(df), np.nan)
        for part, a, b in folds(now):
            if (name == "M0r" and part == "Q") or (name == "M4" and a < SIG0):
                continue
            net, days, ok = lab[(k, md)].at(a)
            tr = ok & ((t >= a - win * DAY) if win else True)
            w = 0.5 ** ((a - t[tr]) / DAY / hl) if hl else None
            m = ml_v2.fit("E", df.loc[tr, cols].to_numpy(), y_rate(net[tr], days[tr]), w)
            te = (t >= a) & (t < b)
            if te.any():
                p[te] = m.predict(df.loc[te, cols].to_numpy())
        df[f"p_{name}"] = p
        print(f"{name} listo ({time.time() - t0:.0f}s)", flush=True)
    net, days, ok = lab[(3, 30)].at(now)
    df["net"], df["days"], df["ok"] = net * 100, days, ok
    df["y"] = y_rate(net, days)
    df = df[t >= C0].rename(columns={"symbol": "sym", "funding_ts": "t_ms"})
    df["out_ms"] = df.t_ms + (df.days * DAY).astype("int64")
    df.to_pickle(PREDS)


# ── Gate ────────────────────────────────────────────────────────────────
def evaluate(d, col, base):
    """Cartera (score > 0) e IC diario sobre las filas en que ambos predicen."""
    x = d[d.ok & d[col].notna() & d[base].notna()]
    r = ST.simulate(x[x[col] > 0], col)
    r["ic"] = mb.daily_ic(x, col, "y")[0]
    return r


def score_calibration(df, now):
    """M1: % de filas con score ≥ 70 en la mitad final de Q, con percentiles vigentes y con los de 90 d previos."""
    import joblib
    old = np.array(joblib.load(ROOT / "models" / "scoring_model.joblib")["calibration_pcts"])
    half = (ST.Q0 + now) // 2
    q = df[df.t_ms >= half]
    a = (np.searchsorted(old, q.p_M0, "right") >= 70).mean() * 100
    hit = n = 0
    for w, g in q.groupby((q.t_ms - half) // ST.WEEK):
        c = half + w * ST.WEEK
        past = df.p_M0[(df.t_ms >= c - 90 * DAY) & (df.t_ms < c)]
        hit += (np.searchsorted(np.percentile(past, np.arange(101)), g.p_M0, "right") >= 70).sum()
        n += len(g)
    return a, hit / n * 100


def engine_same_entries(df, col):
    """Neto del motor v2 (D 0,3) en Alpha, Q: misma lista de entradas, ordenada por cada modelo. %/mes a 5 y 10 k."""
    e = pd.read_pickle(ENGINE)
    e = e[(e.vi == 1) & (e.frac > 0) & (e.t_ms >= M0_END)]
    x = df.loc[df.alpha == 1, ["sym", "t_ms", "p_M0", col]].dropna().sort_values("t_ms")
    e = pd.merge_asof(e.drop(columns=[c for c in ("p_M0", col) if c in e]).sort_values("t_ms"), x, on="t_ms", by="sym",
                      tolerance=8 * 3_600_000).dropna(subset=[col])
    out = []
    for cap, g in e.groupby("usd"):
        r = {c: ST.simulate(g[g[c] > 0], c) for c in ("p_M0", col)}
        out.append((cap, r["p_M0"]["month"], r[col]["month"]))
    return out


def report():
    df = pd.read_pickle(PREDS)
    now = int(df.t_ms.max())
    L = [f"# Recalibración del modelo — {datetime.now(timezone.utc):%Y-%m-%d}", "",
         "Pre-registro: `reports/prereg_estrategias_20261228.md` §1A. Cartera de 5 cupos a 1x, promedio de 28 arranques, "
         "solo funding y comisiones (sin precio). Lo abierto se valora a hoy; se exigen ≥ 7 d de vida.", ""]
    rows, passed = [], {}
    parts = {"C": (df[df.t_ms < ST.Q0], "p_M0r"), "Q": (df[df.t_ms >= M0_END], "p_M0")}
    for name in ("M2", "M3", "M4"):
        ok, marks = True, []
        for part, (d, base) in parts.items():
            if name == "M4" and part == "C":
                d = d[d.t_ms >= SIG0]
            a, b = evaluate(d, f"p_{name}", base), evaluate(d, base, f"p_{name}")
            dif = ST.diff_ci(a["weekly"], b["weekly"])
            rows.append([name, part, f"{b['month']:+.2f}", f"{a['month']:+.2f}", f"{dif[0]:+.2f} [{dif[1]:+.2f}; {dif[2]:+.2f}]",
                         f"{b['ic']:.3f}", f"{a['ic']:.3f}", f"{b['es1']:.2f}", f"{a['es1']:.2f}", f"{a['ops']:.0f}"])
            c = [a["month"] > b["month"], a["ic"] >= b["ic"] - 0.005, a["es1"] >= b["es1"] - 1e-9]
            if part == "Q":
                c.append(dif[1] > 0)
            marks.append((part, c))
            ok &= all(c)
        eng = engine_same_entries(df, f"p_{name}")
        ok &= bool(eng) and all(x[2] >= x[1] for x in eng)
        passed[name] = (ok, marks, eng)
    L += ["## Comparación con el rival (C: receta vigente reentrenada; Q: modelo vigente)", "",
          ST.md(pd.DataFrame(rows, columns=["modelo", "tramo", "%/mes rival", "%/mes", "diferencia [IC 95 %]", "IC rival", "IC", "peor 1 % rival",
                 "peor 1 %", "ops"])), "",
          "## Mismas entradas Alpha en el motor v2 (D 0,3), Q", "",
          ST.md(pd.DataFrame([[n, f"{c:,.0f}", f"{b:+.2f}", f"{a:+.2f}"] for n, v in passed.items() for c, b, a in v[2]],
                             columns=["modelo", "nocional USD", "%/mes vigente", "%/mes"])), "",
          "## Gate", ""]
    for n, (ok, marks, _) in passed.items():
        det = "; ".join(f"{p}: " + ", ".join(f"{k} {'sí' if v else 'no'}" for k, v in
                                            zip(["%/mes", "IC", "peor 1 %", "IC95 > 0"], c)) for p, c in marks)
        L.append(f"- **{n}**: {'PASA' if ok else 'no pasa'} ({det}).")
    a, b = score_calibration(df, now)
    m1 = abs(b - 30) <= abs(a - 30) / 2
    L.append(f"- **M1**: {'PASA' if m1 else 'no pasa'}. Filas con score ≥ 70 en la mitad final de Q: {a:.1f} % hoy, "
             f"{b:.1f} % recalibrado (esperado 30 %).")
    path = ROOT / "reports" / f"ml_recalib_study_{datetime.now(timezone.utc):%Y%m%d}.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--preds", action="store_true")
    make_preds() if ap.parse_args().preds else report()
