#!/usr/bin/env python3
"""Pone al día todas las fuentes locales de los estudios — LOCAL, read-only contra APIs públicas.

    python -u scripts/refresh_data.py --only bars        # una fuente
    python -u scripts/refresh_data.py --check            # tabla de última fecha y huecos; sale con 1 si algo falta

Fuentes (en orden de dependencia): funding → signals, bars, tokens → candidates → cost, alpha1m → engine.
`engine` re-simula el motor v2 hasta hoy. Los trades reales se bajan aparte: ops_review.py --fetch db --railway.
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from binance_dataset import FAPI, OUT_CSV, SAPI, _get, s3_symbols  # noqa: E402

BIN = ROOT / "cache" / "binance"
QUARTER = "2026-10-01"
MAX_AGE_H = 48
ORDER = ("funding", "signals", "bars", "tokens", "candidates", "cost", "alpha1m", "engine")


def exchange_info():
    fut = _get(f"{FAPI}/fapi/v1/exchangeInfo").json()["symbols"]
    spot = _get(f"{SAPI}/api/v3/exchangeInfo", {"permissions": "SPOT"}).json()["symbols"]
    return fut, spot


def tradfi_pairs(fut=None, spot=None) -> dict:
    """perp TradFi → par spot tokenizado de Binance (NVDAUSDT → NVDABUSDT)."""
    if fut is None:
        fut, spot = exchange_info()
    names = {s["symbol"] for s in spot if s["status"] == "TRADING"}
    return {s["symbol"]: f"{s['baseAsset']}BUSDT" for s in fut
            if s.get("contractType") == "TRADIFI_PERPETUAL" and s["status"] == "TRADING"
            and f"{s['baseAsset']}BUSDT" in names}


def bars(workers):
    import _bars as B
    fut, spot = exchange_info()
    live = {s["symbol"] for s in fut if s["status"] == "TRADING"}
    B.fetch_all(sorted(set(s3_symbols()) | {s for s in live if s.endswith("USDT")}), "perp", "2021-01", live, workers)
    tf = tradfi_pairs(fut, spot)
    (BIN / "tradfi_pairs.json").write_text(json.dumps(tf, indent=0), encoding="utf-8")
    B.fetch_all(sorted(tf.values()), "spot", "2026-01", tf.values(), workers)


def tokens(_):
    """Lista Alpha de hoy ∪ la guardada: los tokens que Binance borra se conservan (supervivencia)."""
    import _exec_engine as E
    f = E.TOKENS
    old = json.loads(f.read_text(encoding="utf-8"))
    new = _get(E.ALPHA_LIST_URL, timeout=30).json()["data"]
    seen = {t.get("alphaId") for t in new}
    kept = [t for t in old if t.get("alphaId") not in seen]
    f.write_text(json.dumps(new + kept), encoding="utf-8")
    print(f"tokens Alpha: {len(new)} hoy + {len(kept)} retirados conservados")


def candidates(_):
    import ml_v2
    ml_v2.build(True)


def cost(_):
    """Comisión e impacto on-chain (Kyber) de los tokens del motor; un token sin cotización conserva su fila anterior."""
    import _exec_engine as E
    import engine_v2
    old = pd.read_csv(E.COST_CSV)
    try:
        E.refresh_cost(engine_v2.universe()[0])
        new = pd.read_csv(E.COST_CSV).dropna(subset=["slope_pct_per_usd"])
    except BaseException:
        old.to_csv(E.COST_CSV, index=False)
        raise
    out = pd.concat([new, old[~old.symbol.isin(new.symbol)]])
    out.sort_values("symbol").to_csv(E.COST_CSV, index=False)
    print(f"costos: {len(new)} tokens nuevos, {len(out) - len(new)} conservados")


def script(*args):
    r = subprocess.run([sys.executable, "-u", *args], cwd=ROOT)
    if r.returncode:
        raise SystemExit(f"falló: {' '.join(args)}")


RUN = {"funding": lambda w: script("scripts/binance_dataset.py"),
       "signals": lambda w: script("scripts/signals_dataset.py", "--days",
                                   str((pd.Timestamp.now() - pd.Timestamp("2025-11-26")).days)),
       "bars": bars, "tokens": tokens, "candidates": candidates, "cost": cost,
       "alpha1m": lambda w: script("scripts/engine_v2.py", "--fetch", "--workers", "8"),
       "engine": lambda w: script("scripts/engine_v2.py", "--run", "--workers", "8")}


# ── Control ─────────────────────────────────────────────────────────────
def check() -> bool:
    now = time.time() * 1000
    q0 = pd.Timestamp(QUARTER, tz="UTC").value // 10**6
    rows = []

    def add(name, last, gaps, note=""):
        age = (now - last) / 3.6e6
        rows.append({"fuente": name, "última": str(pd.to_datetime(last, unit="ms"))[:16], "edad h": round(age, 1),
                     "días con hueco": gaps, "nota": note, "ok": age <= MAX_AGE_H and gaps == 0})

    def day_gaps(ts, sym, drop=0.75):
        """Días desde QUARTER con menos del 75 % de los símbolos del día mediano."""
        d = pd.DataFrame({"d": ts // 86_400_000, "s": sym})
        n = d[d.d >= q0 // 86_400_000].groupby("d").s.nunique()
        n = n.reindex(range(q0 // 86_400_000, int(now // 86_400_000)), fill_value=0)
        return int((n < drop * n.median()).sum())

    f = pd.read_csv(OUT_CSV, usecols=["symbol", "funding_ts"])
    add("funding", f.funding_ts.max(), day_gaps(f.funding_ts, f.symbol))
    s = pd.read_csv(BIN / "signals_1h.csv", usecols=["symbol", "ts_hour", "open_interest_usd"])
    oi = s[s.open_interest_usd.notna()]
    add("basis 1h", s.ts_hour.max() * 1000, day_gaps(s.ts_hour * 1000, s.symbol))
    add("OI y long/short", oi.ts_hour.max() * 1000, day_gaps(oi.ts_hour * 1000, oi.symbol, 0.7))
    import _bars as B
    for m in ("perp", "spot"):
        last = []
        for p in (B.DIR / m).glob("*.npz"):
            a = np.load(p)["a"]
            if len(a):
                last.append((a[-1, 0], int((np.diff(a[a[:, 0] >= q0, 0]) > 24 * B.H).sum())))
        live = [x for x in last if now - x[0] < 72 * B.H]
        add(f"velas 1h {m}", max(x[0] for x in last), max(0, sum(x[1] for x in live) - len(live) // 100),
            f"{len(last)} pares, {len(live)} vivos, {sum(x[1] for x in live)} suspendido(s)")      # ≤ 1 % de pares: suspensiones
    import _exec_engine as E
    cur = datetime.now(timezone.utc).strftime("%Y-%m")
    ends = []
    for p in (E.KL_DIR / "alpha").glob(f"*-{cur}.npz"):
        a = np.load(p)["a"]
        if len(a):
            ends.append(a[-1, 0])
    if ends:
        add("velas 1m Alpha", max(ends), 0, f"{len(ends)} tokens del mes, {sum(now - e < 72 * B.H for e in ends)} al día")
    e = pd.read_pickle(ROOT / "cache" / "engine_v2.pkl")
    add("motor v2 (salidas)", e.out_ms.max(), 0, f"última entrada {str(pd.to_datetime(e.t_ms.max(), unit='ms'))[:10]}")
    t = pd.DataFrame(rows)
    print(t.to_string(index=False))
    return bool(t.ok.all())


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="fuentes separadas por coma: " + ",".join(ORDER))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--workers", type=int, default=16)
    a = ap.parse_args()
    if not a.check:
        want = a.only.split(",") if a.only else list(ORDER)
        for k in [k for k in ORDER if k in want]:
            print(f"== {k}", flush=True)
            RUN[k](a.workers)
        if a.only:
            return 0
    return 0 if check() else 1


if __name__ == "__main__":
    sys.exit(main())
