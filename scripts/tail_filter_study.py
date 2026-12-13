#!/usr/bin/env python3
"""Palancas de cola — LOCAL, read-only. Criterio pre-registrado: reports/prereg_20261213.md.

Filtra o reduce las entradas del motor (`profit_study --signals`, variante 0 = política de prod) por funding de
entrada, vol7 y rango 24 h, y prueba 8 cupos; compara la cartera (6 trayectorias) contra la base.

    python scripts/tail_filter_study.py    # → reports/tail_filter_study_YYYYMMDD.md
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import profit_study as PS  # noqa: E402

SRC = ROOT / "cache" / "profit_study_signals.pkl"
CAPS = ((5_000, 500.0), (10_000, 1000.0))
FUND_HI, VOL_P90, VOL_P80, RNG_P90, RNG_P80 = 0.0030, 15.0, 11.1, 33.2, 23.0


def rules():
    """id → (máscara de admisión, multiplicador de tamaño, cupos, no-inferioridad)."""
    one = lambda t: pd.Series(1.0, index=t.index)  # noqa: E731
    keep = lambda f: (lambda t: f(t), one)          # noqa: E731
    risky = lambda t: (t.daily >= FUND_HI) | (t.vol7 > VOL_P90) | (t.rng24 > RNG_P90)  # noqa: E731
    return {
        "B": (*keep(lambda t: t.daily.notna()), 5, False),
        "F1a funding < 0.30 %/d": (*keep(lambda t: t.daily < 0.0030), 5, True),
        "F1b funding < 0.50 %/d": (*keep(lambda t: t.daily < 0.0050), 5, True),
        "F2a vol7 ≤ 15.0": (*keep(lambda t: t.vol7 <= VOL_P90), 5, False),
        "F2b vol7 ≤ 11.1": (*keep(lambda t: t.vol7 <= VOL_P80), 5, False),
        "F3a rng24 ≤ 33.2": (*keep(lambda t: t.rng24 <= RNG_P90), 5, False),
        "F3b rng24 ≤ 23.0": (*keep(lambda t: t.rng24 <= RNG_P80), 5, False),
        "S1 0.5× si riesgo": (lambda t: t.daily.notna(), lambda t: np.where(risky(t), 0.5, 1.0), 5, False),
        "C8 8 cupos": (*keep(lambda t: t.daily.notna()), 8, False),
    }


def traj(g, cap, slots):
    t0 = g.t_ms.min()
    res = []
    for off in range(6):
        start = (pd.Timestamp(t0, unit="ms") + pd.DateOffset(months=off)).value // 1_000_000
        p = PS.portfolio(g[g.t_ms >= start], cap, slots, 1.0)
        if p:
            res.append(p)
    allm = pd.concat([r["monthly"] for r in res])
    m0 = res[0]["monthly"]
    q = pd.PeriodIndex(m0.index, freq="M").asfreq("Q")
    cnt = pd.Series(1, index=m0.index).groupby(q).size()
    quarters = m0.groupby(q).mean()[cnt.values == 3]
    return {"mean": float(np.mean([r["mean_m"] for r in res])), "p10": float(allm.quantile(0.1)),
            "util": float(np.mean([r["util"] for r in res])), "dd": max(r["dd"] for r in res),
            "trades": float(np.mean([r["trades"] for r in res])), "quarters": quarters}


def evaluate(name, r, b, p1, p1b, noninf):
    ok_mean = r["mean"] >= b["mean"] - 0.10 if noninf else r["mean"] > b["mean"]
    qb = b["quarters"].reindex(r["quarters"].index)
    q_wins = int((r["quarters"] >= qb).sum())
    checks = {"media": ok_mean, "p10": r["p10"] >= b["p10"] - 0.05, "util": r["util"] >= b["util"] - 3,
              "p1": p1 >= p1b, "trim": noninf or q_wins >= 3}
    return checks, q_wins


def main():
    df = pd.read_pickle(SRC)
    base = df[df.vi == 0].copy()
    rows, verdict = [], {}
    for cap, usd in CAPS:
        t = base[base.usd == usd]
        res = {}
        for name, (adm, mult, slots, noninf) in rules().items():
            g = t[adm(t)].copy()
            g["net"] = g.net * np.asarray(mult(g), float)
            fired = g[g.frac > 0]
            res[name] = (traj(g, cap, slots), float(np.percentile(fired.net, 1)), noninf, len(fired))
        b, p1b, _, _ = res["B"]
        for name, (r, p1, noninf, n) in res.items():
            checks, qw = evaluate(name, r, b, p1, p1b, noninf) if name != "B" else ({}, 0)
            ok = all(checks.values()) if checks else None
            verdict.setdefault(name, []).append(ok)
            rows.append({"variante": name, "capital": cap, "ops": n, "%/mes": r["mean"], "Δ vs B": r["mean"] - b["mean"],
                         "p10": r["p10"], "util %": r["util"], "DD %": r["dd"], "p1 op %": p1,
                         "trim ≥ B": f"{qw}/{len(r['quarters'])}" if name != "B" else "",
                         "falla": ",".join(k for k, v in checks.items() if not v) if checks else "",
                         "pasa": "" if ok is None else ("sí" if ok else "no")})
    tab = pd.DataFrame(rows)
    passed = [n for n, v in verdict.items() if n != "B" and all(v)]
    best = None
    if passed:
        best = max(passed, key=lambda n: tab[(tab.variante == n) & (tab.capital == 10_000)]["%/mes"].iloc[0])
    lines = []
    if best and best != "C8 8 cupos" and not best.startswith("C8"):
        adm, mult, _, _ = rules()[best]
        for cap, usd in CAPS:
            t = base[base.usd == usd]
            g = t[adm(t)].copy()
            g["net"] = g.net * np.asarray(mult(g), float)
            r = traj(g, cap, 8)
            lines.append(f"- C8+ ({best}, 8 cupos) a {cap:,}: {r['mean']:.2f} %/mes, p10 {r['p10']:.2f}, util {r['util']:.0f} %")
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    out = ROOT / "reports" / f"tail_filter_study_{today}.md"
    fmt = lambda v: f"{v:.2f}" if isinstance(v, (float, np.floating)) else str(v)  # noqa: E731
    md = ["| " + " | ".join(tab.columns) + " |", "|" + "---|" * len(tab.columns)]
    md += ["| " + " | ".join(fmt(v) for v in r) + " |" for r in tab.itertuples(index=False)]
    L = [f"# Palancas de cola — {today}", "",
         "Criterio pre-registrado: `reports/prereg_20261213.md` (commit previo). Base = `profit_study --signals` "
         "variante 0 (prod). %/mes sobre capital total, media de 6 trayectorias.", "", *md, "",
         f"**Pasan (5k y 10k):** {', '.join(passed) or 'ninguna'}. **Adoptada:** {best or 'ninguna'}.", *lines]
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {out}")
    print(tab[["variante", "capital", "%/mes", "Δ vs B", "p10", "util %", "p1 op %", "trim ≥ B", "falla", "pasa"]].round(2).to_string(index=False))
    print("pasan:", passed, "adoptada:", best, *lines, sep="\n")


if __name__ == "__main__":
    main()
