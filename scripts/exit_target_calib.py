#!/usr/bin/env python3
"""Calibra la salida del motor contra las esperas de cierre reales (reports/prereg_salida_favorable_20261229.md §1).

Lecturas por minuto de los jobs (`wait_reads`, cotización ejecutable) frente al basis de venta de las velas 1m.

    python -u scripts/exit_target_calib.py      # → cache/exit_target_calib.json (sesgo, suavización, llegada en 48 h)
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import _exec_engine as E  # noqa: E402

OUT = ROOT / "cache" / "exit_target_calib.json"
DB = ROOT / "cache" / "ops_review" / "db.pkl"
SMOOTH, WINDOW = (1, 5, 15), 2880
SKIP = {"BULLA"}                                 # desplome: basis de ±180 %


def wilson(k, n, z=1.96):
    p, d = k / n, 1 + z * z / n
    c, h = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def sell_waits(db):
    """Esperas de cierre con umbral 0: (símbolo, posición, inicio s, lecturas [(s, basis)], disparó, basis al disparar y al llenar)."""
    sym = db["positions"].set_index("id").symbol.to_dict()
    out = []
    for j in db["jobs"].sort_values("id").to_dict("records"):
        p, r = j["params_json"] or {}, j["result_json"] or {}
        w = p.get("wait") or {}
        if j["kind"] != "close" or w.get("theta") != 0 or w.get("force"):
            continue
        s = sym.get(int(j["position_id"] or 0))
        if not s or s in SKIP:
            continue
        reads = p.get("wait_reads") or (j["progress_json"] or {}).get("reads") or []
        fire, b1 = (p.get("fire_read") or {}).get("basis_pct"), (r.get("exec") or {}).get("exit_basis_pct")
        out.append({"id": j["id"], "sym": s, "pos": int(j["position_id"]), "t0": float(w["deadline"]) - WINDOW * 60,
                    "reads": [(q["ts"], q["basis_pct"]) for q in reads if q.get("basis_pct") is not None],
                    "fired": fire is not None, "open": j["status"] == "armed", "fire": fire,
                    "fill": None if b1 is None else -b1 / (1 + b1 / 100)})
    return out


def smooth(S, c, k):
    """Basis de venta ejecutable suavizado: mediana de las velas con precio de los últimos k min."""
    x = S.ex("sell", c)
    return x if k == 1 else pd.Series(x).rolling(k, min_periods=1).median().to_numpy()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    waits = sell_waits(pd.read_pickle(DB))
    syms = sorted({w["sym"] for w in waits})
    funding, cost = E.funding_table(syms), E.cost_table()
    months = sorted({str(pd.Timestamp(w["t0"] + d, unit="s").to_period("M")) for w in waits for d in (0, WINDOW * 60)})
    S = {}
    for s in syms:
        d = E.load(s, months) if s in funding else None
        if d is None:
            print(f"  {s}: sin velas")
            continue
        S[s] = E.Sym(s, d, funding[s], cost(s))
    waits = [w for w in waits if w["sym"] in S]
    pairs = {k: [] for k in SMOOTH}
    for w in waits:
        Z = S[w["sym"]]
        c = Z.a + Z.b * 300
        w["x"] = {k: smooth(Z, c, k) for k in SMOOTH}
        for ts, b in w["reads"]:
            i = int(np.searchsorted(Z.ts, ts * 1000, "right")) - 1
            if 0 <= i < Z.n:
                for k in SMOOTH:
                    pairs[k].append((w["id"], w["sym"], b, w["x"][k][i]))
    tab = []
    for k in SMOOTH:
        d = pd.DataFrame(pairs[k], columns=["id", "sym", "real", "eng"]).dropna()
        e = d.eng - d.real
        bias = float(e.groupby(d.id).median().median())            # cada espera pesa igual
        tab.append({"k": k, "n": len(d), "sesgo": bias, "mae": float((e - bias).abs().median()),
                    "mae_sin_corregir": float(e.abs().median()), "p90": float((e - bias).abs().quantile(0.9))})
        if k == 5:
            print((e - bias).groupby(d.sym).agg(["median", "size"]).round(3).to_string())
    print(pd.DataFrame(tab).round(3).to_string(index=False))
    best = min(tab, key=lambda r: r["mae"])
    first, hits = {}, {}
    for w in waits:                                                # primera ventana de cada posición
        if w["pos"] in first or w["open"]:
            continue
        first[w["pos"]] = w["fired"]
        i = int(np.searchsorted(S[w["sym"]].ts, w["t0"] * 1000))
        hits[w["pos"]] = {k: bool((w["x"][k][i:i + WINDOW] - r["sesgo"] >= 0).any()) for k, r in zip(SMOOTH, tab)}
    n, k = len(first), sum(first.values())
    lo, hi = wilson(k, n)
    eng = {q: float(np.mean([h[q] for h in hits.values()])) for q in SMOOTH}
    loss = [w["fill"] - w["fire"] for w in waits if w["fired"] and w["fill"] is not None]
    ok = best["mae"] <= 0.10 and lo <= eng[best["k"]] <= hi
    res = {"k": best["k"], "bias": best["sesgo"], "mae": best["mae"], "real_hit": k / n, "n_pos": n, "ci": [lo, hi], "eng_hit": eng,
           "fill_loss_real": float(np.median(loss)), "n_fill": len(loss), "ok": bool(ok)}
    OUT.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res))


if __name__ == "__main__":
    main()
