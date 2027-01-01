"""Series horarias y diarias de un pool y su señal diaria. Las usan el estudio y la operación: mismo cálculo, mismas decisiones."""
import math

import numpy as np

HOUR, DAY = 3600, 86400
WARM = 14


def _ffill(a, limit=None):
    out, last, age = a.copy(), np.nan, 0
    for i, v in enumerate(a):
        if not np.isnan(v):
            last, age = v, 0
        else:
            age += 1
            out[i] = last if limit is None or age <= limit else np.nan
    return out


def build(p, vol, liq, perp, t0, nd, swap):
    """Series alineadas a `t0` (UTC). `vol`: [[hora, cierre, USD]]; `liq`: {día: [[t, D, px, comisión]]}; `perp`: {k, funding}."""
    nh = nd * 24
    px, v, pp, fu, pv = np.full(nh, np.nan), np.zeros(nh), np.full(nh, np.nan), np.zeros(nh), np.zeros(nh)
    for t, c, q in vol:
        i = (t - t0) // HOUR
        if 0 <= i < nh:
            px[i], v[i] = c, q
    for t, c, q in perp["k"]:
        i = (t - t0) // HOUR
        if 0 <= i < nh:
            pp[i], pv[i] = c, q
    for t, r in perp["funding"]:
        i = (t - t0) // HOUR
        if 0 <= i < nh:
            fu[i] += r
    pp = _ffill(pp, 6)
    D, ev = np.full(nd, np.nan), []
    for d, e in liq.items():
        i = (int(d) - t0) // DAY
        if 0 <= i < nd and e:
            D[i] = np.median([z[1] for z in e])
            ev += [z[3] / p["fee"] for z in e if z[3]]
    mult = float(np.clip(np.median(ev), .5, 10)) if p.get("dyn") and ev else 1.0
    gap = px / pp
    ref = np.full(nd, np.nan)                                   # multiplicador del token (dividendos), solo con días previos
    for d in range(nd):
        g = gap[max(0, d - WARM) * 24:max(24, d * 24)]
        ref[d] = np.nanmedian(g) if (~np.isnan(g)).any() else np.nan
    gap = gap / np.repeat(ref, 24) - 1
    bad = np.abs(gap) > .05                                      # mechas de una operación suelta
    px[bad] = np.nan
    gap[bad] = np.nan
    px = _ffill(px, 72)
    prem = px / pp / np.repeat(ref, 24) - 1                      # sobreprecio del pool en la hora, frente a la mediana previa
    fee_h = v * p["fee"] * p["lp"] * mult
    r = np.diff(np.log(pp), prepend=np.nan)
    rd, fd = r.reshape(nd, 24), fee_h.reshape(nd, 24)
    var = np.where(np.isnan(rd).sum(1) <= 2, np.nansum(rd ** 2, 1), np.nan)
    up = np.full(nh, np.nan)
    up[24:] = pp[24:] / pp[:-24] - 1
    return dict(p, ref=ref, prem=prem, px=px, pp=pp, fu=fu, fee_h=fee_h, D=D, Df=_ffill(D, 3), var=var, fee_d=fd.sum(1), up_d=np.nanmax(np.where(np.isnan(up), -1, up).reshape(nd, 24), 1),
                fund_d=fu.reshape(nd, 24).sum(1), pv_d=pv.reshape(nd, 24).sum(1), swap=swap, gap_d=_ffill(gap, 24).reshape(nd, 24)[:, -1], wicks=int(bad.sum()))


def signals(s, nd):
    """Por día `d`, con datos hasta el cierre de `d−1`: margen 14 d, σ, peor subida 24 h, funding anual, densidad, separación."""
    out = np.full((nd, 9), np.nan)                              # 6 margen sin picos, 7 margen 3 d, 8 margen 7 d
    for d in range(WARM, nd):
        a = slice(d - WARM, d)
        ok = ~np.isnan(s["Df"][a]) & ~np.isnan(s["var"][a])
        if ok.sum() < WARM or np.isnan(s["Df"][d - 1]):
            continue
        lvr = (s["Df"][a] * s["var"][a] / 2).sum()
        out[d] = (s["fee_d"][a].sum() / lvr if lvr > 0 else np.nan, math.sqrt(s["var"][a].mean()), s["up_d"][max(0, d - 60):d].max(),
                  s["fund_d"][a].mean() * 365, s["Df"][d - 1], s["gap_d"][d - 1]) + (np.nan,) * 3
        if lvr > 0:
            f = s["fee_d"][a]
            out[d, 6] = min(f.sum(), np.minimum(f, 2 * np.median(f)).sum()) / lvr
            for c, k in ((7, 3), (8, 7)):
                b = slice(d - k, d)
                q = (s["Df"][b] * s["var"][b] / 2).sum()
                out[d, c] = s["fee_d"][b].sum() / q if q > 0 else np.nan
    return out
