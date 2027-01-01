"""Elección de pools: la misma función en estudio, papel y real."""
import math

from yieldfarm import policy as pol

# Columnas de la señal diaria (`series.signals`)
MARGIN, SIGMA, UP24, FUNDING, DENSITY, GAP, MARGIN_ROBUST, MARGIN_3D, MARGIN_7D = range(9)


def check(s, g, h, P, equity, rival=1.0, score=None, max_size=None, w=None):
    """→ (motivo por el que no se entra | None, estimación | None, tamaño del LP). `s`: {perp, swap, px[h], pp[h], prem[h]}; `g`: fila de la señal."""
    col = MARGIN_ROBUST if P.robust else MARGIN
    if math.isnan(g[MARGIN]):
        return "sin 14 días de historia", None, 0
    if math.isnan(s["px"][h]) or math.isnan(s["pp"][h]):
        return "sin precio reciente", None, 0
    size = equity * P.slot_frac / pol.capital_ratio(pol.leverage(pol.width(g[SIGMA], P) if w is None else w, g[UP24], P), P)
    size = size if max_size is None else min(size, max_size)
    m = score if score is not None else pol.expected_margin(g[col] / rival, P)
    e = None if math.isnan(m) else pol.net_apr(m, g[DENSITY] * rival, g[SIGMA], g[FUNDING], s["swap"], size, g[UP24], P, w)
    if g[DENSITY] < P.min_density:
        why = "poca liquidez"
    elif not pol.eligible(g[DENSITY], g[GAP], P):
        why = "separado del perp"
    elif s["swap"] > P.max_swap:
        why = "caro de comprar y vender"
    elif math.isnan(g[col]) or e is None:
        why = "sin señal"
    elif P.max_premium < 1 and not s["prem"][h] <= P.max_premium:
        why = "el pool está caro frente al perp"
    elif g[MARGIN_3D] / rival < P.fast_exit:
        why = "las comisiones recientes no alcanzan"
    elif not e["margin"] > P.enter_margin:
        why = "las comisiones no compensan el riesgo"
    elif not pol.should_enter(e, P):
        why = "rinde poco más que el préstamo"
    else:
        why = None
    return why, e, size


def entries(S, sig, d, h, P, equity, busy, cool, rival=1.0, score=None, W=None):
    """[(neto anual esperado, i, estimación, tamaño)] de los pools que cumplen hoy, del mejor al peor."""
    best = []
    for i, s in enumerate(S):
        if s["perp"] in busy or cool.get(i, 0) > h:
            continue
        why, e, size = check(s, sig[i][d], h, P, equity, rival, None if score is None else score[i][d], w=None if W is None else W[i][d])
        if why is None:
            best.append((e["net"], i, e, size))
    return sorted(best, key=lambda z: -z[0])
