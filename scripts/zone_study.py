#!/usr/bin/env python3
"""Paquete de zona favorable (entrada, salida y SL). Pre-registro: reports/prereg_zona_20261229.md.

    python -u scripts/zone_study.py [--step N]      # → reports/zone_study_YYYYMMDD.md
"""
import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import _exec_engine as E  # noqa: E402
import _study as ST  # noqa: E402
import exit_study as X  # noqa: E402
import exit_target_study as T  # noqa: E402
import profit_study as PS  # noqa: E402
from analysis import exit_rule as R  # noqa: E402

WINDOW, WINDOWS, THETA = 2880, 3, 0.25


@dataclass(frozen=True)
class Var:
    name: str
    floor: float = None       # basis mínima de cada tramo de compra (None: regla actual)
    zone: bool = False        # cada tramo de venta exige precio total ≥ 0
    sl_spot: bool = False     # venta del spot del SL al precio sin pérdida
    transfer: bool = True     # rebalanceo spot → margen
    early: bool = False       # sale en zona desde el primer pago ≤ 0


VARS = [Var("Actual"), Var("Entrada", R.ENTRY_FLOOR), Var("Entrada + salida", R.ENTRY_FLOOR, True),
        Var("Paquete", R.ENTRY_FLOOR, True, True), Var("Paquete sin transferir margen", R.ENTRY_FLOOR, True, True, False),
        Var("Paquete, sale desde el primer pago ≤ 0", R.ENTRY_FLOOR, True, True, True, True)]
PACK = "Paquete"


def shift(v):
    """Valor de la vela siguiente: el swap con precio mínimo se ejecuta ahí solo si aún cumple."""
    return np.r_[v[1:], np.nan]


def buy_floor(S, C, t, pol, floor):
    """Compra por tramos: dispara con basis ≥ 0,25 y cada tramo llena solo a basis ≥ `floor`, dentro de la ventana."""
    x, n = S.ex("buy", C.c), E.n_slices(S, C.usd, pol)
    ok, u = shift(x) >= floor, C.usd / n
    fills, push, k, end = [], 0.0, t - 1, min(t + pol.win_e, S.n - 2)
    for q in range(n):
        i = t if q == 0 else k + pol.gap - 1
        if i >= end:
            break
        h = E._first(ok[i:end] & (x[i:end] >= THETA) if q == 0 else ok[i:end])
        if h < 0:
            break
        j = i + h + 1
        push *= E.RHO ** (j - k) if q else 0.0
        fills.append((j, C.c + push))
        push += 2 * S.b * u
        k = j
    return (fills, n) if fills else None


def life(S, C, res, t, hold, v, adl):
    """Una operación: como `exit_target_study.lifecycle`, con las reglas de `v`."""
    fills, n = res
    pol0, frac = T.POL[adl], len(fills) / n
    js, cs = np.array([f[0] for f in fills]), np.array([f[1] for f in fills])
    SE, PE = float(np.mean(S.sc[js] * (1 + cs / 100))), float(np.mean(S.pc[js] * (1 - PS.PERP / 100)))
    b0, G, k = (PE / SE - 1) * 100, float(np.mean(S.G[js])), int(js[-1]) + 1
    sig = max(t + hold, k)
    end = max(min(sig + WINDOWS * WINDOW, S.n - PS.MTM_TAIL), sig)
    start = sig
    if v.early:
        i = np.searchsorted(S.f_ts, S.ts[k], "right")
        neg = np.where(S.daily[i:] <= 0)[0]
        if len(neg):
            start = min(sig, max(k, int(np.searchsorted(S.ts, S.f_ts[i + neg[0]]))))
    pc1, x1 = shift(S.pc), shift(C.x)
    bank = fund = cost = push = 0.0
    w, sold, nreb, nxt, prev, code, out = 1.0, 0, 0, start, None, 1, k
    while w > 1e-9:
        a = max(k, nxt)
        i, forced = end, True
        if a < end and not (sold and not v.zone):
            lo, size = a, 720
            while lo < end and forced:
                hi = min(lo + size, end)
                s = slice(lo, hi)
                if v.zone:
                    ok = (bank - cost) * 100 + w * R.result_at_basis(SE, PE, pc1[s], x1[s]) >= 0
                    ok &= C.dry[s] | (np.arange(lo, hi) >= sig)
                else:
                    ok = C.x[s] >= 0
                h = E._first(ok)
                if h >= 0:
                    i, forced = lo + h, False
                lo, size = hi, size * 3
        elif sold and not v.zone:
            i = a
        i = max(i, a)
        j = S.price_bar(i + 1) if i + 1 < S.n else None
        if j is None or j < k:
            if i + 15 >= S.n - 2:
                j = min(max(k, i + 1), S.n - 2)
            else:
                nxt = i + 15
                if forced:
                    end = max(end, nxt)
                continue
        # ── rebalanceo o seguros antes de esa venta ──
        liq = PE * 2 / (1 + E.MMR)
        stop = PE + pol0.F * (liq - PE)
        pol = replace(pol0, delta=1 - R.sl_spot(SE, PE, stop) / stop) if v.sl_spot else pol0
        usd = w * frac * C.usd
        tr = E._first(S.mh[k:j] >= PE + T.REBAL * (stop - PE)) if j > k and v.transfer else -1
        cut = k + tr
        r2 = min(cut + PS.REB_LAT, j - 1) if tr >= 0 else -1
        if tr >= 0 and r2 > cut and E._first(S.mh[k:r2 + 1] >= stop) < 0:
            ev = E.protect(S, k, cut, PE, SE, usd, pol, 1.0)
            if ev is None:
                s2, p2 = float(S.scf[r2]), float(S.pc[r2])
                gain = s2 / SE - 1
                bank += w * R.price_result(SE, PE, s2, p2, fee=0) / 100
                fund += w * (S.G[r2] - G) / PE
                if gain > 0:
                    cost += w * gain * (S.a + S.b * usd * gain + PS.PERP) / 100
                SE, PE, G, k, nreb = s2, p2, float(S.G[r2]), r2 + 1, nreb + 1
                continue
        else:
            ev = E.protect(S, k, j, PE, SE, usd, pol, 1.0)
        if ev:
            val, out, case = ev
            bank += w * (val - (PE / SE - 1) * (float(S.pc[out]) / PE - 1))
            fund += w * (S.G[out] - G) / PE
            code = {"A": 2, "B": 3, "AB": 4, "D": 5}[case]
            sold += pol.a_slices if case in ("A", "D") else 1
            break
        push = push * E.RHO ** max(j - prev, 1) if prev is not None else 0.0
        bank += R.price_result(SE, PE, S.scf[j] * (1 - (C.c + push) / 100), S.pc[j]) / 100 / n
        fund += (S.G[j] - G) / PE / n
        push += 2 * S.b * C.usd / n
        sold, w, out, prev = sold + 1, w - 1 / n, j, j
        k, nxt = j + 1, j + pol.gap - 1
    price, fund = (bank - cost) * 100 * frac, fund * 100 * frac
    gas = PS.GAS_USD * (len(fills) + sold + 2 * nreb) / C.usd * 100
    return {"net": price + fund - gas, "price": price, "fund": fund, "b0": b0, "frac": frac, "case": code,
            "out_ms": int(S.ts[min(int(out), S.n - 1)]), "wait_h": (int(out) - sig) / 60, "reb": nreb}


def work(job):
    sym, months, funding, cost, cand, step = job
    d = E.load(sym, months)
    if d is None or len(d["ts"]) < 40_000:
        return None
    S = E.Sym(sym, d, funding, cost)
    out = []
    with np.errstate(invalid="ignore"):
        if np.nanmean(np.abs(S.pc / S.sc - 1) * 100) > 3:
            return None
        C, pol = T.Ctx(S, funding[1] * 100), T.POL[None]
        for c in cand.iloc[::step].itertuples():
            t = int(np.searchsorted(S.ts, int(c.funding_ts)))
            if t < 10_080 or t >= S.n - PS.MTM_TAIL - 1440:
                continue
            hold = PS.exit_minutes(S, t, 3, 0.0)
            if hold is None or t + hold >= S.n - PS.MTM_TAIL:
                hold = S.n - PS.MTM_TAIL - t
            fills = {None: E.leg(S, t, "buy", C.usd, pol), R.ENTRY_FLOOR: buy_floor(S, C, t, pol, R.ENTRY_FLOOR)}
            for vi, v in enumerate(VARS):
                r = fills[v.floor]
                for a, adl in enumerate((None, 0.30)):
                    x = life(S, C, r, t, hold, v, adl) if r and r[0] else {
                        "net": 0.0, "price": 0.0, "fund": 0.0, "b0": np.nan, "frac": 0.0, "case": 0, "out_ms": int(S.ts[t]), "wait_h": 0, "reb": 0}
                    out.append({"sym": sym, "vi": 2 * vi + a, "t_ms": int(S.ts[t]), "p_prod": c.p_prod, **x})
    return pd.DataFrame(out)


def main():
    import engine_v2 as V2
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--workers", type=int, default=10)
    a = ap.parse_args()
    months = [str(m) for m in pd.period_range(V2.FIRST, V2.LAST, freq="M")]
    cand, syms = PS.candidates()
    funding, cost = E.funding_table(syms), E.cost_table()
    jobs = [(s, [m for m in syms[s] if m in months], funding[s], cost(s), cand[cand.symbol == s], a.step)
            for s in sorted(syms) if s in funding and (cand.symbol == s).any()]
    with ProcessPoolExecutor(a.workers) as ex:
        df = pd.concat([p for p in ex.map(work, jobs) if p is not None], ignore_index=True)
    if df.net.isna().any():
        raise SystemExit("hay resultados vacíos: revisar el motor antes de leer la tabla")
    X.POLICIES = {v.name: (2 * i, 2 * i + 1, None) for i, v in enumerate(VARS)}
    base = df[(df.vi == 1) & (df.case == 5)]
    ref = pd.Series((base.out_ms // ST.DAY).to_numpy(), index=pd.MultiIndex.from_frame(base[["sym", "t_ms"]])).to_dict()
    ops = {v.name: X.wide(df, v.name) for v in VARS}
    keys = [((v.name, d), v.name, X.P_ADL, False, X.NO, d) for v in VARS for d in (False, True)]
    with ProcessPoolExecutor(a.workers, initializer=X._init, initargs=(ops, ref)) as ex:
        res = dict(ex.map(X._job, keys))
    per = []
    for i, v in enumerate(VARS):
        z = df[df.vi == 2 * i]
        o = z[z.frac > 0]
        n, sl, s = o[o.case == 1], o[o.case.isin([2, 3, 4])], np.sort(o.net.to_numpy())
        per.append({"variante": v.name, "entra %": len(o) / len(z) * 100, "b0 med": o.b0.median(), "neto": (o.net / o.frac).mean(), "precio": o.price.mean(),
                    "funding": o.fund.mean(), "precio ≥ 0 %": (o.price >= 0).mean() * 100, "salida normal ≥ 0 %": (n.price >= 0).mean() * 100,
                    "espera p90 h": n.wait_h.quantile(0.9), "SL %": len(sl) / len(o) * 100, "precio med SL": sl.price.median(),
                    "p5": np.quantile(s, 0.05), "peor 1 %": s[: max(1, len(s) // 100)].mean()})
    cart = [X.row(v.name + (" · sin BULLA" if d else ""), res[(v.name, d)]) for d in (False, True) for v in VARS]
    (c0, q0), (c1, q1) = res[("Actual", False)], res[(PACK, False)]
    dc, dq, dw = c1["month"] - c0["month"], q1["month"] - q0["month"], X.pooled_es1(c1, q1) - X.pooled_es1(c0, q0)
    off = (dc < -0.2 and dq < -0.2) or dw < -2
    dst = ROOT / "reports" / f"zone_study_{datetime.now(timezone.utc):%Y%m%d}.md"
    dst.write_text("\n\n".join([
        f"# Zona favorable en entrada, salida y SL — {datetime.now(timezone.utc):%Y%m%d}",
        f"Pre-registro: `prereg_zona_20261229.md`. {len(df) // (2 * len(VARS)):,} señales (1 de cada {a.step}), {df.sym.nunique()} tokens. Los mismos datos de la "
        "exploración: confirma, no prueba. El motor no calibra la salida y supone que el swap llena al precio exigido.",
        "## Por operación (sin ADL)", ST.md(pd.DataFrame(per), 2),
        "## Cartera de 5 cupos (ADL sorteado, p = 0,22, 200 repeticiones)", ST.md(pd.DataFrame(cart), 2),
        "## Decisión", f"- Paquete frente a la regla actual: {dc:+.2f} pp/mes antes de octubre, {dq:+.2f} después; peor 1 % conjunto {dw:+.2f} pp.\n"
        f"- Freno del pre-registro: **{'se activa: ZONE_RULES queda en 0' if off else 'no se activa: ZONE_RULES queda en 1 por decisión del usuario'}**."]) + "\n",
        encoding="utf-8")
    print(dst.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
