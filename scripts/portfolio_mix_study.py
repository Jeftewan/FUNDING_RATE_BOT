#!/usr/bin/env python3
"""§5 · Mezcla de estrategias por rango de capital, con las series que dejaron los estudios (no hay gate: mide el objetivo).

    python scripts/portfolio_mix_study.py --passed trend,equity     # → reports/portfolio_mix_study_YYYYMMDD.md
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import _study as ST  # noqa: E402

TIERS = [("≤ 10 k", 10_000, (0.60, 0.20, 0.20)), ("10–50 k", 50_000, (0.40, 0.40, 0.20)), ("≥ 100 k", 100_000, (0.20, 0.60, 0.20))]
SLOTS, MAX_IMPACT = 5, 0.5                      # % por pierna


def alpha_capacity() -> float:
    """Nocional por cupo con impacto ≤ 0,5 % en el token Alpha mediano (pendiente medida entre 400 y 4.200 USD)."""
    c = pd.read_csv(ROOT / "cache" / "binance" / "alpha_cost.csv")
    return float(MAX_IMPACT / c.slope_pct_per_usd.median())


def load():
    # motor corregido (scripts/exit_study.py): rebalanceo y ADL con probabilidad 0,22; estrés = 0,45
    a = pd.read_pickle(ROOT / "cache" / "exit_results.pkl")
    day = lambda p: pd.concat([x["daily"] for x in a[("base", p, False, False)]]).groupby(level=0).sum() / 100  # noqa: E731
    out = {"alpha": day(0.22), "alpha×2": day(0.45)}
    for k, f in (("equity", "equity_carry_daily.pkl"), ("trend", "trend_daily.pkl"), ("inverso", "reverse_limited_daily.pkl")):
        p = ROOT / "cache" / f
        if p.exists():
            x = pd.read_pickle(p)
            # la mejor variante de cada estudio (acciones en %, a fracción)
            out[k] = {"equity": lambda: x[("V2", 2, "0,10 %")] / 100, "trend": lambda: x[("G−ADX", "1d", "L/C")]}.get(k, lambda: x)()
    return out


def stats(x: pd.Series):
    eq = (1 + x).cumprod()
    m = x.groupby(pd.to_datetime(x.index * ST.DAY, unit="ms").to_period("M")).sum() * 100
    return [x.mean() * 3000, m.quantile(0.1), ((eq.cummax() - eq) / eq.cummax()).max() * 100]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--passed", default="")
    ok = set(filter(None, ap.parse_args().passed.split(",")))
    s = load()
    lo = max(x.index.min() for k, x in s.items() if k in ok or k.startswith("alpha"))
    hi = min(x.index.max() for k, x in s.items() if k in ok or k.startswith("alpha"))
    s = {k: x.reindex(range(lo, hi + 1), fill_value=0.0) for k, x in s.items()}
    cap = alpha_capacity()
    rows, info = [], []
    for name, usd, (wa, we, wt) in TIERS:
        k = min(1.0, cap * 2 * SLOTS / (usd * wa))                        # parte del tramo Alpha que cabe
        for al in ("alpha", "alpha×2"):
            mix = s[al] * wa * k
            mix = mix + (s["equity"] * we if "equity" in ok else 0) + (s["trend"] * wt if "trend" in ok else 0)
            rows.append([name, "estrés: ADL ×2" if al != "alpha" else "normal", f"{k * 100:.0f} %", *stats(mix)])
            q = mix[mix.index >= ST.Q0 // ST.DAY]
            rows[-1].append(q.mean() * 3000)
            if "inverso" in s:                                              # informativo: la caja libre en carry inverso
                free = (0 if "equity" in ok else we) + (0 if "trend" in ok else wt)
                m2 = mix + s["inverso"] * free
                info.append([name, rows[-1][1], f"{free * 100:.0f} %", *stats(m2), m2[m2.index >= ST.Q0 // ST.DAY].mean() * 3000])
    day = pd.to_datetime(range(lo, hi + 1), unit="D")
    corr = pd.DataFrame({k: v.to_numpy() for k, v in s.items() if k != "alpha×2"}, index=day).resample("W").sum().corr()
    today = datetime.now(timezone.utc)
    L = [f"# Cartera por rangos de capital — {today:%Y-%m-%d}", "",
         "Pre-registro: `reports/prereg_estrategias_20261228.md` §5. Pesos Alpha/acciones/tendencia: 60/20/20, 40/40/20 y "
         f"20/60/20. Pasaron su gate: {', '.join(sorted(ok)) or 'ninguna'}; lo que no pasó queda en caja (0 %).", "",
         f"Periodo común: {day[0]:%Y-%m-%d} → {day[-1]:%Y-%m-%d}. Nocional Alpha por cupo con impacto ≤ 0,5 %: {cap:,.0f} USD. "
         "Alpha con el motor corregido de `exit_study_20261228.md`.", "",
         ST.md(pd.DataFrame(rows, columns=["capital", "cola Alpha", "tramo Alpha usable", "%/mes", "p10 mes", "caída %", "Q %/mes"])), "",
         "## Informativo: la caja libre en carry inverso", "",
         "Solo pasó la parte histórica de su gate. Serie con interés de préstamo ≤ 0,20 %/día (aproxima la disponibilidad vista "
         "el 2026-12-28); sin límite de tamaño, así que por encima de 10 k es optimista.", "",
         ST.md(pd.DataFrame(info, columns=["capital", "cola Alpha", "en carry inverso", "%/mes", "p10 mes", "caída %", "Q %/mes"])),
         "",
         "## Correlación semanal", ST.md(corr.reset_index(names="")), ""]
    (ROOT / "reports" / f"portfolio_mix_study_{today:%Y%m%d}.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
