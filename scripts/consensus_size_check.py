#!/usr/bin/env python3
"""¿El sizing por consenso (1,25× / 1× / 0,75×) elige mejor o solo apuesta más? — LOCAL, descriptivo.

Correlación y retorno por operación en el motor corregido (cache/exit_ops.pkl) y en lo mostrado en vivo.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import _study as ST  # noqa: E402
import consensus_study as C  # noqa: E402
import exit_study as X  # noqa: E402

mult = lambda s: np.where(s >= 6, 1.25, np.where(s <= 5, 0.75, 1.0))  # noqa: E731


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    c = pd.read_pickle(ROOT / "cache" / "consensus_oos.pkl")
    c = c[c.alpha == 1][["symbol", "funding_ts", "cons_v1"]].rename(columns={"symbol": "sym", "funding_ts": "t_ms"})
    ops, _ = X.load()
    w = ops[X.B0].sort_values("t_ms")
    w["net"] = w.net0 * (1 - X.P_ADL * w.adl) + w.net1 * X.P_ADL * w.adl          # valor esperado con ADL a p real
    w = pd.merge_asof(w, c.sort_values("t_ms"), on="t_ms", by="sym", direction="nearest", tolerance=60_000).dropna(subset=["cons_v1"])
    rows = []
    for lab, d in (("todas", w), ("con castigo > 0", w[w.p_prod > X.PENALTY * w.P])):
        m = mult(d.cons_v1)
        day = d.t_ms // ST.WEEK
        # una fila por token y semana: las horas repetidas no son operaciones distintas
        g = d.assign(m=m).groupby(["sym", day]).agg(net=("net", "mean"), m=("m", "mean"), cons=("cons_v1", "mean")).reset_index()
        rng, wk = np.random.default_rng(7), g.t_ms.unique()
        by = {k: v for k, v in g.groupby("t_ms")}
        edge = lambda v: (v.net * v.m).sum() / v.m.sum() - v.net.mean()  # noqa: E731
        bs = [edge(pd.concat([by[k] for k in rng.choice(wk, len(wk))])) for _ in range(1000)]
        rows.append({"muestra": lab, "token-semanas": len(g), "neto medio %": g.net.mean(), "multiplicador medio": g.m.mean(),
                     "ventaja a igual capital (pp/op)": edge(g), "IC lo": np.percentile(bs, 2.5), "IC hi": np.percentile(bs, 97.5),
                     "≤5": g.net[g.cons <= 5].mean(), "5–6": g.net[(g.cons > 5) & (g.cons < 6)].mean(), "≥6": g.net[g.cons >= 6].mean()})
    L = ["# Sizing por consenso: ¿elige mejor o apuesta más?", "",
         "Descriptivo, no decide. Neto esperado por operación Alpha en el motor corregido (ADL p = 0,22), una fila por token y semana.",
         "Los cortes del consenso v1 se fijaron con parte de estos datos, así que la ventaja es optimista.", "",
         ST.md(pd.DataFrame(rows).round(3))]
    (ROOT / "reports" / "consensus_size_20261228.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
