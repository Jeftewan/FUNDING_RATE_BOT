#!/usr/bin/env python3
"""Motor corregido (rebalanceo + ADL con frecuencia real), castigo ajustado, salidas forzadas y reentrada.

Pre-registro: reports/prereg_salidas_20261228.md.

    python -u scripts/exit_study.py --run        # simula cada operación con cada política → cache/exit_ops.pkl
    python -u scripts/exit_study.py              # carteras con ADL sorteado → reports/exit_study_YYYYMMDD.md
"""
import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _study as ST  # noqa: E402

OPS = ROOT / "cache" / "exit_ops.pkl"
USD, SLOTS, REPS = 1000.0, 5, 200
P_ADL, LOSS_ADL = 0.22, 40.0
PENALTY = P_ADL * LOSS_ADL * 52
# política: (vi sin ADL, vi con ADL, vi con segundo ADL)
POLICIES = {"A0+S0 (actual)": (0, 1, None), "A1 reabrir y salir": (0, 2, 3), "A1b a los 5 min": (0, 4, 5),
            "A2 reabrir y mantener": (0, 6, 7), "S1 vender todo ya": (8, 9, None), "S2 límite a 1,5 %": (10, 11, None),
            "sin rebalanceo (motor anterior)": (12, 13, None)}


def variants():
    from engine_v2 import prod_var
    n, d = prod_var(None, rebal=0.6), prod_var(0.30, rebal=0.6)
    s1 = dict(a_slices=1, a_gap=0)
    v = [n, d]
    for mode, lag in (("exit", 2), ("exit", 5), ("hold", 2)):
        v += [replace(d, adl_mode=mode, adl_lag=lag), replace(d, adl_mode=mode, adl_lag=lag, adl_again=True)]
    v += [replace(x, pol=replace(x.pol, **s1)) for x in (n, d)]
    v += [replace(x, pol=replace(x.pol, delta=0.015)) for x in (n, d)]
    return v + [prod_var(None), prod_var(0.30)]


def run(workers):
    import engine_v2 as V2
    import profit_study as PS
    PS.MONTHS = [str(m) for m in pd.period_range(V2.FIRST, V2.LAST, freq="M")]
    df = PS.run(variants(), (USD,), workers)
    df[["sym", "vi", "t_ms", "p_prod", "in_ms", "out_ms", "net", "entry", "exit", "fund", "frac", "case"]].to_pickle(OPS)
    print(f"→ {OPS}: {len(df):,} filas")


# ── Mezcla con ADL sorteado ─────────────────────────────────────────────
def wide(df, pol):
    """Una fila por entrada con los resultados sin ADL (0), con ADL (1) y con segundo ADL (2)."""
    k = ["sym", "t_ms"]
    c = ["net", "out_ms", "case", "frac", "p_prod"]
    a, b, d = POLICIES[pol]
    w = df[df.vi == a].set_index(k)[c].add_suffix("0").join(df[df.vi == b].set_index(k)[c[:3]].add_suffix("1"), how="inner")
    w = w.join(df[df.vi == (d if d is not None else b)].set_index(k)[c[:2]].add_suffix("2"), how="inner")
    w = w[w.frac0 > 0].rename(columns={"p_prod0": "p_prod"}).drop(columns="frac0")
    w["adl"] = w.case1.isin([5, 6])
    return w.reset_index()


def draw(w, ev, p, rep):
    """Resultado de cada operación en la repetición `rep`; el sorteo es por evento (token × día del ADL)."""
    u = np.random.default_rng(1000 + rep).random((ev.max() + 1, 2))
    hit = w.adl.to_numpy() & (u[ev, 0] < p)
    again = hit & (u[ev, 1] < p)
    pick = lambda c: np.where(again, w[c + "2"], np.where(hit, w[c + "1"], w[c + "0"]))  # noqa: E731
    bad = hit | w.case0.isin([2, 4]).to_numpy()                            # ADL o SL (para la veda)
    return pick("net").astype(float), pick("out_ms").astype(np.int64), hit, bad


def events(w, ref):
    """Mismo identificador de evento en todas las políticas: token y día del ADL en la política actual."""
    day = w.set_index(["sym", "t_ms"]).index.map(ref)
    return pd.factorize(w.sym + "|" + pd.Series(day).fillna(-1).astype("int64").astype(str))[0]


def portfolio(t, sym, out, net, bad, start, rule):
    """Índices y tamaños tomados. `rule`: (veda días, máx. entradas 30 d, tamaño desde la 2.ª)."""
    veto, maxn, resize = rule
    busy, hist, block, taken = [], {}, {}, []
    for i in range(int(np.searchsorted(t, start)), len(t)):
        ti, s = t[i], sym[i]
        if busy and min(b[0] for b in busy) <= ti:
            for b in busy:
                if b[0] <= ti and veto and (bad[b[2]] or net[b[2]] <= -4):
                    block[b[1]] = b[0] + veto * ST.DAY
            busy = [b for b in busy if b[0] > ti]
        if len(busy) >= SLOTS or block.get(s, 0) > ti or any(b[1] == s for b in busy):
            continue
        n = sum(1 for x in hist.get(s, ()) if ti - x < 30 * ST.DAY)
        if maxn and n >= maxn:
            continue
        busy.append((out[i], s, i))
        hist.setdefault(s, []).append(ti)
        taken.append((i, resize if n and resize else 1.0))
    return taken


def simulate(w, ref, p=P_ADL, penalty=False, rule=(0, 0, 0), t0=None, t1=None, reps=REPS):
    """Cartera promedio de `reps` sorteos y arranques. `w` trae la columna P si hay castigo."""
    w = w[(w.t_ms >= t0) & (w.t_ms < t1)].copy()
    w["score"] = w.p_prod - (PENALTY * w.P if penalty else 0.0)
    w = w[w.score > 0].sort_values(["t_ms", "score"], ascending=[True, False]).reset_index(drop=True)
    ev = events(w, ref)
    t, sym = w.t_ms.to_numpy(np.int64), w.sym.to_numpy()
    end = int(max(w[["out_ms0", "out_ms1", "out_ms2"]].max().max(), t1))
    days = np.arange(t0 // ST.DAY, end // ST.DAY + 1)
    tot, ops, adl, n = np.zeros(len(days)), [], 0, 0
    dds, months = [], []
    for k in range(reps):
        net, out, hit, bad = draw(w, ev, p, k)
        tk = portfolio(t, sym, out, net, bad, t0 + (k % 28) * ST.DAY, rule)
        i = np.array([x[0] for x in tk], int)
        z = np.array([x[1] for x in tk], float)
        x = np.zeros(len(days))
        np.add.at(x, out[i] // ST.DAY - days[0], net[i] * z / SLOTS / 2)
        eq = 100 + x.cumsum()
        dds.append(((np.maximum.accumulate(eq) - eq) / np.maximum.accumulate(eq)).max() * 100)
        months.append(x.sum() / (len(days) - (k % 28)) * 30)
        tot += x / reps
        ops.append(net[i] * z)
        adl, n = adl + hit[i].sum(), n + len(i)
    o = np.sort(np.concatenate(ops)) if ops else np.array([0.0])
    s = pd.Series(tot, index=days)
    return {"daily": s, "weekly": s.groupby(s.index // 7).sum(), "month": float(np.mean(months)), "p10": np.percentile(months, 10),
            "dd": float(np.mean(dds)), "es1": float(o[: max(1, len(o) // 100)].mean()), "ops": n / reps, "adl": adl / max(n, 1) * 100,
            "sum1": o[: max(1, len(o) // 100)].sum(), "n1": max(1, len(o) // 100), "all": o}


def pooled_es1(*r):
    o = np.sort(np.concatenate([x["all"] for x in r]))
    return float(o[: max(1, len(o) // 100)].mean())


# ── Informe ─────────────────────────────────────────────────────────────
_W = {}


def _init(ops, ref):
    _W["w"], _W["ref"] = ops, ref


def _job(a):
    """(clave, política, p, castigo, regla, sin BULLA) → resultados en C y Q."""
    key, pol, p, pen, rule, drop = a
    w = _W["w"][pol]
    w = w[w.sym != "BULLA"] if drop else w
    end = int(w.t_ms.max()) + 1
    return key, [simulate(w, _W["ref"], p, pen, rule, a_, b_) for a_, b_ in ((int(w.t_ms.min()), ST.Q0), (ST.Q0, end))]


def load():
    import tail_hazard_study as TH
    df = pd.read_pickle(OPS)
    hz = TH.Hazard(pd.read_pickle(TH.PANEL))
    e = df.loc[df.vi == 0, ["sym", "t_ms"]].drop_duplicates()
    f = TH.ops_features(e)
    f["P"] = hz.predict(f.fillna({k: 0 for k in TH.FEATS}))
    base = df[(df.vi == 1) & (df.case == 5)]
    ref = pd.Series((base.out_ms // ST.DAY).to_numpy(), index=pd.MultiIndex.from_frame(base[["sym", "t_ms"]])).to_dict()
    return {k: wide(df, k).merge(f[["sym", "t_ms", "P"]], on=["sym", "t_ms"]) for k in POLICIES}, ref


RULES = {"R1 veda 7 d": (7, 0, 0), "R1 veda 14 d": (14, 0, 0), "R1 veda 30 d": (30, 0, 0), "R2 máx. 1 en 30 d": (0, 1, 0),
         "R2 máx. 2 en 30 d": (0, 2, 0), "R3 medio tamaño 2.ª": (0, 0, 0.5)}
B0, NO = "A0+S0 (actual)", (0, 0, 0)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--workers", type=int, default=9)
    a = ap.parse_args()
    if a.run:
        return run(a.workers)
    t0 = time.time()
    ops, ref = load()
    jobs = [(("base", p, pen, d), B0, p, pen, NO, d) for p in (0.0, 0.10, 0.22, 0.45, 1.0) for pen in (False, True)
            for d in (False, True) if p == 0.22 or not d]
    jobs += [(("viejo",), "sin rebalanceo (motor anterior)", 1.0, False, NO, False)]
    jobs += [(("exit", k, pen, d), k, P_ADL, pen, NO, d) for k in list(POLICIES)[1:6] for pen in (False, True) for d in (False, True)]
    jobs += [(("rule", k, pen, d), B0, P_ADL, pen, r, d) for k, r in RULES.items() for pen in (False, True) for d in (False, True)]
    with ProcessPoolExecutor(a.workers, initializer=_init, initargs=(ops, ref)) as ex:
        R = dict(ex.map(_job, jobs))
    print(f"{len(jobs)} carteras × {REPS} sorteos ({time.time() - t0:.0f}s)")
    pd.to_pickle(R, ROOT / "cache" / "exit_results.pkl")
    report(R, ops, ref)


def row(name, r):
    c, q = r
    return {"variante": name, "C %/mes": c["month"], "Q %/mes": q["month"], "p10 Q": q["p10"], "peor 1 %": pooled_es1(c, q),
            "caída C": c["dd"], "caída Q": q["dd"], "ops C": c["ops"], "ops Q": q["ops"], "ADL % ops": (c["adl"] * c["ops"] + q["adl"] * q["ops"])
            / max(c["ops"] + q["ops"], 1)}


def both(r):
    return pd.concat([r[0]["weekly"], r[1]["weekly"]]).groupby(level=0).sum()


def quarters_ok(a, b):
    qa, qb = (ST.quarters(pd.concat([x[0]["daily"], x[1]["daily"]]).groupby(level=0).sum()) for x in (a, b))
    j = pd.concat([qa, qb], axis=1).dropna()
    return int((j[0] >= j[1] - 1e-9).sum()), len(j)


def report(R, ops, ref):
    b, h = R[("base", 0.22, False, False)], R[("base", 0.22, True, False)]
    cut = 1 - pooled_es1(*h) / pooled_es1(*b)
    cost = b[0]["month"] - h[0]["month"]
    on = cut >= 0.25 and cost <= 0.30
    L = [f"# Salidas forzadas, castigo ajustado y reentrada — {datetime.now(timezone.utc):%Y-%m-%d}", "",
         "Pre-registro: `reports/prereg_salidas_20261228.md`. 10.000 USD, 5 cupos, 1x, 200 sorteos de ADL y arranques.", "",
         "## 1. Motor corregido", "",
         ST.md(pd.DataFrame([row("anterior: sin rebalanceo, ADL siempre", R[("viejo",)])]
                            + [row(f"rebalanceo, ADL p = {p:g}", R[("base", p, False, False)]) for p in (1.0, 0.45, 0.22, 0.10, 0.0)])), "",
         f"## 2. Castigo ajustado (score − {PENALTY:.0f}·P)", "",
         ST.md(pd.DataFrame([row(f"{'castigo' if x else 'base'}, p = {p:g}", R[("base", p, x, False)])
                             for p in (0.10, 0.22, 0.45) for x in (False, True)]
                            + [row(f"{'castigo' if x else 'base'}, sin BULLA", R[("base", 0.22, x, True)]) for x in (False, True)])), "",
         f"Peor 1 %: {cut * 100:.1f} % menor (exige ≥ 25). Costo en C: {cost:+.2f} pp/mes (máximo 0,30). "
         f"**{'Se activa' if on else 'No se activa'}.**", ""]
    n_ev = len(set((s, d) for (s, _), d in ref.items()))
    for pen in ((True, False) if on else (False, True)):
        ref_r, ref_x = R[("base", 0.22, pen, False)], R[("base", 0.22, pen, True)]
        tag = "con castigo" if pen else "sin castigo"
        rows = [row("base", ref_r)]
        for k in list(POLICIES)[1:6]:
            r, x = R[("exit", k, pen, False)], R[("exit", k, pen, True)]
            d = ST.diff_ci(both(r), both(ref_r))
            g = [r[0]["month"] > ref_r[0]["month"], r[1]["month"] > ref_r[1]["month"],
                 x[0]["month"] >= ref_x[0]["month"] and x[1]["month"] >= ref_x[1]["month"], d[1] > 0,
                 pooled_es1(*r) >= pooled_es1(*ref_r) - 1e-9]
            rows.append({**row(k, r), "dif [IC 95 %]": f"{d[0]:+.2f} [{d[1]:+.2f}; {d[2]:+.2f}]",
                         "C/Q/sin BULLA/IC/cola": "".join("✓" if v else "✗" for v in g), "pasa": "sí" if all(g) else "no"})
        L += [f"## 3. Salidas forzadas, {tag}{'' if pen == on else ' (informativo)'}", "",
              ST.md(pd.DataFrame(rows).fillna("—")), "", f"Eventos de ADL posibles distintos (token × día): {n_ev}.", ""]
        rows = [row("base", ref_r)]
        for k in RULES:
            r, x = R[("rule", k, pen, False)], R[("rule", k, pen, True)]
            qk = quarters_ok(r, ref_r)
            g = [r[0]["month"] >= ref_r[0]["month"], r[1]["month"] >= ref_r[1]["month"],
                 pooled_es1(*r) >= 0.75 * pooled_es1(*ref_r), qk[0] >= 0.75 * qk[1],
                 x[0]["month"] >= ref_x[0]["month"] - 0.05 and x[1]["month"] >= ref_x[1]["month"] - 0.05]
            rows.append({**row(k, r), "trim": f"{qk[0]}/{qk[1]}", "C/Q/cola/trim/sin BULLA": "".join("✓" if v else "✗" for v in g),
                         "pasa": "sí" if all(g) else "no"})
        L += [f"## 4. Concentración y reentrada, {tag}{'' if pen == on else ' (informativo)'}", "",
              ST.md(pd.DataFrame(rows).fillna("—")), ""]
    path = ROOT / "reports" / f"exit_study_{datetime.now(timezone.utc):%Y%m%d}.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {path}")


if __name__ == "__main__":
    main()
