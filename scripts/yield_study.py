"""Estudio Yield: cartera de LP cubiertos con liquidez histórica real — LOCAL, read-only.

  python -u scripts/yield_study.py            # base, variantes, puerta y escala
  python -u scripts/yield_study.py --base     # solo la base

Pre-registro: `reports/prereg_yield_20261231.md`. Datos: `scripts/yield_dataset.py`. Decisiones: `yieldfarm/policy.py`.
"""
import argparse
import collections
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from yieldfarm import policy as pol          # noqa: E402
from yieldfarm.edge import Range             # noqa: E402

OUT = ROOT / "cache" / os.environ.get("YIELD_OUT", "yield")
DAYS = int(os.environ.get("YIELD_DAYS", "150"))
HOUR, DAY = 3600, 86400
WARM = 14
SWAP = {"METAx": .0028, "QQQx": .0017, "MSFTx": .0013, "GOOGLx": .0011, "ANT": .0005, "NVDAx": .0005, "SPYx": .0005, "TSLAx": .0005,
        "SPCXx": .0005, "TTWO": .0005}
SWAP_DEF = .0015
BASE = pol.Policy()
COST = os.environ.get("YIELD_COST", "prereg")


def _ffill(a, limit=None):
    out, last, age = a.copy(), np.nan, 0
    for i, v in enumerate(a):
        if not np.isnan(v):
            last, age = v, 0
        else:
            age += 1
            out[i] = last if limit is None or age <= limit else np.nan
    return out


def _swap(p):
    """Costo por lado: el del pre-registro o, con `YIELD_COST=real`, el cotizado en Jupiter (sin cotización = no operable)."""
    if COST != "real" or p["kind"] != "tradfi":
        return SWAP.get(p["sym"], SWAP_DEF)
    c = json.loads((OUT / "swapcost.json").read_text()).get(p["mint"], [0, None])[1]
    return 1.0 if c is None else max(c, .0001)


def load_pool(p, t0, nd):
    """Series horarias y diarias alineadas a `t0` (UTC). None si faltan datos."""
    f = {k: OUT / k / f"{p['id'] if k != 'perp' else p['perp']}.json" for k in ("vol", "liq", "perp")}
    if not all(x.exists() for x in f.values()):
        return None
    vol, liq, perp = (json.loads(f[k].read_text()) for k in ("vol", "liq", "perp"))
    nh = nd * 24
    px, v, pp, fu, pv = np.full(nh, np.nan), np.zeros(nh), np.full(nh, np.nan), np.zeros(nh), np.zeros(nh)
    for t, c, q in vol:
        i = (t - t0) // HOUR
        if 0 <= i < nh:
            px[i], v[i] = c, q
    for t, c, q in perp["k"]:
        i = (t - t0) // HOUR
        if 0 <= i < nh:
            pp[i], pv[i] = c, q
    for t, r in perp["funding"]:
        i = (t - t0) // HOUR
        if 0 <= i < nh:
            fu[i] += r
    pp = _ffill(pp, 6)
    D, ev = np.full(nd, np.nan), []
    for d, e in liq.items():
        i = (int(d) - t0) // DAY
        if 0 <= i < nd and e:
            D[i] = np.median([z[1] for z in e])
            ev += [z[3] / p["fee"] for z in e if z[3]]
    mult = float(np.clip(np.median(ev), .5, 10)) if p.get("dyn") and ev else 1.0
    gap = px / pp
    ref = np.full(nd, np.nan)                                   # multiplicador del token (dividendos), solo con días previos
    for d in range(nd):
        g = gap[max(0, d - WARM) * 24:max(24, d * 24)]
        ref[d] = np.nanmedian(g) if (~np.isnan(g)).any() else np.nan
    gap = gap / np.repeat(ref, 24) - 1
    bad = np.abs(gap) > .05                                      # mechas de una operación suelta
    px[bad] = np.nan
    gap[bad] = np.nan
    px = _ffill(px, 72)
    prem = px / pp / np.repeat(ref, 24) - 1                      # sobreprecio del pool en la hora, frente a la mediana previa
    fee_h = v * p["fee"] * p["lp"] * mult
    r = np.diff(np.log(pp), prepend=np.nan)
    rd, fd = r.reshape(nd, 24), fee_h.reshape(nd, 24)
    var = np.where(np.isnan(rd).sum(1) <= 2, np.nansum(rd ** 2, 1), np.nan)
    up = np.full(nh, np.nan)
    up[24:] = pp[24:] / pp[:-24] - 1
    return dict(p, prem=prem, px=px, pp=pp, fu=fu, fee_h=fee_h, D=D, Df=_ffill(D, 3), var=var, fee_d=fd.sum(1), up_d=np.nanmax(np.where(np.isnan(up), -1, up).reshape(nd, 24), 1),
                fund_d=fu.reshape(nd, 24).sum(1), pv_d=pv.reshape(nd, 24).sum(1), swap=_swap(p), gap_d=_ffill(gap, 24).reshape(nd, 24)[:, -1], wicks=int(bad.sum()))


def signals(s, nd):
    """Por día `d`, con datos hasta el cierre de `d−1`: margen 14 d, σ, peor subida 24 h, funding anual, densidad, separación."""
    out = np.full((nd, 9), np.nan)                              # 6 margen sin picos, 7 margen 3 d, 8 margen 7 d
    for d in range(WARM, nd):
        a = slice(d - WARM, d)
        ok = ~np.isnan(s["Df"][a]) & ~np.isnan(s["var"][a])
        if ok.sum() < WARM or np.isnan(s["Df"][d - 1]):
            continue
        lvr = (s["Df"][a] * s["var"][a] / 2).sum()
        out[d] = (s["fee_d"][a].sum() / lvr if lvr > 0 else np.nan, math.sqrt(s["var"][a].mean()), s["up_d"][max(0, d - 60):d].max(),
                  s["fund_d"][a].mean() * 365, s["Df"][d - 1], s["gap_d"][d - 1]) + (np.nan,) * 3
        if lvr > 0:
            f = s["fee_d"][a]
            out[d, 6] = min(f.sum(), np.minimum(f, 2 * np.median(f)).sum()) / lvr
            for c, k in ((7, 3), (8, 7)):
                b = slice(d - k, d)
                q = (s["Df"][b] * s["var"][b] / 2).sum()
                out[d, c] = s["fee_d"][b].sum() / q if q > 0 else np.nan
    return out


def run(S, sig, P, capital, start_day, nd, rival=1.0, score=None, held=None, score_exit=False):
    """Una trayectoria horaria. → (equity por hora desde `start_day`, ganancia sobre el piso por activo, estadísticas)."""
    n0, nh = start_day * 24, nd * 24
    cash, pos, cool = capital, {}, {}
    eq, by, st = np.zeros(nh - n0), collections.defaultdict(float), collections.Counter()
    fl = P.floor / 8760
    col = 6 if P.robust else 0
    mkt = [np.nanmedian(z) if (z := [g[d, 8] for g in sig if pol.eligible(g[d, 4], g[d, 5], P)]) else 0 for d in range(nd)] if P.market_floor else None

    def est(i, d, size):
        g, s = sig[i][d], S[i]
        m = pol.expected_margin(g[col] / rival, P) if score is None else score[i][d]
        return pol.net_apr(m, g[4] * rival, g[1], g[3], s["swap"], size, g[2], P)

    for h in range(n0, nh):
        d, hod = h // 24, h % 24
        wd = ((h * HOUR + T0) // DAY + 3) % 7                    # 0 = lunes
        if P.rotate and hod == 0:
            turn = _rotate(S, sig, pos, cool, P, h, d, est, col)
        else:
            turn = {}
        off = P.weekend_flat and (wd == 5 or (wd == 6) or (wd == 4 and hod >= 21))
        cash *= 1 + fl
        for i in list(pos):
            s, q = S[i], pos[i]
            px, pp = s["px"][h], s["pp"][h]
            x = math.log(px / q["px0"])
            q["pnl"] += -q["short"] * (pp - q["pp"]) / q["pp0"] + q["short"] * q["pp"] / q["pp0"] * s["fu"][h]
            q["pp"] = pp
            own = q["r"].density(q["x"]) * q["size"]             # comisión con la densidad del tramo de partida
            # con varias lecturas en el día (`Dk`), promedio de la parte propia en cada una
            fee = s["fee_h"][h] * _share(own, s.get("Dk", {}).get(d) or (_near(s["Dt"], d) if SMOOTH else (s["Dt"][d],)), rival) if own else 0
            if held is not None:
                held.add((s["id"], d))
            q["fee"] += fee
            q["x"] = x
            val = q["r"].value(x) * q["size"]
            m = pol.expected_margin(sig[i][d, 0] / rival, P) if not math.isnan(sig[i][d, 0]) else 0
            if score_exit and not math.isnan(score[i][d]):
                m = score[i][d]                                  # ya viene diluido por quien llama
            why = pol.exit_reason(x, q["w"], m, P) or ("fast" if sig[i][d, 7] / rival < P.fast_exit else None) or ("rotate" if i in turn else None) or ("weekend" if off else None) or ("end" if h == nh - 1 else None)
            tgt = pol.hedge_target(q["r"].token(x), q["r"].token(0), P) * q["size"]
            if why:
                tok = q["r"].token(x) * q["size"] * math.exp(x)
                cost = tok * s["swap"] + q["short"] * pp / q["pp0"] * P.perp_cost + P.gas * P.tx_cycle / 2
                out = val + q["pnl"] + q["fee"] - cost - q["size"]
                cash += q["cap"] + out
                by[s["perp"]] += out - q["cap"] * fl * (h - q["h"])
                st[why] += 1
                st["fees"] += q["fee"]
                st["hold_h"] += h - q["h"]
                cool[i] = h + (P.cooldown_h if why == "lower" else 0)
                del pos[i]
            elif pol.needs_rehedge(tgt, q["short"], pp / q["pp0"], val, P):
                c = abs(tgt - q["short"]) * pp / q["pp0"] * P.perp_cost
                q["pnl"] -= c
                q["short"] = tgt
                st["rehedge"] += 1
        equity = cash + sum(q["cap"] + _mtm(q) for q in pos.values())
        if len(pos) < P.slots and not off and h < nh - 24 and not (mkt and mkt[d] / rival < P.market_floor):
            busy = {S[i]["perp"] for i in pos}
            best = []
            for i, s in enumerate(S):
                g = sig[i][d]
                if s["perp"] in busy or cool.get(i, 0) > h or math.isnan(g[0]) or math.isnan(s["px"][h]) or math.isnan(s["pp"][h]):
                    continue
                if not pol.eligible(g[4], g[5], P) or s["swap"] > P.max_swap or math.isnan(g[col]) or (P.max_premium < 1 and not s["prem"][h] <= P.max_premium):
                    continue
                if g[7] / rival < P.fast_exit:
                    continue
                size = equity * P.slot_frac / pol.capital_ratio(pol.leverage(pol.width(g[1], P), g[2], P), P)
                m = pol.expected_margin(g[col] / rival, P) if score is None else score[i][d]
                if math.isnan(m):
                    continue
                e = pol.net_apr(m, g[4] * rival, g[1], g[3], s["swap"], size, g[2], P)
                if pol.should_enter(e, P):
                    best.append((e["net"], i, e, size))
            for _, i, e, size in sorted(best, key=lambda z: -z[0]):
                if len(pos) >= P.slots or S[i]["perp"] in busy:
                    continue
                cap = size * pol.capital_ratio(e["lev"], P)
                if cap > cash:
                    continue
                s, r = S[i], Range(round(e["width"], 4), P.shape)
                sh = pol.hedge_target(r.token(0), r.token(0), P) * size
                pos[i] = dict(r=r, w=e["width"], size=size, cap=cap, px0=s["px"][h], pp0=s["pp"][h], pp=s["pp"][h], short=sh, x=0.0, fee=0.0, h=h,
                              pnl=-r.token(0) * size * s["swap"] - sh * P.perp_cost - P.gas * P.tx_cycle / 2)
                cash -= cap
                busy.add(s["perp"])
                st["open"] += 1
                st["lev"] += e["lev"]
        st["slot_h"] += len(pos)
        eq[h - n0] = cash + sum(q["cap"] + _mtm(q) for q in pos.values())
    return eq, dict(by), dict(st)


def _rotate(S, sig, pos, cool, P, h, d, est, col):
    """Posiciones (≥ 24 h) que conviene cambiar hoy por otro pool que ya cumple la entrada; cada candidato sirve para una."""
    cand, out, busy = [], {}, {S[i]["perp"] for i in pos}
    for i, s in enumerate(S):
        g = sig[i][d]
        if s["perp"] in busy or cool.get(i, 0) > h or math.isnan(g[0]) or math.isnan(g[col]) or not pol.eligible(g[4], g[5], P) or s["swap"] > P.max_swap \
                or g[7] < P.fast_exit or (P.max_premium < 1 and not s["prem"][h] <= P.max_premium):
            continue
        e = est(i, d, 1500)
        if pol.should_enter(e, P):
            cand.append((e["net"], i))
    cand.sort(reverse=True)
    held = sorted((est(i, d, q["size"])["net"] if not math.isnan(sig[i][d][col]) else -1.0, i) for i, q in pos.items() if h - q["h"] >= 24)
    for (nh_, i), (nn, j) in zip(held, cand):
        if pol.should_rotate(nh_, nn, S[i]["swap"], S[j]["swap"], P):
            out[i] = j
    return out


def _share(own, Ds, rival):
    return sum(own / (D * rival + own) for D in Ds) / len(Ds)


def _near(Dt, d):
    """Lecturas del día, el anterior y el siguiente (solo para cobrar, no para decidir)."""
    v = [x for x in Dt[max(0, d - 1):d + 2] if x < np.inf]
    return v if v and Dt[d] < np.inf else (Dt[d],)


def _mtm(q):
    return q["r"].value(q["x"]) * q["size"] - q["size"] + q["pnl"] + q["fee"]


T0 = 0
SMOOTH = os.environ.get("YIELD_SMOOTH", "0") == "1"
INTRA = os.environ.get("YIELD_INTRA", "1") == "1"      # usar las lecturas intradía de los días en posición


def prepare(kind="tradfi"):
    global T0
    meta = json.loads((OUT / "pools.json").read_text())
    d_end = meta["asof"] // DAY * DAY
    nd = DAYS
    T0 = d_end - nd * DAY
    S = [s for s in (load_pool(p, T0, nd) for p in meta["pools"] if p["kind"] == kind) if s is not None and (~np.isnan(s["D"])).sum() >= WARM]
    intra = json.loads((OUT / "liq_intra.json").read_text()) if INTRA and (OUT / "liq_intra.json").exists() else {}
    for s in S:
        s["Dk"] = {}
        for d in range(nd):
            e = intra.get(f"{s['id']}|{T0 + d * DAY}")
            if e:
                s["Dk"][d] = [z[1] for z in e]
        s["Dt"] = _ffill(_ffill(s["D"], 3)[::-1], 3)[::-1]        # densidad REAL del día: solo para lo que se cobra, no para decidir
        s["Dt"] = np.where(np.isnan(s["Dt"]), np.inf, s["Dt"])
    return S, [signals(s, nd) for s in S], nd


def _one(a):
    kind, P, capital, start, rival = a
    S, sig, nd = _CACHE.get(kind) or _CACHE.setdefault(kind, prepare(kind))
    return run(S, sig, P, capital, start, nd, rival)


_CACHE = {}


def _held(a):
    kind, P, capital, start, rival = a
    S, sig, nd = _CACHE.get(kind) or _CACHE.setdefault(kind, prepare(kind))
    h = set()
    run(S, sig, P, capital, start, nd, rival, held=h)
    fee = {s["id"]: s["fee_h"] for s in S}
    return [(i, T0 + d * DAY, [float(x) for x in fee[i][d * 24:d * 24 + 24]]) for i, d in h]


def boot(w, floor, n=4000, seed=7):
    rng = np.random.default_rng(seed)
    m = w[rng.integers(0, len(w), (n, len(w)))].mean(1) * 52
    return np.percentile(m, 5), np.percentile(m, 95)


def summarize(rs, capital):
    n = min(len(r[0]) for r in rs)
    e = np.mean([r[0][-n:] / r[0][-n] for r in rs], 0)
    w = e[168::168] / e[:-168:168][: len(e[168::168])] - 1
    by, st = collections.Counter(), collections.Counter()
    for r in rs:
        by.update(r[1])
        st.update(r[2])
    pos = sum(v for v in by.values())
    top = max(by.items(), key=lambda z: z[1]) if by else ("-", 0)
    lo, hi = boot(w, 0)
    k = len(rs)
    return dict(apr=(e[-1] - 1) * 8760 / n, lo=lo, hi=hi, worst=w.min(), dd=float((e / np.maximum.accumulate(e) - 1).min()), weeks_neg=int((w < 0).sum()),
                weeks=len(w), top=top[0], top_share=top[1] / pos if pos > 0 else float("nan"), use=st["slot_h"] / k / n / 3, opens=st["open"] / k,
                hold=st["hold_h"] / max(1, st["open"]), exits={x: round(st[x] / k, 1) for x in ("lower", "upper", "margin", "fast", "rotate", "weekend", "end") if st[x]},
                by={a: round(v / k / capital, 4) for a, v in by.most_common()}, weekly=[round(float(x), 5) for x in w], lev=st["lev"] / max(1, st["open"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", action="store_true")
    ap.add_argument("--held", action="store_true", help="escribe los pool-día en posición (insumo de yield_dataset --step intra)")
    a = ap.parse_args()
    cases = {"base": ("tradfi", BASE, 5000, 1.0)}
    if not a.base:
        cases |= {
            "V1 medio short": ("tradfi", replace(BASE, hedge="half"), 5000, 1.0),
            "V2 solo vigilante": ("tradfi", replace(BASE, hedge="none", guard=.9), 5000, 1.0),
            "V3 short fijo": ("tradfi", replace(BASE, hedge="static"), 5000, 1.0),
            "V4 ancho 0,75": ("tradfi", replace(BASE, width_k=.75), 5000, 1.0),
            "V5 ancho 1,5": ("tradfi", replace(BASE, width_k=1.5), 5000, 1.0),
            "V6 Curve": ("tradfi", replace(BASE, shape="curve"), 5000, 1.0),
            "V7 Bid-Ask": ("tradfi", replace(BASE, shape="bidask"), 5000, 1.0),
            "V8 sin fin de semana": ("tradfi", replace(BASE, weekend_flat=True), 5000, 1.0),
            "V9 cripto": ("crypto", BASE, 5000, 1.0),
            "rival +50 %": ("tradfi", BASE, 5000, 1.5),
            "25.000 USD": ("tradfi", BASE, 25_000, 1.0),
            "100.000 USD": ("tradfi", BASE, 100_000, 1.0),
        }
    t = time.time()
    if a.held:
        jobs = [(k, P, c, WARM + o, rv) for n, (k, P, c, rv) in cases.items() for o in range(7) if n in ("base", "rival +50 %", "25.000 USD", "100.000 USD")]
        with ProcessPoolExecutor(6) as ex:
            H = {f"{i}|{d}": f for r in ex.map(_held, jobs) for i, d, f in r}
        f = OUT / "held.json"                                    # se acumula: cada costo y tamaño entra en pools distintos
        H = (json.loads(f.read_text()) if f.exists() else {}) | H
        f.write_text(json.dumps(H))
        print("pool-día en posición", len(H))
        return
    jobs = [(n, (k, P, c, WARM + o, rv)) for n, (k, P, c, rv) in cases.items() for o in range(7)]
    with ProcessPoolExecutor(6) as ex:
        res = list(ex.map(_one, [j for _, j in jobs]))
    out = {n: summarize([r for (m, _), r in zip(jobs, res) if m == n], cases[n][2]) for n in cases}
    S, sig, nd = prepare()
    elig = np.array([[pol.eligible(g[4], g[5], BASE) if not math.isnan(g[0]) else False for g in q] for q in sig])
    m = np.array([[g[0] for g in q] for q in sig])
    out["_datos"] = dict(pools=len(S), elegibles_dia=float(elig[:, WARM:].sum(0).mean()), margen_mediano=float(np.nanmedian(m[elig])),
                         sobre_1=float((m[elig] > 1).mean()), sobre_15=float((m[elig] > 1.5).mean()), mechas=int(sum(s["wicks"] for s in S)))
    (OUT / f"study_{COST}.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    print("datos", out["_datos"])
    print(f"{'caso':22s} anual   IC90          peor sem  caída   sem<0  uso   abre  horas  mayor activo")
    for n, r in out.items():
        if n[0] != "_":
            print(f"{n:22s} {r['apr']*100:5.1f}% [{r['lo']*100:5.1f},{r['hi']*100:5.1f}] {r['worst']*100:6.2f}% {r['dd']*100:6.2f}% {r['weeks_neg']:2d}/{r['weeks']:2d} "
                  f"{r['use']*100:4.0f}% {r['opens']:5.1f} {r['hold']:5.0f}  {r['top']} {r['top_share']*100:.0f}%")
    b = out["base"]
    print("base por activo", b["by"], "salidas", b["exits"], "lev", round(b["lev"], 1))
    if "rival +50 %" in out:
        g = {"1 rendimiento": b["apr"] >= BASE.floor + BASE.premium, "2 IC": b["lo"] > BASE.floor, "3 riesgo": b["worst"] >= -.02 and b["dd"] >= -.05,
             "4 concentración": b["top_share"] <= .5, "5 rival": out["rival +50 %"]["apr"] > BASE.floor}
        print("PUERTA", g, "->", "PASA" if all(g.values()) else "NO PASA", "| objetivo 20 %:", b["apr"] >= .2)
    print(f"{time.time()-t:.0f} s")


if __name__ == "__main__":
    main()
