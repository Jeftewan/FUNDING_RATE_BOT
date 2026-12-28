#!/usr/bin/env python3
"""Brecha backtest → real — LOCAL, read-only.

Pregunta: ¿por qué el motor (`_exec_engine` + `profit_study`) da ~1.4 %/mes sobre el capital desplegado a 1x y la
operación real queda cerca de 0 o negativa? Descompone, en %/mes sobre el capital desplegado, funding, precio y
fees de los trades auto reales (normales vs cola) contra el mismo desglose del motor con la política de prod, y
agrega la utilización real del capital, el funding de entrada de las colas y la cobertura del universo.

Entradas (cachés, sin red):
  * cache/ops_review/db.pkl              ← python scripts/ops_review.py --fetch db
  * cache/profit_study_signals.pkl       ← python -u scripts/profit_study.py --signals (vi 0 = política de prod)

    python scripts/gap_study.py [--since 2026-10-20] [--usd 1000]   # → reports/gap_study_YYYYMMDD.md
"""
import argparse
import json
import pickle
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from portfolio.returns import LUCK_PCT  # noqa: E402 — umbral de suerte, el mismo del informe del inversor

DB = ROOT / "cache" / "ops_review" / "db.pkl"
ENGINE = ROOT / "cache" / "profit_study_signals.pkl"
TAIL_REASONS = ("protection_sl", "external")
TAIL_PCT = -2.0       # PnL de precio ≤ −2 % del capital = evento de cola
EXTREME_RATE = 0.10   # % por período: funding "extremo" al entrar


def classify(price_pct: float, reason: str) -> str:
    """normal / cola / suerte según el PnL de precio (% del capital) y el motivo de cierre."""
    if price_pct >= LUCK_PCT:
        return "suerte"
    if reason in TAIL_REASONS or price_pct <= TAIL_PCT:
        return "cola"
    return "normal"


def per_month(df: pd.DataFrame, cols, base: str = "cap", days: str = "days") -> dict:
    """Σ col / Σ(base × días) × 30 × 100 → %/mes sobre `base`."""
    cd = float((df[base] * df[days]).sum())
    return {c: (float(df[c].sum()) / cd * 30 * 100 if cd else np.nan) for c in cols}


def _payments(v):
    if isinstance(v, list):
        return v
    try:
        return json.loads(v or "[]")
    except (TypeError, ValueError):
        return []


def real_trades(db: dict, since: str) -> pd.DataFrame:
    h = db["history"].copy()
    h["closed_at"] = pd.to_datetime(h.closed_at)
    h = h[(h.closed_at >= since) & (h.capital_used > 200)].copy()
    h["cap"] = h.capital_used.astype(float)
    h["days"] = h.hours.astype(float) / 24
    h["price"] = h.price_pnl.fillna(0.0).astype(float)
    h["funding"] = h.earned.astype(float)
    h["fees_neg"] = -h.fees.astype(float)
    h["net"] = h.funding + h.price + h.fees_neg
    h["price_pct"] = h.price / h.cap * 100
    h["kind"] = [classify(p, r) for p, r in zip(h.price_pct, h.reason)]
    pos = db["positions"].set_index("id")
    rates, eb, xb = [], [], []
    for r in h.itertuples():
        pays = []
        if r.position_id in pos.index:
            pays = [p for p in _payments(pos.at[r.position_id, "payments_json"])
                    if p.get("kind") in (None, "funding") and "rate" in p]
        rates.append(float(np.mean([p["rate"] for p in pays[:3]])) * 100 if pays else np.nan)
        e = r.exec_json if isinstance(r.exec_json, dict) else (json.loads(r.exec_json) if r.exec_json else {})
        eb.append(e.get("entry_basis_pct"))
        xb.append(e.get("exit_basis_pct"))
    h["rate_in"] = rates                      # % por período, media de los 3 primeros pagos
    h["entry_basis"] = pd.to_numeric(pd.Series(eb, index=h.index), errors="coerce")
    h["exit_basis"] = pd.to_numeric(pd.Series(xb, index=h.index), errors="coerce")
    return h


def engine_trades(usd: float) -> pd.DataFrame:
    df = pd.read_pickle(ENGINE)
    b = df[(df.vi == 0) & (df.usd == usd) & (df.frac > 0)].copy()
    b["days"] = (b.out_ms - b.in_ms) / 86_400_000
    b["cap"] = 200.0        # valores en % del nocional; capital a 1x = 2 × nocional → base 200
    b["price"] = b.entry + b.exit
    b["fees_neg"] = -b.gas
    b["funding"] = b.fund
    b["net_"] = b.net
    return b


def utilization(db: dict) -> pd.DataFrame:
    c = db["capital"].copy()
    g = c.groupby("user_id").agg(dias=("date", "count"), desde=("date", "min"), hasta=("date", "max"),
                                 capital=("total_capital", "mean"), desplegado=("deployed_capital", "mean"))
    g["utilizacion_%"] = g.desplegado / g.capital * 100
    return g


def md(df: pd.DataFrame, fmt: str = "{:.2f}") -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join(fmt.format(v) if isinstance(v, (float, np.floating)) else str(v) for v in r) + " |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-10-20", help="inicio de la era auto (cierres)")
    ap.add_argument("--usd", type=float, default=1000.0, help="nocional de referencia del motor")
    a = ap.parse_args()
    db = pickle.load(open(DB, "rb"))
    h = real_trades(db, a.since)
    e = engine_trades(a.usd)

    rows = []
    for k in ("normal", "cola", "suerte"):
        s = h[h.kind == k]
        if len(s):
            m = per_month(s, ["funding", "price", "fees_neg", "net"])
            rows.append({"grupo": f"real · {k}", "n": len(s), "USD neto": round(float(s.net.sum()), 1),
                         "días med": round(float(s.days.median()), 1), **{c: round(v, 2) for c, v in m.items()}})
    s = h[h.kind != "suerte"]
    m = per_month(s, ["funding", "price", "fees_neg", "net"])
    rows.append({"grupo": "real · todo sin suerte", "n": len(s), "USD neto": round(float(s.net.sum()), 1),
                 "días med": round(float(s.days.median()), 1), **{c: round(v, 2) for c, v in m.items()}})
    me = per_month(e, ["funding", "price", "fees_neg", "net_"])
    me["net"] = me.pop("net_")
    rows.append({"grupo": f"motor · prod {a.usd:.0f} USD", "n": len(e), "USD neto": np.nan,
                 "días med": round(float(e.days.median()), 1), **{c: round(v, 2) for c, v in me.items()}})
    dec = pd.DataFrame(rows)

    u = utilization(db)
    util_w = float(u.desplegado.sum() / u.capital.sum() * 100)
    normal = per_month(h[h.kind == "normal"], ["net"])["net"]
    allr = per_month(h[h.kind != "suerte"], ["net"])["net"]
    eng = me["net"]
    tails = h[h.kind == "cola"]
    casc = pd.DataFrame([
        {"paso": "motor (prod, 1x, utilización 100 %)", "%/mes": eng},
        {"paso": "Δ funding real (trades normales)", "%/mes": per_month(h[h.kind == "normal"], ["funding"])["funding"] - me["funding"]},
        {"paso": "Δ precio + fees reales (trades normales)",
         "%/mes": (per_month(h[h.kind == "normal"], ["price", "fees_neg"])["price"] - me["price"])
         + (per_month(h[h.kind == "normal"], ["fees_neg"])["fees_neg"] - me["fees_neg"])},
        {"paso": "= real trades normales", "%/mes": normal},
        {"paso": "Δ eventos de cola", "%/mes": allr - normal},
        {"paso": "= real sin suerte (sobre desplegado)", "%/mes": allr},
        {"paso": f"× utilización real {util_w:.0f} % (sobre capital total)", "%/mes": allr * util_w / 100},
    ])

    t = h[["id", "user_id", "symbol", "kind", "reason", "cap", "days", "rate_in", "entry_basis", "exit_basis",
           "funding", "price", "net"]].sort_values("id")
    ext = h[h.kind != "suerte"].assign(extremo=lambda x: x.rate_in >= EXTREME_RATE)
    ext_tab = ext.groupby("extremo").agg(n=("id", "size"), colas=("kind", lambda s: int((s == "cola").sum())),
                                         neto=("net", "sum")).reset_index()
    ex_basis = h[h.kind == "normal"].assign(periodo=lambda x: np.where(x.closed_at >= "2026-11-20", "≥ 2026-11-20", "antes"))
    bas = ex_basis.groupby("periodo").agg(n=("id", "size"), entrada=("entry_basis", "median"),
                                          salida=("exit_basis", "median"),
                                          precio_pct_cap=("price_pct", "median")).reset_index()
    live = sorted(set(h.symbol) | set(db["positions"].query("status == 'active'").symbol))
    missing = [s for s in live if s not in set(e.sym)]

    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    out = ROOT / "reports" / f"gap_study_{today}.md"
    L = [f"# Brecha backtest → real — {today}", "",
         f"Trades auto cerrados desde {a.since} con capital > 200 USD: {len(h)}. Motor: `profit_study --signals`, "
         f"variante 0 (política de prod), nocional {a.usd:.0f} USD, {len(e)} operaciones, {e.sym.nunique()} tokens. "
         "%/mes sobre el capital **desplegado** (Σ USD / Σ capital × días × 30). Cola = cierre por SL/externo o "
         f"precio ≤ {TAIL_PCT} % del capital; suerte = precio ≥ +{LUCK_PCT} %.", "",
         "## 1. Descomposición", md(dec), "",
         "## 2. Cascada motor → real", md(casc), "",
         "## 3. Utilización real del capital (`user_capital_daily`)", md(u.reset_index()), "",
         f"Ponderada: **{util_w:.1f} %**. Los usuarios 2 y 4 comparten cuenta Binance (el capital puede contarse dos veces).", "",
         f"## 4. Funding de entrada y colas (extremo = media de los 3 primeros pagos ≥ {EXTREME_RATE} % por período)",
         md(ext_tab), "",
         "## 5. Basis de entrada/salida de los trades normales (mediana, % perp/spot − 1)", md(bas), "",
         "## 6. Trades", md(t), "",
         f"## 7. Cobertura del universo del motor\nTokens operados que el motor no tiene: {', '.join(missing) or 'ninguno'}. "
         "El motor no modela ADL: en un desplome el short gana y cubre el spot, mientras que en la realidad Binance "
         "puede cerrarlo por ADL y dejar el spot desnudo (BULLA #67/#68)."]
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {out}")
    print(casc.round(2).to_string(index=False))
    print(f"utilización {util_w:.1f} % · colas {len(tails)} ({tails.net.sum():.0f} USD) · extremo:\n{ext_tab.to_string(index=False)}")


if __name__ == "__main__":
    main()
