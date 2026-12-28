"""Riesgo de desplome (≥ 30 % en 4 h durante los próximos 7 d) de un perp y APR neto descontado.

Logística de scripts/tail_hazard_study.py exportada a models/tail_risk.json (`--export`). Solo stdlib.
Mismos factores que `features_at` del estudio; la paridad la vigila tests/test_tail_risk.py.
Solo tokens Alpha: es donde el spot queda desnudo si Binance cierra el short (ADL).
Encendido por decisión del usuario (2026-12-28): en reports/exit_study_20261228.md bajó la pérdida del peor 1 %
un 24,8 % y el criterio pedía 25 %. Se apaga con TAIL_PENALTY=0.
"""
import json
import logging
import math
import os
import threading
import time
from pathlib import Path

log = logging.getLogger("bot")

PATH = Path(__file__).resolve().parent.parent / "models" / "tail_risk.json"
HOUR_MS, DAY_MS = 3_600_000, 86_400_000
BARS = 170                    # 169 velas cerradas de 1 h + la que está en curso
_model = None
_cache = {}                   # símbolo → (hora, factores de precio)
_lock = threading.Lock()


def enabled() -> bool:
    return os.getenv("TAIL_PENALTY", "1").strip() == "1" and _load() is not None


def _load():
    global _model
    if _model is None:
        try:
            _model = json.loads(PATH.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning(f"Riesgo de desplome no disponible: {e}")
            _model = {}
    return _model or None


def price_features(bars, onboard_ms, now_ms):
    """Factores de precio con velas de 1 h CERRADAS [[ts, h, l, c, vol_usd], …] en orden; None si faltan."""
    bars = [b for b in bars if b[0] + HOUR_MS <= now_ms]
    if len(bars) < 169 or not onboard_ms or bars[-1][0] - bars[-169][0] != 168 * HOUR_MS:
        return None
    bars = bars[-169:]
    c = [b[3] for b in bars]
    day = bars[-24:]
    r = [math.log(c[-1 - 24 * k] / c[-25 - 24 * k]) for k in range(7)]
    m = sum(r) / 7
    pre7 = (c[-1] / c[0] - 1) * 100
    return {"rng24": (max(b[1] for b in day) / min(b[2] for b in day) - 1) * 100,
            "vol7": math.sqrt(sum((x - m) ** 2 for x in r) / 7) * 100,
            "lvol": math.log10(max(sum(b[4] for b in day), 1)), "pre7": pre7, "abs7": abs(pre7),
            "lage": math.log10(max((bars[-1][0] + HOUR_MS - onboard_ms) / DAY_MS, 1))}


def daily_rate(settled, payments_per_day):
    """Tasa diaria media (%) de los pagos liquidados en las últimas 24 h."""
    last = list(settled or [])[-max(1, round(payments_per_day)):]
    return sum(last) / len(last) * payments_per_day * 100 if last else None


def probability(f) -> float:
    m = _load()
    z = m["b0"]
    for k, lo, hi, mu, sd, b in zip(m["feats"], m["lo"], m["hi"], m["mu"], m["sd"], m["coef"]):
        z += (min(max(f[k], lo), hi) - mu) / sd * b
    return 1 / (1 + math.exp(-z))


def assess(symbol, settled, payments_per_day, fetch, now_ms=None):
    """P de desplome a 7 d o None. `fetch(symbol, n)` → (velas, onboard_ms); una consulta por hora y token."""
    now_ms = int(now_ms or time.time() * 1000)
    hour = now_ms // HOUR_MS
    with _lock:
        hit = _cache.get(symbol)
    if not hit or hit[0] != hour:
        try:
            bars, onboard = fetch(symbol, BARS)
            hit = (hour, price_features(bars, onboard, now_ms))
        except Exception as e:
            log.warning(f"Riesgo de desplome {symbol}: {e}")
            hit = (hour, None)
        with _lock:
            _cache[symbol] = hit
    d = daily_rate(settled, payments_per_day)
    return None if hit[1] is None or d is None else probability({**hit[1], "daily": d})


def discounted(net_apr, p) -> float:
    """APR neto esperado menos la pérdida anualizada esperada por ADL."""
    return net_apr - _load()["penalty"] * p
