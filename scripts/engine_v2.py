#!/usr/bin/env python3
"""Motor v2: universo sin supervivencia + ADL — LOCAL, read-only. Plan rentabilidad v2, Fase A.

    python -u scripts/engine_v2.py --fetch        # velas 1m (perp, MARK, on-chain) de los candidatos Alpha BSC
    python -u scripts/engine_v2.py --fetch-dec SYM[,SYM]  # velas 1m diarias de dic-2026 (calibración BULLA)

Universo: símbolos Alpha BSC (incluye `offline`/`fullyDelisted` de `alpha_tokens.json`) con candidatos del modelo
(`ml_v2_rows`, p_prod > 0) desde 2025-10; meses con candidatos + el siguiente (hold ≤ 30 d), hasta 2026-11.
"""
import argparse
import io
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _exec_engine as E  # noqa: E402

FIRST, LAST = "2025-10", "2026-11"
ROWS = ROOT / "cache" / "binance" / "ml_v2_rows.pkl"


def universe() -> dict:
    """símbolo → meses a bajar."""
    import joblib
    from analysis.ml_features import FEATURE_NAMES
    ids = E.alpha_tokens()
    df = pd.read_pickle(ROWS)
    df = df[(df.alpha == 1) & df.symbol.isin(ids.keys())].copy()
    df["p"] = joblib.load(ROOT / "models" / "scoring_model.joblib")["model"].predict(df[FEATURE_NAMES].to_numpy())
    df = df[df.p > 0]
    df["m"] = pd.to_datetime(df.funding_ts, unit="ms").dt.to_period("M")
    out = {}
    for s, g in df.groupby("symbol"):
        ms = set()
        for m in g.m.unique():
            ms |= {m, m + 1}
        ms = sorted(str(m) for m in ms if FIRST <= str(m) <= LAST)
        if ms:
            out[s] = ms
    return out, ids


def fetch(workers=6):
    uni, ids = universe()
    todo = [(s, k, m) for s, ms in uni.items() for m in ms for k in ("alpha", "perp", "mark")
            if not (E.KL_DIR / k / f"{s}-{m}.npz").exists()]
    print(f"{len(uni)} símbolos, {sum(map(len, uni.values()))} símbolo-meses, {len(todo)} archivos por bajar", flush=True)
    done = 0

    def one(j):
        nonlocal done
        try:
            E.month_bars(*j, ids=ids)
        except Exception as e:  # noqa: BLE001 — un archivo roto no frena la descarga
            print("error", j, e, flush=True)
        done += 1
        if done % 200 == 0:
            print(f"  {done}/{len(todo)}", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    print("listo:", len(E.cached_symbols()), "símbolos con alpha+perp", flush=True)


def fetch_dec(symbols, month="2026-12"):
    """Velas 1m de un mes en curso: perp/mark desde los zips diarios; on-chain desde la API Alpha."""
    ids = E.alpha_tokens()
    p = pd.Period(month, "M")
    days = pd.date_range(p.start_time, min(p.end_time, pd.Timestamp.utcnow().tz_localize(None) - pd.Timedelta(days=1)), freq="D")
    for sym in symbols:
        for kind, path in (("perp", "futures/um/daily/klines"), ("mark", "futures/um/daily/markPriceKlines")):
            rows = []
            for d in days:
                pair = f"{sym}USDT"
                r = E._get(f"{E.VISION}/data/{path}/{pair}/1m/{pair}-1m-{d:%Y-%m-%d}.zip", timeout=120)
                if r is None:
                    continue
                with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                    raw = zf.read(zf.namelist()[0]).decode()
                rows += [ln.split(",")[:5] for ln in raw.splitlines() if ln and ln[0].isdigit()]
            a = np.array(rows, dtype=float) if rows else np.empty((0, 5))
            out = E.KL_DIR / kind / f"{sym}-{month}.npz"
            out.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(out, a=a)
            print(sym, kind, len(a), flush=True)
        a = E._alpha_month(ids[sym]["alphaId"], month) if sym in ids else np.empty((0, 5))
        np.savez_compressed(E.KL_DIR / "alpha" / f"{sym}-{month}.npz", a=a)
        print(sym, "alpha", len(a), flush=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--fetch-dec", default=None)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    if a.fetch:
        fetch(a.workers)
    if a.fetch_dec:
        fetch_dec([s.strip().upper() for s in a.fetch_dec.split(",")])


if __name__ == "__main__":
    main()
