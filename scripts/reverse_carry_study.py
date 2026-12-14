#!/usr/bin/env python3
"""Carry inverso (funding negativo): long perp + short spot con préstamo de margin — LOCAL, read-only.

Pre-registro: reports/prereg_extremes_20261213.md (sección D3, commit previo).

    python -u scripts/reverse_carry_study.py --fetch   # tasas de margin (pública) + velas 1h spot/perp
    python -u scripts/reverse_carry_study.py           # → reports/reverse_carry_study_YYYYMMDD.md
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from binance_dataset import OUT_CSV  # noqa: E402
from extremes_study import block_ci, klines, md  # noqa: E402

RATES = ROOT / "cache" / "extremes" / "margin_rates.json"
MARGIN_URL = "https://www.binance.com/bapi/margin/v1/public/margin/vip/spec/list-all"
NEG = -0.0001             # ≤ −0.01 % por período
FEES = 0.30               # % ida y vuelta
CAP_DAYS = 30
SLOTS = 5
LAST_MONTH = "2026-11"


def margin_rates(fetch=False) -> dict:
    if fetch or not RATES.exists():
        data = requests.get(MARGIN_URL, timeout=30).json()["data"]
        out = {d["assetName"]: float(next(s["dailyInterestRate"] for s in d["specs"] if s["vipLevel"] == "0")) * 100
               for d in data if d.get("specs")}
        RATES.parent.mkdir(parents=True, exist_ok=True)
        RATES.write_text(json.dumps(out), encoding="utf-8")
    return json.loads(RATES.read_text(encoding="utf-8"))


def trades(fr: pd.DataFrame, borrow: dict) -> pd.DataFrame:
    rows = []
    for sym, g in fr.groupby("symbol"):
        if sym not in borrow:
            continue
        g = g.sort_values("funding_ts")
        ts, rate = g.funding_ts.to_numpy(np.int64), g.rate.to_numpy(float)
        i = 3
        while i < len(ts):
            if (rate[i - 3:i] <= NEG).all():
                t0 = ts[i - 1]
                cap = t0 + CAP_DAYS * 86_400_000
                run, j = 0, i
                while j < len(ts) and ts[j] < cap:
                    run = run + 1 if rate[j] >= 0 else 0
                    if run >= 3:
                        break
                    j += 1
                j = min(j, len(ts) - 1)
                t1 = min(int(ts[j]), cap)
                received = -float(rate[i:j + 1].sum()) * 100
                rows.append({"symbol": sym, "entry_ms": int(t0), "exit_ms": int(t1), "received": received,
                             "days": (t1 - t0) / 86_400_000, "borrow_daily": borrow[sym]})
                i = j + 1
            else:
                i += 1
    return pd.DataFrame(rows)


def months(t: pd.DataFrame) -> set:
    out = set()
    for r in t.itertuples():
        for m in pd.period_range(pd.to_datetime(r.entry_ms, unit="ms"), pd.to_datetime(r.exit_ms, unit="ms"), freq="M"):
            if str(m) <= LAST_MONTH:
                out.add((r.symbol, str(m)))
    return out


def _close(sym, market, ms):
    a = klines(f"{sym}USDT", str(pd.Period(pd.to_datetime(ms, unit="ms"), "M")), market)
    if a is None:
        return np.nan
    i = int(np.searchsorted(a[:, 0], ms, "right")) - 1
    return float(a[i, 4]) if 0 <= i < len(a) and ms - a[i, 0] <= 3 * 3_600_000 else np.nan


def add_basis(t: pd.DataFrame) -> pd.DataFrame:
    t = t.copy()
    for side, col in (("futures/um", "perp"), ("spot", "spot")):
        t[f"{col}0"] = [_close(s, side, m) for s, m in zip(t.symbol, t.entry_ms)]
        t[f"{col}1"] = [_close(s, side, m) for s, m in zip(t.symbol, t.exit_ms)]
    # long perp + short spot
    t["basis"] = ((t.perp1 / t.perp0 - 1) - (t.spot1 / t.spot0 - 1)) * 100
    t["interest"] = t.borrow_daily * t.days
    t["net"] = t.received - t.interest - FEES + t.basis
    return t.dropna(subset=["net"])


def portfolio(t: pd.DataFrame, capital=10_000.0):
    notional = capital / SLOTS / 2
    busy, pnl = [], []
    for r in t.sort_values("entry_ms").itertuples():
        busy = [b for b in busy if b[0] > r.entry_ms]
        if len(busy) >= SLOTS or any(b[1] == r.symbol for b in busy):
            continue
        busy.append((r.exit_ms, r.symbol))
        pnl.append((r.exit_ms, r.net / 100 * notional))
    p = pd.DataFrame(pnl, columns=["ms", "usd"])
    p["m"] = pd.to_datetime(p.ms, unit="ms").dt.to_period("M")
    rng = pd.period_range(pd.to_datetime(t.entry_ms.min(), unit="ms"), pd.to_datetime(t.exit_ms.max(), unit="ms"), freq="M")
    mon = p.groupby("m").usd.sum().reindex(rng, fill_value=0) / capital * 100
    return mon, len(p)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    a = ap.parse_args()
    borrow = margin_rates(a.fetch)
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "funding_ts", "has_spot"])
    fr = fr[(fr.has_spot == 1) & (fr.funding_ts >= pd.Timestamp("2024-01-01").value // 1_000_000)]
    fr["symbol"] = fr.symbol.str.replace("USDT$", "", regex=True)
    t = trades(fr, borrow)
    if a.fetch:
        todo = sorted(months(t))
        print(f"{len(t)} operaciones, {t.symbol.nunique()} símbolos, {len(todo)} símbolo-meses × 2 mercados", flush=True)
        jobs = [(s, m, k) for s, m in todo for k in ("futures/um", "spot")]
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda j: klines(f"{j[0]}USDT", j[1], j[2], fetch=True), jobs))
        print("velas listas", flush=True)
        return
    t = add_basis(t)
    t["q"] = pd.to_datetime(t.entry_ms, unit="ms").dt.to_period("Q").astype(str)
    lo, hi = block_ci(t, "net")
    comp = t[["received", "interest", "basis", "net", "days"]].mean().to_frame("media").T
    comp.insert(0, "n", len(t))
    qs = t.groupby("q").net.agg(["mean", "size"]).reset_index()
    full_q = qs[qs["size"] >= 30]
    res = []
    for cap in (5_000, 10_000):
        mon, n = portfolio(t, cap)
        res.append({"capital": cap, "ops": n, "%/mes": mon.mean(), "p10 mes": mon.quantile(0.1),
                    "meses +": f"{int((mon > 0).sum())}/{len(mon)}"})
    # meses de funding bajo (quintil inferior de la mediana del mercado)
    allfr = pd.read_csv(OUT_CSV, usecols=["rate", "funding_ts"])
    allfr["m"] = pd.to_datetime(allfr.funding_ts, unit="ms").dt.to_period("M")
    mon10, _ = portfolio(t, 10_000)
    med = allfr.groupby("m").rate.mean().reindex(mon10.index)   # la mediana empata en 0.01 %
    low = set(med[med <= med.quantile(0.2)].index)
    sens = []
    for k in (1, 2, 3):                     # tasa de préstamo actual × k (la histórica no está disponible)
        tk = t.assign(net=t.net - (k - 1) * t.interest)
        mk, _ = portfolio(tk, 10_000)
        sens.append({"interés ×": k, "neto op %": tk.net.mean(), "%/mes": mk.mean(), "p10 mes": mk.quantile(0.1),
                     "meses +": f"{int((mk > 0).sum())}/{len(mk)}"})
    bear = float(mon10[[m in low for m in mon10.index]].mean()) if low else np.nan
    ok = bool(lo > 0 and (full_q["mean"] > 0).sum() >= 3 and res[1]["%/mes"] > 0)
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    out = ROOT / "reports" / f"reverse_carry_study_{today}.md"
    L = [f"# Carry inverso (funding negativo) — {today}", "",
         "Pre-registro: `reports/prereg_extremes_20261213.md` §D3. Long perp + short spot con préstamo de margin; "
         f"entrada tras 3 pagos ≤ {NEG * 100:.2f} %, salida al 3.er pago ≥ 0 o {CAP_DAYS} d; préstamo a la tasa "
         "pública VIP 0 **actual** (no hay histórica: limitación).", "",
         "## Componentes por operación (% del nocional)", md(comp.round(3)), "",
         f"IC 95 % (bloques símbolo×semana) de la media neta: [{lo:.3f}, {hi:.3f}]", "",
         "## Por trimestre", md(qs.round(3)), "",
         "## Cartera (5 cupos)", md(pd.DataFrame(res).round(3)), "",
         f"Meses de funding bajo (quintil inferior de los meses de la cartera, {len(low)} meses): {bear:.3f} %/mes a 10k.", "",
         "## Sensibilidad al costo del préstamo (no es gate; la tasa usada es la vigente)", md(pd.DataFrame(sens).round(3)), "",
         "Limitaciones: disponibilidad de préstamo no verificada (en funding negativo muchos quieren el short spot); "
         "sin slippage adicional sobre las fees; basis con cierres 1h.", "",
         f"**Veredicto: {'pasa' if ok else 'no pasa'}.**"]
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {out}")
    print("\n".join(L[3:]))


if __name__ == "__main__":
    main()
