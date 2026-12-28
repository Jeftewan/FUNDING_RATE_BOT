#!/usr/bin/env python3
"""Motor v2: universo sin supervivencia + ADL — LOCAL, read-only. Plan rentabilidad v2, Fase A.

    python -u scripts/engine_v2.py --fetch        # velas 1m (perp, MARK, on-chain) de los candidatos Alpha BSC
    python -u scripts/engine_v2.py --run          # simulación con la política de prod → cache/engine_v2.pkl

Universo: símbolos Alpha BSC (incluye `offline`/`fullyDelisted` de `alpha_tokens.json`) con candidatos del modelo
(`cand_rows`, p_prod > 0) desde 2025-10; meses con candidatos + el siguiente (hold ≤ 30 d), hasta hoy.
"""
import argparse
import io
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _exec_engine as E  # noqa: E402

FIRST = "2025-10"
LAST = pd.Timestamp.now("UTC").strftime("%Y-%m")
CAND = ROOT / "cache" / "binance" / "cand_rows.pkl"


def universe() -> dict:
    """símbolo → meses a bajar. Candidatos con o sin label: las entradas recientes también cuentan."""
    import joblib
    from analysis.ml_features import FEATURE_NAMES
    ids = E.alpha_tokens()
    df = pd.read_pickle(CAND)
    df = df[(df.alpha == 1) & df.symbol.isin(ids.keys())].copy()
    df["p"] = joblib.load(ROOT / "models" / "scoring_model.joblib")["model"].predict(df[FEATURE_NAMES].to_numpy())
    df = df[df.p > 0]
    df["m"] = pd.to_datetime(df.funding_ts, unit="ms").dt.to_period("M")
    out = {}
    for s, g in df.groupby("symbol"):
        ms = set()
        for m in g.m.unique():
            ms |= {m, m + 1}
        ms = sorted(str(m) for m in ms if FIRST <= str(m) <= LAST)
        if ms:
            out[s] = ms
    return out, ids


def fetch(workers=6):
    """Velas 1m que faltan: meses cerrados por archivo mensual, mes en curso por archivos diarios."""
    uni, ids = universe()
    jobs = [(s, k, m) for s, ms in uni.items() for m in ms for k in ("alpha", "perp", "mark")]
    todo = []
    for s, k, m in jobs:
        f = E.KL_DIR / k / f"{s}-{m}.npz"
        old_h = (time.time() - f.stat().st_mtime) / 3600 if f.exists() else 1e9
        if (m == LAST and old_h > 12) or (m != LAST and (not f.exists() or E._stale(f, m))):
            todo.append((s, k, m))
    print(f"{len(uni)} símbolos, {sum(map(len, uni.values()))} símbolo-meses, {len(todo)} archivos por bajar", flush=True)
    done = 0

    def one(j):
        nonlocal done
        try:
            if j[2] == LAST:
                current_month(*j, ids=ids)
            else:
                E.month_bars(*j, ids=ids)
        except Exception as e:  # noqa: BLE001 — un archivo roto no frena la descarga
            print("error", j, e, flush=True)
        done += 1
        if done % 50 == 0:
            print(f"  {done}/{len(todo)}", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    print("listo:", len(E.cached_symbols()), "símbolos con alpha+perp", flush=True)


def current_month(sym, kind, month=LAST, ids=None):
    """Velas 1m del mes en curso: perp/mark desde los zips diarios de vision; on-chain desde la API Alpha."""
    if kind == "alpha":
        a = E._alpha_month(ids[sym]["alphaId"], month) if sym in ids else np.empty((0, 5))
    else:
        path = {"perp": "klines", "mark": "markPriceKlines"}[kind]
        p, pair, rows = pd.Period(month, "M"), f"{sym}USDT", []
        for d in pd.date_range(p.start_time, min(p.end_time, pd.Timestamp.now("UTC").tz_localize(None)), freq="D"):
            r = E._get(f"{E.VISION}/data/futures/um/daily/{path}/{pair}/1m/{pair}-1m-{d:%Y-%m-%d}.zip", timeout=120)
            if r is None:
                continue
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                raw = zf.read(zf.namelist()[0]).decode()
            rows += [ln.split(",")[:5] for ln in raw.splitlines() if ln and ln[0].isdigit()]
        a = np.array(rows, dtype=float) if rows else np.empty((0, 5))
    out = E.KL_DIR / kind / f"{sym}-{month}.npz"
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, a=a)


# ── Política de prod y variantes de ADL ────────────────────────────────
D_SET = (None, 0.30, 0.40, 0.50)
SIZES = (500.0, 1000.0)
OUT = ROOT / "cache" / "engine_v2.pkl"
DB = ROOT / "cache" / "ops_review" / "db.pkl"


def prod_var(d=None, lev=1.0, rebal=None, wait=True):
    import profit_study as PS
    from dataclasses import replace
    pol = replace(PS.BASE_POL, th_x=0.0, win_x=2880, adl_drop=d, wait=wait)
    return PS.Var(f"prod D={d}", pol, lev=lev, k_neg=3, rebal=rebal, mtm=True)


def run(workers):
    import profit_study as PS
    PS.MONTHS = [str(m) for m in pd.period_range(FIRST, LAST, freq="M")]
    vs = [prod_var(d) for d in D_SET]
    df = PS.run(vs, SIZES, workers)
    df.to_pickle(OUT)
    print(f"→ {OUT}: {len(df)} filas, {df.sym.nunique()} símbolos", flush=True)


def calibrate():
    """Replay de los trades auto reales (entrada y salida reales, sin espera) con cada D."""
    import pickle
    import profit_study as PS
    db = pickle.load(open(DB, "rb"))
    h = db["history"].copy()
    h["closed_at"] = pd.to_datetime(h.closed_at)
    h = h[(h.closed_at >= "2026-10-20") & (h.capital_used > 200) & h.position_id.notna()]
    pos = db["positions"].set_index("id")
    cost = E.cost_table()
    fund = E.funding_table(set(h.symbol))
    rows = []
    for r in h.itertuples():
        if r.position_id not in pos.index or r.symbol not in fund:
            continue
        t0 = int(pos.at[r.position_id, "entry_time"])
        t0 = t0 if t0 > 1e11 else t0 * 1000
        t1 = int(r.closed_at.tz_localize("UTC").value // 1_000_000) if r.closed_at.tzinfo is None else int(r.closed_at.value // 1_000_000)
        months = [str(m) for m in pd.period_range(pd.to_datetime(t0, unit="ms"), pd.to_datetime(t1, unit="ms"), freq="M")]
        d = E.load(r.symbol, months)
        if d is None:
            rows.append({"hist": r.id, "sym": r.symbol, "falta": "velas"})
            continue
        S = E.Sym(r.symbol, d, fund[r.symbol], cost(r.symbol))
        t = int(np.searchsorted(S.ts, t0))
        hold = int((t1 - t0) // 60_000)
        usd = float(r.exposure or r.capital_used / 2)
        lev = float(r.leverage or 1)
        real = float(r.net_earned) / usd * 100          # net_earned ya incluye el PnL de precio
        row = {"hist": r.id, "sym": r.symbol, "lev": lev, "días": round(hold / 1440, 1), "real_%": round(real, 2)}
        for dd in D_SET:
            for reb in (None, 0.6):
                res = PS.lifecycle(S, t, usd, prod_var(dd, lev, reb, wait=False), hold)
                key = f"D{dd}{'_R' if reb else ''}"
                row[key] = None if res is None else round(res["net"], 2)
                row[key + "_c"] = None if res is None else res["case"]
        rows.append(row)
    return pd.DataFrame(rows)


def report():
    from datetime import datetime, timezone
    import profit_study as PS
    from extremes_study import md
    from tail_filter_study import traj
    e = pd.read_pickle(OUT)
    old = pd.read_pickle(ROOT / "cache" / "profit_study_signals.pkl")
    old = old[(old.vi == 0) & (old.usd == 1000) & (old.frac > 0)]
    v1 = e[(e.vi == 0) & (e.usd == 1000) & (e.frac > 0) & e.sym.isin(old.sym.unique())]
    v1 = v1[v1.t_ms <= old.t_ms.max()]
    chk = pd.DataFrame([{"motor": "v1 (profit_study_signals)", "n": len(old), "media %": old.net.mean()},
                        {"motor": "v2 D=None, mismos tokens y fechas", "n": len(v1), "media %": v1.net.mean()}])
    rows = []
    fr = pd.read_csv(E.OUT_CSV, usecols=["rate", "interval_hours", "funding_ts"])
    fr["m"] = pd.to_datetime(fr.funding_ts, unit="ms").dt.to_period("M").astype(str)
    med = fr.assign(d=fr.rate * 24 / fr.interval_hours * 100).groupby("m").d.mean()   # la mediana empata en 0.03
    reg = []
    for vi, d in enumerate(D_SET):
        for cap, usd in ((5_000, 500.0), (10_000, 1000.0)):
            g = e[(e.vi == vi) & (e.usd == usd)]
            f = g[g.frac > 0]
            r = traj(g, cap, PS.SLOTS)
            rows.append({"D": "—" if d is None else d, "capital": cap, "ops": len(f), "tokens": f.sym.nunique(),
                         "media op %": f.net.mean(), "p5 %": np.percentile(f.net, 5), "p1 %": np.percentile(f.net, 1),
                         "cola ≤ −4 % (%)": (f.net <= -4).mean() * 100, "ADL %": (f.case == 5).mean() * 100,
                         "%/mes": r["mean"], "p10 mes": r["p10"], "DD %": r["dd"], "util %": r["util"]})
            if cap == 10_000:
                p = PS.portfolio(g, cap, PS.SLOTS, 1.0)
                q = pd.qcut(med.reindex(p["monthly"].index), 3, labels=False, duplicates="drop")
                for k, grp in p["monthly"].groupby(q):
                    reg.append({"D": "—" if d is None else d, "tercil funding mercado": int(k) + 1,
                                "meses": len(grp), "%/mes": grp.mean()})
    base = pd.DataFrame(rows)
    regt = pd.DataFrame(reg)
    cal = pd.read_pickle(ROOT / "cache" / "engine_v2_calib.pkl") if (ROOT / "cache" / "engine_v2_calib.pkl").exists() else None
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    out = ROOT / "reports" / f"engine_v2_{today}.md"
    L = [f"# Motor v2: universo sin supervivencia + ADL — {today}", "",
         "Pre-registro: `reports/prereg_profit_v2_20261213.md` §A. Política de prod; 2025-10 → 2026-11.", "",
         "## 1. Chequeo: D = None reproduce el motor v1 (24 tokens, mismas fechas, 1,000 USD)", md(chk.round(3)), "",
         "## 2. Calibración contra trades reales (neto % del nocional; `_R` = rebalanceo 60 %; caso 5 = ADL)",
         md(cal.round(2)) if cal is not None else "(sin correr)", "",
         "## 3. Base por D", md(base.round(2)), "",
         "## 4. D1 · %/mes (10k) por tercil de la media mensual del funding del mercado", md(regt.round(2))]
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {out}")
    print(chk.round(3).to_string(index=False))
    print(base.round(2).to_string(index=False))
    print(regt.round(2).to_string(index=False))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    if a.fetch:
        fetch(a.workers)
    if a.calibrate:
        c = calibrate()
        c.to_pickle(ROOT / "cache" / "engine_v2_calib.pkl")
        print(c.to_string(index=False))
    if a.run:
        run(a.workers)
    if a.report:
        report()


if __name__ == "__main__":
    main()
