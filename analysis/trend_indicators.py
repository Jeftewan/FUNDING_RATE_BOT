"""Indicadores de tendencia sobre arreglos de velas (numpy) — sin dependencias del bot.

Reglas de docs/estrategias/guia-indicadores.md. Todos los valores en i usan solo velas ≤ i.
"""
import numpy as np


def rma(x, n):
    """Media de Wilder (la de TradingView): arranca con la media simple de los primeros n."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    ok = np.flatnonzero(~np.isnan(x))
    if len(ok) < n:
        return out
    s = ok[0]
    out[s + n - 1] = x[s:s + n].mean()
    for i in range(s + n, len(x)):
        out[i] = out[i - 1] + (x[i] - out[i - 1]) / n
    return out


def true_range(h, l, c):
    pc = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h - l, np.fmax(np.abs(h - pc), np.abs(l - pc)))
    return tr


def atr(h, l, c, n=14):
    return rma(true_range(h, l, c), n)


def mcginley(c, n=14):
    md = np.empty(len(c))
    md[0] = c[0]
    for i in range(1, len(c)):
        r = min(max(c[i] / md[i - 1], 0.2), 5.0)              # tope: un salto absurdo no congela ni dispara la línea
        md[i] = md[i - 1] + (c[i] - md[i - 1]) / max(1.0, 0.6 * n * r ** 4)
    return md


def adx(h, l, c, n=14):
    up, dn = np.r_[np.nan, np.diff(h)], np.r_[np.nan, -np.diff(l)]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pdm[0] = ndm[0] = np.nan
    tr = true_range(h, l, c)
    tr[0] = np.nan
    a = rma(tr, n)
    with np.errstate(invalid="ignore", divide="ignore"):
        pdi, ndi = 100 * rma(pdm, n) / a, 100 * rma(ndm, n) / a
        dx = 100 * np.abs(pdi - ndi) / (pdi + ndi)
    dx[np.isnan(dx) & ~np.isnan(pdi)] = 0.0
    return rma(dx, n)


def supertrend(h, l, c, n=10, mult=3.0):
    """+1 si el precio va por encima de la banda, −1 por debajo."""
    a, mid = atr(h, l, c, n), (h + l) / 2
    up, lo = mid + mult * a, mid - mult * a
    d = np.zeros(len(c))
    fu = fl = np.nan
    s = 1
    for i in range(len(c)):
        if np.isnan(a[i]):
            continue
        if np.isnan(fu):
            fu, fl = up[i], lo[i]
        else:
            fu = up[i] if up[i] < fu or c[i - 1] > fu else fu
            fl = lo[i] if lo[i] > fl or c[i - 1] < fl else fl
        s = 1 if c[i] > fu else -1 if c[i] < fl else s
        d[i] = s
    return d


def rsi(c, n=14):
    d = np.r_[np.nan, np.diff(c)]
    g, p = rma(np.where(np.isnan(d), np.nan, np.maximum(d, 0)), n), rma(np.where(np.isnan(d), np.nan, np.maximum(-d, 0)), n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(p == 0, np.where(g == 0, 50.0, 100.0), 100 - 100 / (1 + g / p))


def rolling(x, n, fn):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = fn(np.lib.stride_tricks.sliding_window_view(np.asarray(x, float), n), axis=1)
    return out


def bb_width(c, n=20, k=2.0):
    m = rolling(c, n, np.mean)
    return 2 * k * rolling(c, n, np.std) / m


def donchian_prev(h, l, n=20):
    """Máximo y mínimo de las n velas ANTERIORES (sin la actual)."""
    hi, lo = rolling(h, n, np.max), rolling(l, n, np.min)
    return np.r_[np.nan, hi[:-1]], np.r_[np.nan, lo[:-1]]


def guide_signal(o, h, l, c, skip=()):
    """Receta de las guías. → (entrada ∈ {−1, 0, 1}, salida_largo, salida_corto, ATR14)."""
    md = mcginley(c)
    up, dn = (c > md) & (md > np.r_[np.nan, md[:-1]]), (c < md) & (md < np.r_[np.nan, md[:-1]])
    ok = np.ones(len(c), bool)
    if "adx" not in skip:
        ok &= adx(h, l, c) > 25
    if "bbw" not in skip:
        w = bb_width(c)
        ok &= w > rolling(np.nan_to_num(w, nan=np.inf), 20, np.mean)
    if "supertrend" not in skip:
        s = supertrend(h, l, c)
        up, dn = up & (s > 0), dn & (s < 0)
    if "rsi" not in skip:
        r = rsi(c)
        up, dn = up & (r > 50), dn & (r < 50)
    hi, lo = donchian_prev(h, l, 20)
    a = atr(h, l, c)
    ok &= ~np.isnan(a) & ~np.isnan(hi)
    return np.where(ok & up, 1, np.where(ok & dn, -1, 0)), c < lo, c > hi, a
