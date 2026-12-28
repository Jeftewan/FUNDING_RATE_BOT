#!/usr/bin/env python3
"""Carry de acciones tokenizadas: largo bStock (spot Binance) + corto perp TradFi — LOCAL, read-only.

Pre-registro: reports/prereg_estrategias_20261228.md §2.

    python -u scripts/refresh_data.py --only bars
    python -u scripts/equity_carry_study.py --fetch     # funding liquidado y libros actuales
    python -u scripts/equity_carry_study.py             # → reports/equity_carry_study_YYYYMMDD.md
    python -u scripts/equity_carry_study.py --v2        # entrada y salida mejoradas → reports/equity_carry_v2_YYYYMMDD.md
                                                        # (reports/prereg_salidas_20261228.md §5)
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _bars as B  # noqa: E402
import _study as ST  # noqa: E402
from binance_dataset import FAPI, OUT_CSV, SAPI, _get  # noqa: E402

PAIRS = ROOT / "cache" / "binance" / "tradfi_pairs.json"
BOOKS = ROOT / "cache" / "binance" / "tradfi_books.json"
SPOT_FEE, PERP_FEE, HALF_SPREAD = 0.10, 0.05, 0.02      # % por lado
MIN_SPOT_VOL, MIN_DAYS = 0.5e6, 30
VARS = {"V1": dict(slots=5, enter=6.0, leave=1.0), "V2": dict(slots=10, enter=6.0, leave=1.0),
        "V3": dict(slots=5, enter=6.0, neg=3)}
LEVS = (2, 3, 5)
VARS2 = {"E1 señal 30 d": dict(sig="F30"), "E2 + espera de basis": dict(sig="F30", wait=True),
         "E3 + 70 % maker": dict(sig="F30", wait=True, maker=0.7)}
LEVS2, SLOTS2, MAKER_FEE = (2, 5, 10), (5, 10), 0.02
IMPACT_USD = 100_000


def rt_cost(spot_fee=SPOT_FEE, maker=0.0):
    """Ida y vuelta, %. La fracción `maker` paga la comisión baja del perp y no cruza el spread."""
    return 2 * spot_fee + 2 * (PERP_FEE + maker * (MAKER_FEE - PERP_FEE)) + 4 * HALF_SPREAD * (1 - maker)


def fetch_books():
    """Impacto (pb) de comprar/vender en cada pierna según el libro actual."""
    pairs = json.loads(PAIRS.read_text())

    def one(kv):
        perp, spot = kv
        out = {}
        for k, url, sym in (("spot", f"{SAPI}/api/v3/depth", spot), ("perp", f"{FAPI}/fapi/v1/depth", perp)):
            r = _get(url, {"symbol": sym, "limit": 1000})
            out[k] = {s: [[float(p), float(q)] for p, q in r.json()[s]] for s in ("bids", "asks")} if r else None
        return perp, out

    with ThreadPoolExecutor(6) as ex:
        books = dict(ex.map(one, pairs.items()))
    BOOKS.write_text(json.dumps({"ts": time.time(), "books": books}))
    print(f"libros: {len(books)} pares")


def impact_bp(side, usd) -> float:
    """Desvío medio (pb) frente al mejor precio al consumir `usd`; inf si el libro no alcanza."""
    if not side:
        return float("inf")
    left, qty = usd, 0.0
    for p, q in side:
        take = min(left, p * q)
        qty += take / p
        left -= take
        if left <= 1e-9:
            return abs(usd / qty / side[0][0] - 1) * 1e4
    return float("inf")


def load_pair(perp, spot, fr):
    """Tabla horaria del par: precios de cierre de la vela previa, funding acumulado y F7."""
    a, b = B.load(perp), B.load(spot, "spot")
    if a is None or b is None:
        return None
    p = pd.DataFrame({"P": a[:, 4]}, index=(a[:, 0] + B.H).astype(np.int64))       # precio conocido en ts = cierre
    s = pd.DataFrame({"S": b[:, 4], "V": b[:, 5]}, index=(b[:, 0] + B.H).astype(np.int64))
    d = p.join(s, how="inner")
    if len(d) < MIN_DAYS * 24 or not len(fr):
        return None
    f = pd.Series(fr.rate.to_numpy() * 100, index=(fr.funding_ts.to_numpy() // B.H) * B.H).groupby(level=0).sum()
    d["f"] = f.reindex(d.index).fillna(0.0)
    d["last"] = f.reindex(d.index).ffill()
    d["neg3"] = (f <= 0).astype(int).rolling(3).sum().reindex(d.index).ffill()
    d["F7"] = d.f.rolling(168, min_periods=120).sum() / 7 * 365
    d["VM"] = d.V.rolling(24).sum().rolling(168, min_periods=48).median()
    d["age"] = np.arange(len(d)) / 24
    return d


def add_v2(d):
    """Dividendos neutros, funding medio de 30 d y basis frente a sus 7 d previos (sin la vela actual)."""
    d = d.copy()
    d["f"] = d.f.where(d.f > -1.0, 0.0)
    d["F30"] = d.f.rolling(720, min_periods=600).sum() / 30 * 365
    b = d.P / d.S - 1
    past = b.shift(1).rolling(168, min_periods=100)
    d["rich"], d["cheap"] = b >= past.quantile(.75), b <= past.quantile(.50)
    return d


def simulate(data, slots, enter, lev, leave=None, neg=None, cost=None, offset=0, sig="F7", wait=False):
    """Cartera horaria. Devuelve serie diaria (% del capital), operaciones y caída.
    `wait`: entra solo con basis alta y sale con basis baja (hasta 24 h); se ejecuta 1 h después de verla."""
    cost = rt_cost() if cost is None else cost
    idx = np.unique(np.concatenate([d.index.to_numpy() for d in data.values()]))
    idx = idx[idx >= idx[0] + offset * ST.DAY]
    w = 100.0 / slots / (1 + 1 / lev)                       # nocional por cupo, % del capital
    rows = {k: (d.index.to_numpy(), d) for k, d in data.items()}
    dec = idx[idx % ST.DAY == 0]
    pos, ops, pnl = {}, [], {}

    def mark(k, t0, t1):
        """PnL del par en (t0, t1]: funding cobrado (sobre el precio relativo) + basis − reposición de margen."""
        ts, d = rows[k]
        a, b = np.searchsorted(ts, [t0, t1], "right")
        seg = d.iloc[a:b]
        if not len(seg):
            return 0.0, 0.0, 0.0
        e = pos[k]
        fund = float((seg.f * seg.P / e["P"]).sum())
        val = (seg.S.iloc[-1] / e["S"] - seg.P.iloc[-1] / e["P"]) * 100
        dv = val - e["val"]
        e["val"] = val
        up = seg.P.max() / e["ref"] - 1
        reb = 0.0
        if up >= 0.5 / lev:                                  # reponer margen: vender spot y recomprar perp
            reb = cost * up
            e["ref"] = float(seg.P.max())
        return fund, dv, reb

    def when(k, t, nxt, col):
        """Hora de ejecución: 1 h después de la primera vela de [t, nxt) con la condición; None si no aparece."""
        ts, d = rows[k]
        a, b = np.searchsorted(ts, [t, nxt - B.H], "left")
        hit = np.flatnonzero(d[col].to_numpy()[a:b])
        return int(ts[a + hit[0]]) + B.H if len(hit) else None

    for i, t in enumerate(dec[:-1]):
        nxt = dec[i + 1]
        t_ex = t + B.H                                        # se decide a las 00:00 y se ejecuta 1 h después
        info = {}
        for k, (ts, d) in rows.items():
            j = np.searchsorted(ts, t, "right") - 1
            if j >= 0 and t - ts[j] <= 3 * B.H:
                info[k] = d.iloc[j]
        day, free = 0.0, slots - len(pos)
        for k in list(pos):
            r = info.get(k)
            out = r is not None and (r[sig] < leave if neg is None else r.neg3 >= neg and t - pos[k]["t"] >= ST.DAY)
            if out:
                t_out = (when(k, t, nxt, "cheap") or nxt) if wait else t_ex
                f_, v_, c_ = mark(k, t, t_out)
                e = pos[k]
                tot = f_ + v_ - c_ - cost / 2
                e["net"] += tot
                day += tot * w / 100
                ops.append((k, e["t"], t_out, e["net"]))
                del pos[k]
        cand = sorted(((r[sig], k) for k, r in info.items() if k not in pos and r[sig] >= enter and r.VM >= MIN_SPOT_VOL
                       and r.age >= MIN_DAYS), reverse=True)
        for _, k in cand[: free if wait else slots - len(pos)]:    # con espera, el cupo que sale hoy se usa mañana
            ts, d = rows[k]
            t_in = when(k, t, nxt, "rich") if wait else t_ex
            if t_in is None:
                continue
            j = np.searchsorted(ts, t_in, "left")
            if j >= len(ts) or ts[j] - t_in > 2 * B.H:
                continue
            x = d.iloc[j]
            pos[k] = {"t": int(ts[j]), "S": x.S, "P": x.P, "ref": x.P, "val": 0.0, "net": -cost / 2}
            day -= cost / 2 * w / 100
        for k in pos:
            f_, v_, c_ = mark(k, max(t, pos[k]["t"]), nxt)
            pos[k]["net"] += f_ + v_ - c_
            day += (f_ + v_ - c_) * w / 100
        pnl[t // ST.DAY] = day
    for k, e in pos.items():
        ops.append((k, e["t"], int(dec[-1]), e["net"] - cost / 2))
    s = pd.Series(pnl)
    eq = 100 + s.cumsum()
    return s, pd.DataFrame(ops, columns=["sym", "t_ms", "out_ms", "net"]), float(((eq.cummax() - eq) / eq.cummax()).max() * 100)


def main_v2(data):
    """Entrada y salida mejoradas; mismo gate de §2 más el techo de capacidad ya medido."""
    data = {k: add_v2(d) for k, d in data.items()}
    rows, series = [], {}
    for lab, fee in (("0,10 %", SPOT_FEE), ("0", 0.0)):
        for name, v in {"V1 con dividendos neutros": {}, **VARS2}.items():
            v = dict(v)
            cost = rt_cost(fee, v.pop("maker", 0.0))
            for slots in SLOTS2:
                for lev in LEVS2:
                    runs = [simulate(data, slots, 6.0, lev, leave=1.0, cost=cost, offset=o, **v) for o in range(0, 28, 7)]
                    s = pd.concat([r[0] for r in runs], axis=1).mean(axis=1)
                    lo, hi = ST.boot_ci(s.groupby(s.index // 7).sum())
                    q, ops = ST.quarters(s, 30), pd.concat([r[1] for r in runs])
                    dd, rec = float(np.mean([x[2] for x in runs])), s[s.index >= ST.Q0 // ST.DAY].mean() * 30
                    ok = s.mean() * 30 >= 0.4 and lo > 0 and dd <= 3 and (q > 0).mean() >= .75 and rec > 0
                    rows.append({"variante": name, "com. spot": lab, "cupos": slots, "lev": lev, "costo %": cost, "%/mes": s.mean() * 30,
                                 "IC lo": lo, "IC hi": hi, "Q %/mes": rec, "caída %": dd, "trim +": f"{(q > 0).sum()}/{len(q)}",
                                 "ops": len(ops) / len(runs), "neto op %": ops.net.mean(),
                                 "días med": ((ops.out_ms - ops.t_ms) / ST.DAY).median(), "pasa": "sí" if ok else "no"})
                    series[(name, lab, slots, lev)] = s
    t = pd.DataFrame(rows)
    dec, inf = t[t["com. spot"] == "0,10 %"].drop(columns="com. spot"), t[t["com. spot"] == "0"].drop(columns="com. spot")
    won = (dec[dec.variante != "V1 con dividendos neutros"].pasa == "sí").any()
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    L = [f"# Carry de acciones v2: mejor entrada y salida — {today}", "", "Pre-registro: `reports/prereg_salidas_20261228.md` §5.", "",
         "## Comisión spot 0,10 % (decide)", "", ST.md(dec), "", "## Comisión spot 0 % (informativa)", "", ST.md(inf), "",
         "## Frente a las alternativas (tasas públicas del 2026-12-28)", "",
         "- Simple Earn flexible en USDT: 1,56 % anual por encima de 200 USD (4,56 % hasta 200), es decir ~0,13 %/mes.",
         "- Préstamo de USDT en margin (VIP 0): 0,0106 % diario, 3,9 % anual. Una operación E1 cobra ~5,7 % anual bruto y ~3,0 % "
         "después de costos; E3, ~4,0 %. Apalancar el spot con USDT prestado resta con E1 y queda en cero con E3.", "",
         f"**Veredicto: {'pasa' if won else 'no pasa'}.**"]
    (ROOT / "reports" / f"equity_carry_v2_{today}.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    pd.to_pickle(series, ROOT / "cache" / "equity_carry_v2_daily.pkl")
    print("\n".join(L))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--v2", action="store_true")
    a = ap.parse_args()
    if a.fetch:
        return fetch_books()
    pairs = json.loads(PAIRS.read_text())
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "interval_hours", "funding_ts"])
    fr = fr[(fr.symbol + "USDT").isin(pairs)].sort_values("funding_ts")
    by = dict(list(fr.groupby("symbol")))
    data, bad = {}, []
    for perp, spot in pairs.items():
        d = load_pair(perp, spot, by.get(perp[:-4], fr.iloc[:0]))
        if d is None:
            bad.append(perp)
            continue
        basis = (d.P / d.S - 1) * 100
        if basis.abs().median() > 1.0:                        # otra razón de cambio (split o multiplicador)
            bad.append(perp)
            continue
        data[perp] = d
    start = min(d.index[0] for d in data.values())
    print(f"{len(data)} pares útiles, {len(bad)} fuera", flush=True)
    if a.v2:
        return main_v2(data)
    # descriptivo: basis en semana, fin de semana y saltos
    desc = []
    for k, d in data.items():
        b_ = (d.P / d.S - 1) * 100
        wk = pd.to_datetime(d.index, unit="ms").dayofweek >= 5
        rec = d[d.index >= d.index[-1] - 90 * ST.DAY]
        desc.append({"perp": k, "días": round(len(d) / 24), "vol spot M/d": d.VM.iloc[-1] / 1e6,
                     "APR 30 d": d.f.iloc[-720:].sum() / 30 * 365, "APR 90 d": rec.f.sum() / 90 * 365 if len(d) > 2100 else np.nan,
                     "|basis| med": b_.abs().median(), "|basis| finde p99": b_[wk].abs().quantile(.99),
                     "|basis| p99": b_.abs().quantile(.99), "salto 1h máx": b_.diff().abs().max()})
    desc = pd.DataFrame(desc).sort_values("vol spot M/d", ascending=False)
    rows, best = [], {}
    for name, v in VARS.items():
        for lev in LEVS:
            for lab, cost in (("0,10 %", rt_cost()), ("0", rt_cost(0.0))):
                runs = [simulate(data, lev=lev, cost=cost, offset=o, **v) for o in range(0, 28, 7)]
                s = pd.concat([r[0] for r in runs], axis=1).mean(axis=1)
                wk = s.groupby(s.index // 7).sum()
                lo, hi = ST.boot_ci(wk)
                q = ST.quarters(s, 30)
                rec = s[s.index >= ST.Q0 // ST.DAY]
                ops = pd.concat([r[1] for r in runs])
                r = {"variante": name, "lev": lev, "com. spot": lab, "%/mes": s.mean() * 30, "IC lo": lo, "IC hi": hi,
                     "Q %/mes": rec.mean() * 30, "caída %": np.mean([x[2] for x in runs]), "trim +": f"{(q > 0).sum()}/{len(q)}",
                     "ops": len(ops) / len(runs), "neto op %": ops.net.mean(), "días med": ((ops.out_ms - ops.t_ms) / ST.DAY).median()}
                rows.append(r)
                best[(name, lev, lab)] = (r, ops, s, q)
    # impacto a 100 k: nocional por cupo en los pares que se usaron en Q
    imp = {}
    if BOOKS.exists():
        bk = json.loads(BOOKS.read_text())["books"]
        for name, v in VARS.items():
            for lev in LEVS:
                usd = IMPACT_USD / v["slots"] / (1 + 1 / lev)
                o = best[(name, lev, "0,10 %")][1]
                used = o[o.out_ms >= ST.Q0].sym.value_counts()
                x = [max(impact_bp(bk[k][m] and bk[k][m][s], usd) for m, s in
                         (("spot", "asks"), ("spot", "bids"), ("perp", "asks"), ("perp", "bids"))) for k in used.index if k in bk]
                imp[(name, lev)] = (usd, float(np.median(x)) if x else np.nan, float(np.mean([z <= 10 for z in x])) if x else 0.0)
    t = pd.DataFrame(rows)
    ver = []
    for name in VARS:
        for lev in LEVS:
            r, _, _, q = best[(name, lev, "0,10 %")]
            i = imp.get((name, lev), (0, np.nan, 0))
            ok = (r["%/mes"] >= 0.4 and r["IC lo"] > 0 and r["caída %"] <= 3 and (q > 0).mean() >= .75 and r["Q %/mes"] > 0
                  and i[1] <= 10)
            ver.append({"variante": name, "lev": lev, "USD por cupo a 100 k": i[0], "impacto mediano pb": i[1],
                        "pares ≤ 10 pb %": i[2] * 100, "pasa": "sí" if ok else "no"})
    ver = pd.DataFrame(ver)
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    L = [f"# Carry de acciones tokenizadas — {today}", "", "Pre-registro: `reports/prereg_estrategias_20261228.md` §2.", "",
         f"{len(data)} pares con ≥ {MIN_DAYS} d de ambas piernas, desde {pd.to_datetime(start, unit='ms'):%Y-%m-%d}; fuera "
         f"{len(bad)} (historia corta o razón de precio distinta). Costo ida y vuelta {rt_cost():.2f} % (spot 0,10 %) o "
         f"{rt_cost(0.0):.2f} % (spot sin comisión).", "", "## 1. Pares (20 con más volumen spot)", ST.md(desc.head(20)), "",
         "## 2. Cartera", ST.md(t), "", "## 3. Capacidad y gate (comisión spot 0,10 %)", ST.md(ver), "",
         f"**Veredicto: {'pasa' if (ver.pasa == 'sí').any() else 'no pasa'}.**"]
    (ROOT / "reports" / f"equity_carry_study_{today}.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    pd.to_pickle({k: v[2] for k, v in best.items()}, ROOT / "cache" / "equity_carry_daily.pkl")
    print("\n".join(L))


if __name__ == "__main__":
    main()
