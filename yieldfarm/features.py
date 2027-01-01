"""Variables del selector de pools: única fuente para entrenar y para operar (paridad, como `analysis/ml_features.py`).

`FEATURE_NAMES` tiene orden fijo: no reordenar sin reentrenar. Todo usa días UTC cerrados: para decidir en el día `d` solo entran
índices `< d`.
"""
import math

import numpy as np

WINDOW = 30
MIN_DAYS = 14
FEATURE_NAMES = (
    "m3", "m7", "m14", "m30",                       # log-margen por ventana
    "fee_accel", "vol_accel", "fee_std",            # comisiones y volumen: 3 d contra 14 d, dispersión diaria
    "log_vol7", "log_perp_vol7", "share7",          # tamaño del pool y su parte frente al perp
    "log_D", "D_change7", "turnover7",              # liquidez activa, su cambio y rotación
    "sig3", "sig7", "sig30", "sig_ratio", "jump14",  # volatilidad del activo por horizonte y peor día
    "ret7", "trend7", "funding14", "gap",           # tendencia, funding del perp y separación pool–perp
    "fee_rate", "dynamic", "is_tradfi", "is_orca", "age",
)
_E = 1e-9


def log_margin(fee, D, var):
    """ln(comisiones ÷ LVR), acotado: un día sin comisiones no da −∞."""
    lvr = float(np.nansum(D * var / 2))
    return math.log(max(float(np.nansum(fee)), _E) / lvr + 0.02) if lvr > 0 else float("nan")


def daily(s, nd):
    """De las series de `series.build` a las diarias que usa `build`."""
    lp = np.log(s["pp"]).reshape(nd, 24)
    vol = s["fee_h"] / (s["fee"] * s["lp"])
    return dict(fee=s["fee_d"], vol=vol.reshape(nd, 24).sum(1), D=s["Df"], var=s["var"], ret=np.diff(lp[:, -1], prepend=np.nan), perp_vol=s["pv_d"],
                fund=s["fund_d"], gap=s["gap_d"], fee_rate=s["fee"], dynamic=s.get("dyn", False),
                is_tradfi=s["kind"] == "tradfi", is_orca=s["venue"] == "orca")


def build(s: dict, d: int):
    """Vector para decidir en `d`, o None sin 14 días completos.

    `s`: series diarias `fee`, `vol`, `D`, `var`, `ret`, `perp_vol`, `fund`, `gap` y los fijos `fee_rate`, `dynamic`, `is_tradfi`, `is_orca`.
    """
    if d < MIN_DAYS:
        return None
    ok = ~np.isnan(s["D"][d - MIN_DAYS:d]) & ~np.isnan(s["var"][d - MIN_DAYS:d])
    if not ok.all():
        return None
    w = lambda k, n: s[k][max(0, d - n):d]
    m = {n: log_margin(w("fee", n), w("D", n), w("var", n)) for n in (3, 7, 14, 30)}
    vol7, pv7 = np.nansum(w("vol", 7)), np.nansum(w("perp_vol", 7))
    sig = {n: math.sqrt(np.nanmean(w("var", n)) + _E) for n in (3, 7, 14, 30)}
    lr = lambda a, b: math.log((a + 1) / (b + 1))
    ret = float(np.nansum(w("ret", 7)))
    f14 = w("fee", 14)
    x = (m[3], m[7], m[14], m[30],
         lr(np.nanmean(w("fee", 3)), np.nanmean(f14)), lr(np.nanmean(w("vol", 3)), np.nanmean(w("vol", 14))), float(np.std(np.log(f14 + 1))),
         math.log(vol7 + 1), math.log(pv7 + 1), lr(vol7, pv7),
         math.log(s["D"][d - 1]), math.log(s["D"][d - 1] / s["D"][d - 8]), math.log(vol7 / np.nanmean(w("D", 7)) + _E),
         math.log(sig[3]), math.log(sig[7]), math.log(sig[30]), math.log(sig[7] / sig[30]), math.log(math.sqrt(np.nanmax(w("var", 14)) + _E) / sig[14]),
         ret, abs(ret) / sig[7], float(np.nansum(w("fund", 14))), float(s["gap"][d - 1]),
         math.log(s["fee_rate"]), float(s["dynamic"]), float(s["is_tradfi"]), float(s["is_orca"]),
         math.log(min(180, int((~np.isnan(s["D"][:d])).sum())) + 1))
    v = np.array(x, float)
    return v if np.isfinite(v).all() else None
