#!/usr/bin/env python3
"""Velas 1h de Binance (perp y spot) con volumen, un .npz por símbolo — LOCAL, read-only.

Meses cerrados: data.binance.vision (incluye deslistados). Mes en curso: API pública. Incremental: solo baja los
meses que faltan o que se guardaron antes de cerrar.

    from _bars import load, fetch_all, resample
"""
import io
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from binance_dataset import FAPI, SAPI, VISION, _get, _month_of, s3_keys  # noqa: E402

DIR = ROOT / "cache" / "binance" / "bars1h"
PATHS = {"perp": "futures/um", "spot": "spot"}
API = {"perp": f"{FAPI}/fapi/v1/klines", "spot": f"{SAPI}/api/v3/klines"}
H = 3_600_000
COLS = ("ts", "o", "h", "l", "c", "qv")


def _month_ms(month: str) -> tuple:
    y, m = map(int, month.split("-"))
    a = datetime(y, m, 1, tzinfo=timezone.utc)
    b = datetime(y + m // 12, m % 12 + 1, 1, tzinfo=timezone.utc)
    return int(a.timestamp() * 1000), int(b.timestamp() * 1000)


def _rows(raw) -> np.ndarray:
    a = np.array([[r[0], r[1], r[2], r[3], r[4], r[7]] for r in raw], dtype=float) if raw else np.empty((0, 6))
    if len(a) and a[0, 0] > 1e14:                       # spot 2025+ viene en µs
        a[:, 0] //= 1000
    return a


def load(pair: str, market: str = "perp"):
    """[ts, o, h, l, c, qv] 1h ordenadas; None si no hay."""
    f = DIR / market / f"{pair}.npz"
    if not f.exists():
        return None
    a = np.load(f)["a"]
    return a if len(a) else None


def fetch(pair: str, market: str = "perp", start: str = "2021-01", live: bool = True) -> int:
    """Actualiza el .npz del par. Devuelve las velas nuevas."""
    f = DIR / market / f"{pair}.npz"
    old = np.load(f)["a"] if f.exists() else np.empty((0, 6))
    have = set((old[:, 0] // H).astype(np.int64)) if len(old) else set()
    now = datetime.now(timezone.utc)
    cur = now.strftime("%Y-%m")
    parts = [old]
    last_closed = None
    for key in s3_keys(f"data/{PATHS[market]}/monthly/klines/{pair}/1h/"):
        m = _month_of(key)
        if not m or m < start:
            continue
        last_closed = m
        a, b = _month_ms(m)
        if b // H - 1 in have and (a // H in have or len(have) > 0 and min(have) > a // H):
            continue                                    # mes completo ya guardado
        if (b // H - 1) not in have and len(old) and old[-1, 0] >= b:
            continue                                    # hueco propio del par (deslistado y relistado)
        r = _get(f"{VISION}/{key}", timeout=60)
        if r is None:
            continue
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            raw = z.read(z.namelist()[0]).decode()
        parts.append(_rows([ln.split(",") for ln in raw.splitlines() if ln and ln[0].isdigit()]))
    if live:
        t = _month_ms(cur)[0]
        got = max([p[-1, 0] for p in parts if len(p)], default=0)
        t = max(_month_ms(last_closed)[1] if last_closed else t - 31 * 24 * H, int(got) + H)
        end = int(time.time() * 1000) // H * H
        while t < end:
            r = _get(API[market], {"symbol": pair, "interval": "1h", "startTime": t, "endTime": end - 1, "limit": 1000})
            a = _rows(r.json()) if r is not None else np.empty((0, 6))
            if not len(a):
                break
            parts.append(a)
            t = int(a[-1, 0]) + H
            if len(a) < 1000:
                break
    a = np.vstack(parts)
    a = a[np.argsort(a[:, 0], kind="stable")]
    a = a[np.r_[True, np.diff(a[:, 0]) > 0]] if len(a) else a
    if len(a) != len(old):
        f.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(f, a=a)
    return len(a) - len(old)


def fetch_all(pairs, market="perp", start="2021-01", live=(), workers=16):
    """Baja todos los pares; `live` = los que siguen cotizando (los demás no se piden a la API)."""
    live, t0, new, bad = set(live), time.time(), 0, []

    def one(p):
        try:
            return p, fetch(p, market, start, p in live)
        except Exception as e:  # noqa: BLE001 — un par roto no frena la descarga
            return p, e

    with ThreadPoolExecutor(workers) as ex:
        for i, (p, n) in enumerate(ex.map(one, pairs), 1):
            if isinstance(n, Exception):
                bad.append(p)
                print(f"  {p}: ERROR {n}", flush=True)
            else:
                new += n
            if i % 100 == 0:
                print(f"  {market} {i}/{len(pairs)} ({time.time() - t0:.0f}s)", flush=True)
    print(f"{market}: {len(pairs)} pares, {new:,} velas nuevas, {len(bad)} con error ({time.time() - t0:.0f}s)", flush=True)
    return bad


def resample(a: np.ndarray, hours: int) -> np.ndarray:
    """Velas de `hours` h alineadas a UTC. `ts` = apertura; las incompletas del final se descartan."""
    k = (a[:, 0] // (hours * H)).astype(np.int64)
    i = np.r_[0, np.flatnonzero(np.diff(k)) + 1]
    j = np.r_[i[1:], len(a)] - 1
    out = np.column_stack([k[i] * hours * H, a[i, 1], np.maximum.reduceat(a[:, 2], i),
                           np.minimum.reduceat(a[:, 3], i), a[j, 4], np.add.reduceat(a[:, 5], i)])
    return out[:-1] if (a[-1, 0] // H + 1) % hours else out
