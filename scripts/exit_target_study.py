#!/usr/bin/env python3
"""¿Conviene exigir una salida favorable según la entrada? Pre-registro: reports/prereg_salida_favorable_20261229.md.

    python -u scripts/exit_target_study.py --loss      # caída disparo → llenado del motor (ajusta el costo de venta)
    python -u scripts/exit_target_study.py --run       # cada operación con cada variante → cache/exit_target_ops.pkl
    python -u scripts/exit_target_study.py             # carteras y gate → reports/exit_target_study_YYYYMMDD.md
"""
import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import _exec_engine as E  # noqa: E402
import _study as ST  # noqa: E402
import profit_study as PS  # noqa: E402
from analysis import exit_rule as R  # noqa: E402

OPS = ROOT / "cache" / "exit_target_ops.pkl"
LOSS = ROOT / "cache" / "exit_target_loss.json"
CALIB = ROOT / "cache" / "exit_target_calib.json"
USD, REBAL, WINDOW, MAX_WAIT = 1000.0, 0.6, 2880, 43_200
HOUR = 3_600_000


@dataclass(frozen=True)
class Rule:
    name: str
    each: bool = True          # cada tramo de venta mira su condición (False: solo el primero)
    mode: str = "basis"        # basis: x ≥ 0 | price: V ≥ 0 | target: V ≥ objetivo
    early: bool = False        # desde el primer pago ≤ 0, si V ≥ gas
    buy_each: bool = False     # cada tramo de compra exige basis ≥ 0
    max_wait: int = 3 * WINDOW


RULES = [Rule("S0 actual", each=False), Rule("T1 cada tramo de venta"), Rule("S1 precio ≥ 0 sin plazo", mode="price", max_wait=MAX_WAIT),
         Rule("S2 objetivo con freno", mode="target", max_wait=MAX_WAIT),
         Rule("S3 S2 desde el primer pago ≤ 0", mode="target", early=True, max_wait=MAX_WAIT),
         Rule("N1 cada tramo de compra", each=False, buy_each=True)]
POL = {d: PS.replace(PS.BASE_POL, th_x=0.0, win_x=WINDOW, adl_drop=d) for d in (None, 0.30)}


class Ctx:
    """Series por minuto de un token que solo usan datos ya ocurridos."""

    def __init__(self, S, rates, usd=USD, extra=0.0, loss=0.0, smooth=1):
        self.S, self.usd, self.loss = S, usd, loss
        pol = POL[None]
        self.n = E.n_slices(S, usd, pol)
        self.c = S.a + S.b * usd / self.n
        self.x = S.ex("sell", self.c + extra)
        if smooth > 1:                                 # sensibilidad: decide con la mediana de los últimos minutos con precio
            self.x = pd.Series(self.x).rolling(smooth, min_periods=1).median().to_numpy()
        self.extra = extra
        last = np.searchsorted(S.f_ts, S.ts, "right") - 1
        neg = np.r_[0.0, np.cumsum(np.where(rates < 0, -rates, 0.0))]
        self.paid = neg[last + 1]
        self.dry = (last >= 0) & (S.daily[np.maximum(last, 0)] <= 0)
        self.idle = np.r_[0.0, np.cumsum(self.dry)[:-1]] / 1440 * R.IDLE_DAILY
        # basis de venta horario (5 velas que cierran en la hora, como market_feature_snapshots) y su p90 de 72 h
        h = np.where(S.ts % HOUR == 0)[0]
        h = h[h >= 5]
        w = np.stack([self.x[h - q] for q in range(1, 6)]) if len(h) else np.empty((5, 0))
        ok = np.isfinite(w).any(0)
        v = np.full(len(h), np.nan)
        v[ok] = np.nanmean(w[:, ok], axis=0)
        q = pd.Series(v).rolling(R.REACH_HOURS, min_periods=R.REACH_MIN).quantile(R.REACH_Q).to_numpy()
        self.reach = np.full(S.n, np.nan)
        self.reach[h] = q
        self.reach = pd.Series(self.reach).ffill(limit=180).to_numpy()


def buy(C, t, pol, rule):
    """[(vela, costo %)], tramos previstos. Con buy_each los tramos siguientes esperan basis ≥ 0 dentro de la ventana."""
    S = C.S
    res = E.leg(S, t, "buy", C.usd, pol)
    if res is None or not res[0] or not rule.buy_each or res[1] == 1:
        return res
    ok, n = S.ex("buy", C.c) >= 0, res[1]
    fills, push, u = [res[0][0]], 2 * S.b * C.usd / n, C.usd / n
    end = min(t + pol.win_e, S.n - 2)
    k = fills[0][0]
    for _ in range(n - 1):
        i = k + pol.gap - 1
        hit = E._first(ok[i:end]) if i < end else -1
        j = S.price_bar(i + hit + 1) if hit >= 0 else None
        if j is None or j <= k:
            break
        push *= E.RHO ** (j - k)
        fills.append((j, C.c + push))
        push += 2 * S.b * u
        k = j
    return fills, n


def _ok(C, rule, s, sig, SE, PE, done, w, gas):
    """Minutos de `s` en que la regla permite vender el siguiente tramo."""
    x = C.x[s]
    if rule.mode == "basis":
        return x >= 0
    pc = C.S.pc[s]
    val = done + w * R.result_at_basis(SE, PE, pc, x)
    if rule.mode == "price":
        return val >= 0
    top = done + w * R.result_at_basis(SE, PE, pc, C.reach[s])
    late = np.arange(s.start, s.stop) >= sig
    given = np.where(late, C.paid[s] - C.paid[sig] + C.idle[s] - C.idle[sig], 0.0)
    return np.where(late, val >= R.exit_target(gas, top, given), C.dry[s] & (val >= gas))



def lifecycle(C, t, hold, rule, adl=None):
    """Una operación de principio a fin. % del nocional objetivo; None sin precio; sin entrada → frac 0."""
    S, pol = C.S, POL[adl]
    res = buy(C, t, pol, rule)
    if res is None or not res[0]:
        return {"net": 0.0, "price": 0.0, "b0": 0.0, "fund": 0.0, "frac": 0.0, "case": 0, "t_in": t, "t_out": t, "wait": 0, "r": 1.0,
                "fire": np.nan, "fill": np.nan}
    fills, n = res
    frac = len(fills) / n
    js, cs = np.array([f[0] for f in fills]), np.array([f[1] for f in fills])
    SE, PE = float(np.mean(S.sc[js] * (1 + cs / 100))), float(np.mean(S.pc[js] * (1 - PS.PERP / 100)))
    b0, PE0, G = (PE / SE - 1) * 100, PE, float(np.mean(S.G[js]))
    k_in = k = int(js[-1]) + 1
    last_bar = S.n - PS.MTM_TAIL
    sig = max(t + hold, k_in)
    end = max(min(sig + rule.max_wait, last_bar), sig)
    gas = PS.GAS_USD * (len(fills) + n) / (C.usd * frac) * 100
    watch = sig
    if rule.early:
        i = np.searchsorted(S.f_ts, S.ts[k_in], "right")
        neg = np.where(S.daily[i:] <= 0)[0]
        if len(neg):
            watch = min(sig, max(k_in, int(np.searchsorted(S.ts, S.f_ts[i + neg[0]]))))
    bank = fund = cost = push = 0.0
    w, sold, nreb, nxt, prev, code, out = 1.0, 0, 0, watch, None, 1, k_in
    fire = np.nan
    spot_px = []
    while w > 1e-9:
        # ── próxima venta con la regla ──
        a = max(k, nxt)
        i, forced = end, True
        if a < end and not (sold and not rule.each):
            lo, size = a, 720
            while lo < end and forced:                          # por bloques: la salida suele llegar en horas
                hi = min(lo + size, end)
                h = E._first(_ok(C, rule, slice(lo, hi), sig, SE, PE, (bank - cost) * 100, w, gas))
                if h >= 0:
                    i, forced = lo + h, False
                lo, size = hi, size * 3
        elif sold and not rule.each:
            i = a
        i = max(i, a)
        j = S.price_bar(i + 1) if i + 1 < S.n else None
        if j is None or j < k:
            if i + 15 >= S.n - 2:
                j = min(max(k, i + 1), S.n - 2)                 # sin precio al final de los datos: último conocido
            else:
                nxt = i + 15
                if forced:
                    end = max(end, nxt)
                continue
        # ── rebalanceo o seguros antes de esa venta ──
        liq = PE * 2 / (1 + E.MMR)
        stop = PE + pol.F * (liq - PE)
        tr = E._first(S.mh[k:j] >= PE + REBAL * (stop - PE)) if j > k else -1
        ts_ = E._first(S.mh[k:j] >= stop) if tr >= 0 else -1
        r2 = min(k + tr + PS.REB_LAT, j - 1) if tr >= 0 else -1
        cut = k + tr if tr >= 0 else j
        if tr >= 0 and (ts_ < 0 or tr < ts_) and r2 > cut and E._first(S.mh[cut:r2 + 1] >= stop) < 0:
            ev = E.protect(S, k, cut, PE, SE, w * frac * C.usd, pol, 1.0)
            if ev is None:
                s2, p2 = float(S.scf[r2]), float(S.pc[r2])
                gain = s2 / SE - 1
                bank += w * R.price_result(SE, PE, s2, p2, fee=0) / 100
                fund += w * (S.G[r2] - G) / PE
                if gain > 0:
                    cost += w * gain * (S.a + S.b * C.usd * frac * w * gain + PS.PERP) / 100
                SE, PE, G, k, nreb = s2, p2, float(S.G[r2]), r2 + 1, nreb + 1
                continue
        else:
            ev = E.protect(S, k, j, PE, SE, w * frac * C.usd, pol, 1.0)
        if ev:
            val, out, case = ev
            bank += w * (val - (PE / SE - 1) * (float(S.pc[out]) / PE - 1))      # `protect` valúa mismo USDT; aquí, misma cantidad
            fund += w * (S.G[out] - G) / PE
            code = {"A": 2, "B": 3, "AB": 4, "D": 5}[case]
            sold += pol.a_slices if case in ("A", "D") else 1
            break
        push = push * E.RHO ** max(j - prev, 1) if prev is not None else 0.0
        px = S.scf[j] * (1 - (C.c + C.extra + C.loss + push) / 100)
        if not sold and not forced:
            fire = float(C.x[i])
        spot_px.append((px / S.pc[j] - 1) * 100)
        bank += R.price_result(SE, PE, px, S.pc[j]) / 100 / n
        fund += (S.G[j] - G) / PE / n
        push += 2 * S.b * C.usd / n
        sold, w, out, prev = sold + 1, w - 1 / n, j, j
        k, nxt = j + 1, j + pol.gap - 1
    price = (bank - cost) * 100 * frac
    fund *= 100 * frac
    g = PS.GAS_USD * (len(fills) + sold + 2 * nreb) / C.usd * 100
    return {"net": price + fund - g, "price": price, "b0": b0, "fund": fund, "frac": frac, "case": code, "t_in": int(js[0]), "t_out": int(out),
            "wait": int(out) - sig, "r": float(S.pc[out]) / PE0, "fire": fire, "fill": float(np.mean(spot_px)) if spot_px and code == 1 else np.nan}


# ── Corrida ─────────────────────────────────────────────────────────────
def work(job):
    sym, months, fund, cost, cand, rules, adls, extra, loss, step, smooth = job
    d = E.load(sym, months)
    if d is None or len(d["ts"]) < 40_000:
        return sym, None
    S = E.Sym(sym, d, fund, cost)
    with np.errstate(invalid="ignore"):
        if np.nanmean(np.abs(S.pc / S.sc - 1) * 100) > 3:
            return sym, None
    C, out = Ctx(S, fund[1] * 100, extra=extra, loss=loss, smooth=smooth), []
    for c in cand.iloc[::step].itertuples():
        t = int(np.searchsorted(S.ts, int(c.funding_ts)))
        if t < 10_080 or t >= S.n - PS.MTM_TAIL - 1440:
            continue
        hold = PS.exit_minutes(S, t, 3, 0.0)
        cens = hold is None or t + hold >= S.n - PS.MTM_TAIL
        hold = S.n - PS.MTM_TAIL - t if cens else hold
        for vi, (r, a) in enumerate((r, a) for r in rules for a in adls):
            with np.errstate(invalid="ignore"):
                x = lifecycle(C, t, hold, r, a)
            out.append({"sym": sym, "vi": vi, "t_ms": int(S.ts[t]), "p_prod": c.p_prod, "cens": cens, "in_ms": int(S.ts[x.pop("t_in")]),
                        "out_ms": int(S.ts[min(x.pop("t_out"), S.n - 1)]), **x})
    return sym, pd.DataFrame(out)


def run(rules, adls, extra, loss, workers, step=1, before=None, smooth=1):
    import engine_v2 as V2
    months = [str(m) for m in pd.period_range(V2.FIRST, V2.LAST, freq="M")]
    cand, syms = PS.candidates()
    if before:
        cand = cand[cand.funding_ts < before]
    funding, cost = E.funding_table(syms), E.cost_table()
    jobs = [(s, [m for m in syms[s] if m in months], funding[s], cost(s), cand[cand.symbol == s], rules, adls, extra, loss, step, smooth)
            for s in sorted(syms) if s in funding and (cand.symbol == s).any()]
    parts, t0 = [], time.time()
    with ProcessPoolExecutor(workers) as ex:
        for i, (sym, o) in enumerate(ex.map(work, jobs)):
            if o is not None and len(o):
                parts.append(o)
            if i % 10 == 9:
                print(f"  {i + 1}/{len(jobs)} tokens ({time.time() - t0:.0f}s)", flush=True)
    return pd.concat(parts, ignore_index=True)


def measure_loss(workers):
    cal = json.loads(CALIB.read_text(encoding="utf-8"))
    d = run(RULES[:1], (None,), cal["bias"], 0.0, workers, step=20, before=ST.Q0)
    d = d[d.fire.notna() & d.fill.notna()]
    eng = float((d.fill - d.fire).median())
    loss = max(0.0, eng - cal["fill_loss_real"])
    LOSS.write_text(json.dumps({"eng": eng, "real": cal["fill_loss_real"], "loss": loss, "n": len(d)}), encoding="utf-8")
    print(LOSS.read_text(encoding="utf-8"))


# ── Informe ─────────────────────────────────────────────────────────────
def report(workers):
    import exit_study as X
    df = pd.read_pickle(OPS)
    X.POLICIES = {r.name: (2 * i, 2 * i + 1, None) for i, r in enumerate(RULES)}
    base = df[(df.vi == 1) & (df.case == 5)]
    ref = pd.Series((base.out_ms // ST.DAY).to_numpy(), index=pd.MultiIndex.from_frame(base[["sym", "t_ms"]])).to_dict()
    names = [r.name for r in RULES]
    ops = {k: X.wide(df, k) for k in names}
    jobs = [((k, d), k, X.P_ADL, False, X.NO, d) for k in names for d in (False, True)]
    with ProcessPoolExecutor(workers, initializer=X._init, initargs=(ops, ref)) as ex:
        res = dict(ex.map(X._job, jobs))
    S0 = names[0]
    cart = [X.row(k + (" · sin BULLA" if d else ""), res[(k, d)]) for d in (False, True) for k in names]
    cal, loss = (json.loads(p.read_text(encoding="utf-8")) for p in (CALIB, LOSS))
    key = ["sym", "t_ms"]
    b = df[df.vi == 0].set_index(key)
    per, gates, cond = [], [], []
    for i, k in enumerate(names):
        v = df[df.vi == 2 * i].set_index(key)
        j = b.join(v, lsuffix="_b", rsuffix="_c", how="inner")
        j = j[(j.frac_b > 0) | (j.frac_c > 0)].reset_index()
        n = v[v.case == 1]
        nb = b[b.case == 1]
        prot = lambda z: z[z.frac > 0].case.ne(1).mean() * 100  # noqa: E731
        prot_adl = [df[(df.vi == 2 * q + 1) & (df.frac > 0)].case.eq(5).mean() * 100 for q in (0, i)]
        per.append({"variante": k, "neto": v[v.frac > 0].net.mean(), "precio": n.price.mean(), "precio med": n.price.median(), "funding": n.fund.mean(),
                    "salidas ≥ 0 %": (n.price >= 0).mean() * 100, "SL %": prot(v), "ADL posible %": prot_adl[1], "espera med h": n.wait.median() / 60,
                    "espera p90 h": n.wait.quantile(0.9) / 60, "p5": v[v.frac > 0].net.quantile(0.05), "llenado": v.frac.mean()})
        if i == 0:
            continue
        g = PS.gate(j)
        c, q = res[(k, False)]
        c0, q0 = res[(S0, False)]
        added = (j.wait_c - j.wait_b)[(j.case_b == 1) & (j.case_c == 1)].median() / 1440
        checks = {"Δ op > 0 (IC)": g["lo"] > 0, "trimestres ≥ 80 %": g["wins"] >= 0.8 * g["total"], "cartera C": c["month"] >= c0["month"],
                  "cartera Q": q["month"] >= q0["month"], "p5": g["dp5"] >= -0.25,
                  "peor 1 %": X.pooled_es1(c, q) >= X.pooled_es1(c0, q0) - 1e-9,
                  "SL+ADL": prot(v) + X.P_ADL * prot_adl[1] <= prot(b.reset_index()) + X.P_ADL * prot_adl[0] + 0.5}
        if RULES[i].mode == "target":
            checks["+15 pp favorables"] = (n.price >= 0).mean() - (nb.price >= 0).mean() >= 0.15
            checks["espera ≤ 2 d"] = added <= 2
        gates.append({"variante": k, "Δ op": g["d"], "IC": f"[{g['lo']:+.3f}, {g['hi']:+.3f}]", "trim.": f"{g['wins']}/{g['total']}",
                      "Δ C": c["month"] - c0["month"], "Δ Q": q["month"] - q0["month"], "Δp5": g["dp5"], "espera añadida d": added,
                      "falla": ", ".join(x for x, y in checks.items() if not y) or "—", "pasa": "sí" if all(checks.values()) else "no"})
        for lab, col, bins in (("b0", "b0_b", [-99, 0, 0.25, 0.5, 99]), ("r", "r_b", [0, 0.7, 0.95, 1.05, 1.4, 99])):
            z = j[(j.frac_b > 0)]
            for iv, g2 in z.groupby(pd.cut(z[col], bins), observed=True):
                cond.append({"variante": k, "corte": f"{lab} {iv}", "n": len(g2), "neto S0": g2.net_b.mean(), "Δ neto": (g2.net_c - g2.net_b).mean(),
                             "Δ precio": (g2.price_c - g2.price_b).mean(), "Δ funding": (g2.fund_c - g2.fund_b).mean()})
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    dst = ROOT / "reports" / f"exit_target_study_{day}.md"
    T = lambda rows, nd=2: ST.md(pd.DataFrame(rows), nd)  # noqa: E731
    dst.write_text("\n\n".join([
        f"# Salida favorable según la entrada — {day}",
        f"Pre-registro: `prereg_salida_favorable_20261229.md`. {df[df.vi == 0].frac.gt(0).sum():,} operaciones, {df.sym.nunique()} tokens, "
        f"{pd.to_datetime(df.t_ms.min(), unit='ms'):%Y-%m-%d} a {pd.to_datetime(df.t_ms.max(), unit='ms'):%Y-%m-%d}.",
        "## 1. Calibración de la salida", f"- Error absoluto mediano {cal['mae']:.3f} pp (límite 0,10); sesgo {cal['bias']:+.3f} pp; suavización {cal['k']} min.\n"
        f"- Llegada en la primera ventana de 48 h: real {cal['real_hit']:.0%} ({cal['n_pos']} posiciones, IC {cal['ci'][0]:.0%}–{cal['ci'][1]:.0%}), "
        f"motor {cal['eng_hit'][str(cal['k'])]:.0%}.\n- Disparo → llenado: real {loss['real']:+.2f} pp, motor {loss['eng']:+.2f}; costo extra de venta "
        f"{loss['loss']:.2f} pp.\n- **{'Calibra' if cal['ok'] else 'No calibra: el resultado es indicativo'}.**",
        "## 2. Por operación (sin ADL)", T(per), "## 3. Gate frente a S0", T(gates, 3), "## 4. Cartera de 5 cupos (ADL sorteado, 200 repeticiones)", T(cart),
        "## 5. Dónde gana y dónde pierde", T(cond)]) + "\n", encoding="utf-8")
    print(T(per), T(gates, 3), T(cart), sep="\n\n")
    print("→", dst)


def sensitivity(workers, smooth=5, step=6):
    """Exploratorio (posterior al resultado): decide con el basis suavizado, como una cotización y no un print suelto."""
    cal = json.loads(CALIB.read_text(encoding="utf-8"))
    rules = RULES[:4]
    for k in (1, smooth):
        d = run(rules, (None,), cal["bias"], 0.0, workers, step=step, smooth=k)
        b = d[d.vi == 0].set_index(["sym", "t_ms"])
        rows = []
        for i, r in enumerate(rules):
            v = d[d.vi == i].set_index(["sym", "t_ms"])
            n = v[v.case == 1]
            g = PS.gate(b.join(v, lsuffix="_b", rsuffix="_c", how="inner").query("frac_b > 0").reset_index())
            days = ((v.out_ms - v.in_ms)[v.frac > 0] / ST.DAY).mean()
            rows.append({"variante": r.name, "disparo→llenado": (n.fill - n.fire).median(), "salidas ≥ 0 %": (n.price >= 0).mean() * 100, "precio": n.price.mean(),
                         "neto": v[v.frac > 0].net.mean(), "Δ op": g["d"], "IC": f"[{g['lo']:+.3f}, {g['hi']:+.3f}]", "trim.": f"{g['wins']}/{g['total']}",
                         "días": days, "neto por 30 d de cupo": v[v.frac > 0].net.mean() / days * 30})
        print(f"\nSuavización {k} min (1 de cada {step} entradas)\n" + ST.md(pd.DataFrame(rows), 3))


def real_cases():
    """Qué habría hecho cada regla en los cierres reales con espera: velas 1m desde que se pidió el cierre, a precios de entrada reales."""
    import exit_target_calib as K
    db = pd.read_pickle(K.DB)
    pos = db["positions"].set_index("id")
    jobs = {j["id"]: j for j in db["jobs"].to_dict("records")}
    waits, rows = {}, []
    for w in K.sell_waits(db):
        z = waits.setdefault(w["pos"], {**w, "fill_job": None})
        if w["fill"] is not None:
            z["fill_job"] = w["id"]
    funding, cost = E.funding_table({w["sym"] for w in waits.values()}), E.cost_table()
    for p, w in waits.items():
        e = pos.loc[p]
        se, pe = e.spot_entry_price, e.entry_price
        t1 = pd.Timestamp(w["t0"], unit="s")
        d = E.load(w["sym"], sorted({str((t1 + pd.Timedelta(days=q)).to_period("M")) for q in (-4, 0, 14)}))
        if d is None or not se or not pe:
            continue
        S = E.Sym(w["sym"], d, funding[w["sym"]], cost(w["sym"]))
        fr = pd.read_csv(E.OUT_CSV, usecols=["symbol", "rate", "funding_ts"]).query("symbol == @w['sym']").sort_values("funding_ts")
        C = Ctx(S, fr.rate.to_numpy() * 100)
        a = int(np.searchsorted(S.ts, w["t0"] * 1000))
        row = {"token": w["sym"], "b0 %": (pe / se - 1) * 100}
        ex = (jobs[w["fill_job"]]["result_json"] or {}).get("exec") if w["fill_job"] else None
        if ex and ex.get("spot_exit") and ex.get("perp_exit"):
            row["real %"] = float(R.price_result(se, pe, ex["spot_exit"], ex["perp_exit"]))
            row["real h"] = (jobs[w["fill_job"]]["updated_at"].timestamp() - w["t0"]) / 3600
        for rule in (RULES[2], RULES[3]):
            hit = E._first(_ok(C, rule, slice(a, S.n - 20), a, se, pe, 0.0, 1.0, PS.GAS_USD * 8 / USD * 100)) if a < S.n - 20 else -1
            j = S.price_bar(a + hit + 1) if hit >= 0 else None
            key = rule.name.split()[0]
            row[key + " %"] = float(R.price_result(se, pe, S.sc[j] * (1 - C.c / 100), S.pc[j])) if j else np.nan
            row[key + " h"] = hit / 60 if j else np.nan
        rows.append(row)
    print("\nCierres reales con espera (una venta por posición)\n" + ST.md(pd.DataFrame(rows), 2))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--loss", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--extra", action="store_true", help="sensibilidad a la suavización y cierres reales")
    ap.add_argument("--workers", type=int, default=5)
    a = ap.parse_args()
    if a.extra:
        real_cases()
        return sensitivity(a.workers)
    if a.loss:
        return measure_loss(a.workers)
    if a.run:
        cal, loss = (json.loads(p.read_text(encoding="utf-8")) for p in (CALIB, LOSS))
        df = run(RULES, (None, 0.30), cal["bias"], loss["loss"], a.workers)
        df.to_pickle(OPS)
        return print(f"→ {OPS}: {len(df):,} filas")
    report(a.workers)


if __name__ == "__main__":
    main()
