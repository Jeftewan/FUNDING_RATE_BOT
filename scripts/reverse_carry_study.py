#!/usr/bin/env python3
"""Carry inverso (funding negativo): long perp + short spot con préstamo de margin — LOCAL, read-only.

Pre-registro: reports/prereg_extremes_20261213.md (sección D3, commit previo).

    python -u scripts/reverse_carry_study.py --fetch   # tasas de margin (pública) + velas 1h spot/perp
    python -u scripts/reverse_carry_study.py           # → reports/reverse_carry_study_YYYYMMDD.md
    python -u scripts/reverse_carry_study.py --hist-fetch | --hist     # con la tasa histórica (prereg 2026-12-28 §4)
    python -u scripts/reverse_carry_study.py --inventory               # foto del préstamo disponible en las señales de hoy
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


# ── Tasa histórica (2026-12-28) ─────────────────────────────────────────
HIST_URL = "https://www.binance.com/bapi/margin/v1/public/margin/vip/spec/history-interest-rate"
INV_URL = "https://www.binance.com/bapi/margin/v1/public/margin/marketStats/available-inventory"
HIST = ROOT / "cache" / "extremes" / "margin_hist.pkl"          # {(activo, ventana de 30 d): [(ts, %/día)]}
INV_CSV = ROOT / "cache" / "extremes" / "margin_inventory.csv"
WIN = 30 * 86_400_000


def hist_trades():
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "funding_ts", "has_spot"])
    fr = fr[fr.funding_ts >= pd.Timestamp("2024-01-01").value // 1_000_000]
    fr = fr[fr.symbol.isin(fr.symbol[fr.has_spot == 1].unique())]
    return trades(fr, dict.fromkeys(fr.symbol.unique(), 0.0)), int(fr.funding_ts.max())


def hist_fetch():
    import pickle
    import time
    import _bars as B
    t, now = hist_trades()
    have = pickle.loads(HIST.read_bytes()) if HIST.exists() else {}
    need = sorted({(r.symbol, w) for r in t.itertuples() for w in range(r.entry_ms // WIN, r.exit_ms // WIN + 1)})
    todo = [k for k in need if k not in have or (k[1] + 1) * WIN > now]
    print(f"{len(t)} operaciones, {t.symbol.nunique()} activos, {len(todo)} ventanas de tasa por bajar", flush=True)
    ses = requests.Session()
    ses.headers["User-Agent"] = "Mozilla/5.0"

    def one(k):
        for i in range(4):
            try:
                r = ses.get(HIST_URL, timeout=30, params={"asset": k[0], "vipLevel": 0, "size": 1000, "startTime": k[1] * WIN,
                                                          "endTime": min((k[1] + 1) * WIN - 1, now)})
                if r.status_code == 200 and r.json().get("code") == "000000":
                    return k, sorted((int(x["timestamp"]), float(x["dailyInterestRate"]) * 100) for x in r.json()["data"] or [])
            except (requests.RequestException, ValueError):
                pass
            time.sleep(3 * (i + 1))
        return k, None
    with ThreadPoolExecutor(6) as ex:
        for n, (k, v) in enumerate(ex.map(one, todo), 1):
            if v is not None:
                have[k] = v
            if n % 500 == 0:
                print(f"  tasas {n}/{len(todo)}", flush=True)
                HIST.write_bytes(pickle.dumps(have))
    HIST.write_bytes(pickle.dumps(have))
    print(f"tasas: {len(have)} ventanas, {sum(k not in have for k in need)} sin respuesta", flush=True)
    B.fetch_all([f"{s}USDT" for s in sorted(t.symbol.unique())], "spot", "2024-01", set(f"{s}USDT" for s in t.symbol.unique()), 8)


def interest(series, t0, t1):
    """% pagado entre t0 y t1 con la tasa vigente en cada momento; NaN si no había tasa publicada al entrar."""
    if not series:
        return np.nan
    ts, r = np.array([x[0] for x in series], float), np.array([x[1] for x in series])
    k = np.searchsorted(ts, t0, "right") - 1
    if k < 0:
        if ts[0] - t0 > 86_400_000:
            return np.nan
        k = 0
    edges = np.r_[t0, ts[k + 1:][ts[k + 1:] < t1], t1]
    return float((np.diff(edges) * r[k:k + len(edges) - 1]).sum() / 86_400_000)


def hist_study():
    import pickle
    import _bars as B
    import _study as ST
    t, now = hist_trades()
    have = pickle.loads(HIST.read_bytes())
    total = len(t)
    t["interest"] = [interest(sum((have.get((r.symbol, w)) or [] for w in range(r.entry_ms // WIN - 1, r.exit_ms // WIN + 1)), []),
                              r.entry_ms, r.exit_ms) for r in t.itertuples()]
    t = t.dropna(subset=["interest"])
    with_rate = len(t)
    parts = []
    for s, g in t.groupby("symbol"):
        P, S = B.load(f"{s}USDT", "perp"), B.load(f"{s}USDT", "spot")
        if P is None or S is None:
            continue
        px = {}
        for n, a in (("p", P), ("s", S)):
            for e in ("entry_ms", "exit_ms"):
                i = np.searchsorted(a[:, 0], g[e].to_numpy(), "right") - 1        # precio de apertura de la hora de la decisión
                ok = (i >= 0) & (g[e].to_numpy() - a[np.maximum(i, 0), 0] <= 3 * B.H)
                px[n + e] = np.where(ok, a[np.maximum(i, 0), 1], np.nan)
        parts.append(g.assign(basis=((px["pexit_ms"] / px["pentry_ms"]) - (px["sexit_ms"] / px["sentry_ms"])) * 100))
    t = pd.concat(parts).dropna(subset=["basis"])
    t["net"] = t.received - t.interest - FEES + t.basis
    t["q"] = pd.to_datetime(t.entry_ms, unit="ms").dt.to_period("Q").astype(str)
    d = t.rename(columns={"symbol": "sym", "entry_ms": "t_ms", "exit_ms": "out_ms"}).assign(prio=0.0)
    r = ST.simulate(d, "prio")
    ci = ST.boot_ci(r["weekly"])
    qs = ST.quarters(r["daily"])
    Q = r["daily"][r["daily"].index >= ST.Q0 // ST.DAY]
    qm = float(Q.sum() / max(1, len(Q)) * 30)
    lo, hi = block_ci(t, "net")
    ok = r["month"] > 0 and ci[0] > 0 and (qs > 0).mean() >= 0.75 and qm > 0
    comp = t[["received", "interest", "basis", "net", "days"]].describe().loc[["mean", "50%", "min"]].reset_index(names="")
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    L = [f"# Carry inverso con tasas históricas — {today}", "", "Pre-registro: `reports/prereg_estrategias_20261228.md` §4. "
         f"Señales: {total}; con tasa publicada al entrar: {with_rate}; con precio de ambas piernas: {len(t)}.", "",
         "## Componentes por operación (% del nocional)", ST.md(comp, 3), "",
         f"Media neta por operación, IC 95 % por bloques: [{lo:.3f}; {hi:.3f}] %.", "",
         "## Cartera (5 cupos, 1x, 28 arranques)", "",
         f"%/mes {r['month']:+.2f}, IC 95 % [{ci[0]:+.2f}; {ci[1]:+.2f}]; caída {r['dd']:.1f} %; peor 1 % {r['es1']:.1f} %; "
         f"desde 2026-10-01: {qm:+.2f} %/mes.", "",
         ST.md(pd.DataFrame({"trimestre": qs.index.astype(str), "%/mes": qs.to_numpy()})), ""]
    if INV_CSV.exists():
        i = pd.read_csv(INV_CSV).groupby("ts").agg(señales=("usd", "size"), con_prestamo=("usd", lambda x: int((x >= 1000).sum())))
        L += ["## Préstamo disponible en las señales (≥ 1.000 USD, foto en vivo)", ST.md(i.reset_index()), ""]
    L += [f"**Veredicto: {'pasa' if ok else 'no pasa'}** la parte histórica del gate.", ""]
    (ROOT / "reports" / f"reverse_carry_hist_{today}.md").write_text("\n".join(L), encoding="utf-8")
    pd.to_pickle(r["daily"] / 100, ROOT / "cache" / "reverse_daily.pkl")
    print("\n".join(L))


def inventory():
    """Señales vigentes (3 últimos pagos ≤ −0,01 %) y USD que se podrían pedir prestados ahora mismo."""
    d = requests.get(INV_URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"}).json()["data"]
    mark = {x["symbol"]: float(x["markPrice"]) for x in
            requests.get("https://fapi.binance.com/fapi/v1/premiumIndex", timeout=30).json()}
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "funding_ts", "has_spot"])
    fr = fr[(fr.funding_ts >= fr.funding_ts.max() - 2 * 86_400_000)].sort_values("funding_ts")
    rows = []
    for s, g in fr.groupby("symbol"):
        if g.has_spot.iloc[-1] == 1 and len(g) >= 3 and (g.rate.iloc[-3:] <= NEG).all():
            q = d["assets"].get(s)
            rows.append({"ts": int(d["updateTime"]), "symbol": s, "marginable": q is not None,
                         "usd": (q or 0.0) * mark.get(f"{s}USDT", 0.0), "rate": g.rate.iloc[-1]})
    x = pd.DataFrame(rows)
    x.to_csv(INV_CSV, mode="a", header=not INV_CSV.exists(), index=False)
    print(f"señales {len(x)}, con margin {x.marginable.sum()}, con ≥ 1.000 USD {(x.usd >= 1000).sum()}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    for k in ("--hist-fetch", "--hist", "--inventory"):
        ap.add_argument(k, action="store_true")
    a = ap.parse_args()
    if a.hist_fetch:
        return hist_fetch()
    if a.hist:
        return hist_study()
    if a.inventory:
        return inventory()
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
