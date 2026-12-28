#!/usr/bin/env python3
"""Tendencia en perps cripto: la receta de las guías contra reglas simples — LOCAL, read-only.

Pre-registro: reports/prereg_estrategias_20261228.md §3. Datos: _bars (1h desde 2021, con deslistados) y funding.

    python -u scripts/trend_study.py [--workers 8]     # → reports/trend_study_YYYYMMDD.md
"""
import argparse
import json
import math
import sys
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
from analysis import trend_indicators as TI  # noqa: E402

DAY = ST.DAY
COST = 0.0015                       # por lado: taker + slippage
FUND_OLD = 0.0003                   # %/día en contra del largo antes de 2024
N_UNI, MIN_AGE_D = 30, 60
RISK, MAX_POS, MAX_GROSS = 0.005, 0.20, 2.0
TEST0 = pd.Timestamp("2025-01-01").value // 10**6
TARGET = 0.20
SKIPS = {"G": (), "G−ADX": ("adx",), "G−Supertrend": ("supertrend",), "G−RSI": ("rsi",), "G−Bollinger": ("bbw",)}
STABLE = {"USDC", "BUSD", "TUSD", "FDUSD", "USDP", "DAI", "USDE", "USD1", "RLUSD", "XUSD", "BTCDOM", "DEFI", "BLUEBIRD", "FOOTBALL"}


def closed(a, hours):
    return B.resample(a, hours)


def guide_trades(job):
    """Operaciones de la receta para un símbolo: [(variante, tf, lado, t_in, t_out, px_in, px_out, stop%)]."""
    sym = job
    a = B.load(f"{sym}USDT")
    if a is None:
        return sym, [], None
    out = []
    for tf in (4, 24):
        b = closed(a, tf)
        if len(b) < 80:
            continue
        ts, o, h, l, c = (b[:, k] for k in range(5))
        for name, skip in SKIPS.items():
            sig, xl, xs, atr = TI.guide_signal(o, h, l, c, skip)
            for side in (1, -1):
                i, n = 0, len(b)
                while i < n - 1:
                    if sig[i] != side:
                        i += 1
                        continue
                    j = i + 1                                 # se entra en la apertura siguiente
                    px, dist = o[j], 1.5 * atr[i]
                    stop, k, ex = px - side * dist, j, None
                    while k < n:
                        if (l[k] <= stop) if side > 0 else (h[k] >= stop):
                            ex = min(stop, o[k]) if side > 0 else max(stop, o[k])
                            t_out = ts[k]
                            break
                        if (xl if side > 0 else xs)[k]:
                            if k + 1 >= n:
                                ex, t_out = c[k], ts[k] + tf * B.H
                            else:
                                ex, t_out, k = o[k + 1], ts[k + 1], k + 1
                            break
                        k += 1
                    if ex is None:
                        ex, t_out, k = c[-1], ts[-1] + tf * B.H, n
                    out.append((name, tf, side, int(ts[j]), int(t_out), float(px), float(ex), float(dist / px)))
                    i = max(k, j)
    d = closed(a, 24)
    return sym, out, d


def load_all(workers):
    f = ROOT / "cache" / "binance" / "tradfi_all.json"
    bad = set(json.loads(f.read_text())) | STABLE
    syms = sorted(p.stem[:-4] for p in (B.DIR / "perp").glob("*USDT.npz") if p.stem[:-4] not in bad)
    trades, daily = [], {}
    with ProcessPoolExecutor(workers) as ex:
        for sym, tr, d in ex.map(guide_trades, syms, chunksize=4):
            if d is not None and len(d):
                daily[sym] = d
            trades += [(sym, *x) for x in tr]
    t = pd.DataFrame(trades, columns=["sym", "var", "tf", "side", "t_in", "t_out", "px", "ex", "dist"])
    return t, daily


def panel(daily, col):
    return pd.DataFrame({s: pd.Series(d[:, col], index=(d[:, 0] // DAY).astype(int)) for s, d in daily.items()}).sort_index()


def universe(C, V):
    """Máscara día × símbolo: 30 mayores por volumen de los 30 d previos al mes, con ≥ 60 d de historia."""
    m = pd.to_datetime(C.index * DAY, unit="ms").to_period("M")
    v30 = V.rolling(30, min_periods=20).mean().shift(1)
    age = C.notna().cumsum().shift(1)
    mask = pd.DataFrame(False, index=C.index, columns=C.columns)
    for per in m.unique():
        k = np.flatnonzero(m == per)
        x = v30.iloc[k[0]].where((age.iloc[k[0]] >= MIN_AGE_D) & C.iloc[max(k[0] - 1, 0)].notna()).dropna()
        top = x.nlargest(N_UNI).index
        mask.loc[C.index[k], top] = True
    return mask


def funding_daily(index, columns):
    from binance_dataset import OUT_CSV
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "funding_ts"])
    fr["d"] = fr.funding_ts // DAY
    f = fr.groupby(["d", "symbol"]).rate.sum().unstack()
    f = f.reindex(index=index, columns=columns)
    old = index < pd.Timestamp("2024-01-01").value // 10**6 // DAY
    f[old] = FUND_OLD
    return f.fillna(0.0)


def weights_backtest(W, R, F):
    """Pesos decididos al cierre del día d−1 y puestos en la apertura del día d (≈ cierre d−1). Serie diaria."""
    W = W.fillna(0.0)
    g = W.abs().sum(axis=1)
    W = W.mul((MAX_GROSS / g).clip(upper=1.0).fillna(1.0), axis=0)
    turn = (W - W.shift(1).fillna(0.0)).abs().sum(axis=1)
    return (W * R).sum(axis=1) - (W * F).sum(axis=1) - turn * COST


def guide_portfolio(t, mask, F, O, C, long_only):
    """Riesgo fijo de 0,5 % por operación, nocional ≤ 20 %, bruto ≤ 200 %. Marca diaria a mercado."""
    if long_only:
        t = t[t.side > 0]
    d_in = (t.t_in // DAY).astype(int)
    pos = pd.Series(range(len(mask)), index=mask.index)
    ok = d_in.isin(mask.index)
    t, d_in = t[ok], d_in[ok]
    inu = mask.to_numpy()[pos[d_in].to_numpy(), mask.columns.get_indexer(t.sym)]
    t = t[inu].sort_values("t_in")
    w = np.minimum(RISK / t.dist.to_numpy(), MAX_POS)
    days = mask.index.to_numpy()
    pnl = pd.Series(0.0, index=mask.index)
    gross, held = [], {}
    Cn, Fn = {s: C[s].to_numpy() for s in t.sym.unique()}, {s: F[s].to_numpy() for s in t.sym.unique()}
    n_ops, wins, gp, gl = 0, 0, 0.0, 0.0
    arr = pnl.to_numpy().copy()
    for r, wi in zip(t.itertuples(), w):
        gross = [g for g in gross if g[0] > r.t_in]
        held = {s: e for s, e in held.items() if e > r.t_in}
        if r.sym in held or sum(g[1] for g in gross) + wi > MAX_GROSS:
            continue
        gross.append((r.t_out, wi))
        held[r.sym] = r.t_out
        a = int(np.searchsorted(days, r.t_in // DAY))
        b = int(np.searchsorted(days, min(r.t_out // DAY, days[-1])))
        cl, fu, prev, tot = Cn[r.sym], Fn[r.sym], r.px, -COST
        arr[a] -= COST * wi
        for k in range(a, b + 1):
            px = r.ex if k == b else cl[k]
            if np.isnan(px):
                px = prev
            x = r.side * (px - prev) / r.px - (r.side * fu[k] if k < b else 0.0)      # el largo paga el funding positivo
            arr[k] += x * wi
            tot += x
            prev = px
        arr[b] -= COST * wi
        tot -= COST
        if r.t_in >= TEST0:
            n_ops += 1
            wins += tot > 0
            gp, gl = gp + max(tot, 0) * wi, gl + max(-tot, 0) * wi
    return pd.Series(arr, index=mask.index), {"ops": n_ops, "aciertos %": wins / max(n_ops, 1) * 100, "FB": gp / gl if gl else np.nan}


def stats(r):
    if r.std() == 0 or len(r) < 20:
        return dict(sr=0.0, dd=0.0, m=0.0, vol=0.0)
    eq = (1 + r).cumprod()
    return dict(sr=float(r.mean() / r.std() * math.sqrt(365)), dd=float(((eq.cummax() - eq) / eq.cummax()).max() * 100),
                m=float(r.mean() * 30 * 100), vol=float(r.std() * math.sqrt(365) * 100))


def deflated(r, srs_daily):
    """Deflated Sharpe (Bailey y López de Prado): P(Sharpe real > máximo esperado por azar entre los ensayos)."""
    from scipy.stats import norm
    n, sr = len(r), r.mean() / r.std()
    v, N = np.var(srs_daily, ddof=1), len(srs_daily)
    g = 0.5772156649
    sr0 = math.sqrt(v) * ((1 - g) * norm.ppf(1 - 1 / N) + g * norm.ppf(1 - 1 / (N * math.e)))
    sk, ku = float(((r - r.mean()) ** 3).mean() / r.std() ** 3), float(((r - r.mean()) ** 4).mean() / r.std() ** 4)
    return float(norm.cdf((sr - sr0) * math.sqrt(n - 1) / math.sqrt(max(1e-9, 1 - sk * sr + (ku - 1) / 4 * sr ** 2))))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    trades, daily = load_all(a.workers)
    C, O, V, Hi, Lo = (panel(daily, k) for k in (4, 1, 5, 2, 3))
    mask = universe(C, V)
    R = C.pct_change(fill_method=None).clip(-0.95, 5).fillna(0.0)
    F = funding_daily(C.index, C.columns)
    vol = R.where(C.notna()).rolling(30, min_periods=20).std() * math.sqrt(365)
    inv = (TARGET / vol.clip(lower=0.10) / N_UNI * 2).clip(upper=MAX_POS)
    # D: Donchian 20/55/100, posición hasta romper el extremo contrario de la mitad de la ventana
    def donchian(n):
        hi, lo = Hi.rolling(n).max().shift(1), Lo.rolling(n).min().shift(1)
        xh, xl = Hi.rolling(n // 2).max().shift(1), Lo.rolling(n // 2).min().shift(1)
        c, s = C.to_numpy(), np.zeros(C.shape)
        hi, lo, xh, xl = (x.to_numpy() for x in (hi, lo, xh, xl))
        st = np.zeros(C.shape[1])
        with np.errstate(invalid="ignore"):
            for i in range(len(c)):
                st = np.where((st > 0) & (c[i] < xl[i]), 0, np.where((st < 0) & (c[i] > xh[i]), 0, st))
                st = np.where(c[i] > hi[i], 1, np.where(c[i] < lo[i], -1, st))
                st = np.where(np.isnan(c[i]), 0, st)
                s[i] = st
        return pd.DataFrame(s, index=C.index, columns=C.columns)

    sigD = sum(donchian(n) for n in (20, 55, 100)) / 3
    sigT = (np.sign(C / C.shift(28) - 1) + np.sign(C / C.shift(90) - 1)) / 2
    series, extra = {}, {}
    for lab, lo_ in (("L/C", False), ("solo L", True)):
        for name, sg in (("D Donchian", sigD), ("T momentum", sigT)):
            s = sg.clip(lower=0) if lo_ else sg
            series[(name, "1d", lab)] = weights_backtest((s * inv).shift(1).where(mask, 0.0), R, F)
        for tf in (4, 24):
            for name in SKIPS:
                t = trades[(trades["var"] == name) & (trades.tf == tf)]
                k = (name, "4h" if tf == 4 else "1d", lab)
                series[k], extra[k] = guide_portfolio(t, mask, F, O, C, lo_)
    d0 = pd.Timestamp("2021-04-01").value // 10**6 // DAY
    te = TEST0 // DAY
    srs = [series[k][series[k].index >= te] for k in series]
    srd = [float(x.mean() / x.std()) for x in srs]
    carry = None
    f = ROOT / "cache" / "alpha_daily.pkl"
    if f.exists():
        x = pd.read_pickle(f)[("base", "n")]
        carry = x.groupby(pd.to_datetime(x.index * DAY, unit="ms").to_period("M")).sum() * 100
    rows, scaled = [], {}
    for k, r in series.items():
        tr = r[(r.index >= d0) & (r.index < te)]
        lev = TARGET / max(tr.std() * math.sqrt(365), 1e-6)
        r = r * lev
        scaled[k] = r
        x, q = r[r.index >= te], r[r.index >= ST.Q0 // DAY]
        s0, s1 = stats(r[(r.index >= d0) & (r.index < te)]), stats(x)
        mon = x.groupby(pd.to_datetime(x.index * DAY, unit="ms").to_period("M")).sum() * 100
        cor = float(mon.corr(carry.reindex(mon.index))) if carry is not None else np.nan
        ds = deflated(x, srd)
        rows.append({"regla": k[0], "vela": k[1], "lados": k[2], "Sharpe 21–24": s0["sr"], "Sharpe prueba": s1["sr"],
                     "DSR": ds, "%/mes prueba": s1["m"], "vol %": s1["vol"], "caída %": s1["dd"], "Q %/mes": q.mean() * 3000,
                     "meses +": f"{(mon > 0).sum()}/{len(mon)}", "corr carry": cor, "palanca": lev,
                     **{z: extra.get(k, {}).get(z, np.nan) for z in ("ops", "aciertos %", "FB")},
                     "pasa": "sí" if s1["sr"] >= .8 and ds >= .9 and s1["dd"] <= 20 and q.mean() >= 0
                     and (np.isnan(cor) or abs(cor) <= .3) else "no"})
    t = pd.DataFrame(rows).sort_values("Sharpe prueba", ascending=False)
    ref = {"BTC comprado": R["BTC"], "Universo, pesos iguales": (R * mask).sum(axis=1) / mask.sum(axis=1).clip(lower=1)}
    rt = pd.DataFrame([{"referencia": n, **{f"{z}": v for z, v in stats(r[r.index >= te]).items()},
                        "Q %/mes": r[r.index >= ST.Q0 // DAY].mean() * 3000} for n, r in ref.items()])
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    L = [f"# Tendencia en perps cripto — {today}", "", "Pre-registro: `reports/prereg_estrategias_20261228.md` §3.", "",
         f"{len(daily)} perps desde 2021 (deslistados incluidos); universo mensual de {N_UNI}. Prueba 2025-01-01 → "
         f"{pd.to_datetime(C.index[-1] * DAY, unit='ms'):%Y-%m-%d}. Costo 0,15 % por lado y funding real. Todas escaladas a 20 % de "
         "volatilidad con la de 2021–2024.", "", "## 1. Reglas", ST.md(t), "", "## 2. Referencias sin escalar", ST.md(rt), "",
         f"**Veredicto: {'pasa ' + '; '.join(' '.join(map(str, x)) for x in t[t.pasa == 'sí'][['regla', 'vela', 'lados']].to_numpy()) if (t.pasa == 'sí').any() else 'ninguna regla pasa'}.**"]
    (ROOT / "reports" / f"trend_study_{today}.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    pd.to_pickle(scaled, ROOT / "cache" / "trend_daily.pkl")
    print("\n".join(L))


if __name__ == "__main__":
    main()
