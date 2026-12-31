"""El simulador y las variables del selector no miran al futuro."""
import numpy as np
import pytest

from scripts import yield_study as ys
from yieldfarm import features as ft

ND = 45


def pool(seed, fee_mult=3.0, perp="AUSDT", drift=0.0):
    rng = np.random.default_rng(seed)
    n = ND * 24
    r = rng.normal(drift, 0.004, n)
    pp = 100 * np.exp(np.cumsum(r))
    D = np.full(ND, 2e6)
    var = (np.diff(np.log(pp), prepend=np.nan) ** 2).reshape(ND, 24)
    var = np.where(np.isnan(var).sum(1) <= 2, np.nansum(var, 1), np.nan)
    fee_h = np.full(n, fee_mult * 2e6 * 0.004 ** 2 / 2)
    up = np.full(n, -1.0)
    up[24:] = pp[24:] / pp[:-24] - 1
    return dict(id=str(seed), sym="A", perp=perp, kind="tradfi", venue="raydium", fee=.0025, lp=.84, dyn=False, px=pp.copy(), pp=pp, fu=np.zeros(n), fee_h=fee_h,
                D=D, Df=D.copy(), Dt=D.copy(), var=var, fee_d=fee_h.reshape(ND, 24).sum(1), up_d=up.reshape(ND, 24).max(1), fund_d=np.zeros(ND),
                pv_d=np.full(ND, 1e8), gap_d=np.zeros(ND), swap=.0005)


def go(S, end=ND, P=ys.BASE):
    return ys.run(S, [ys.signals(s, ND) for s in S], P, 5000, ys.WARM, end)


def test_cambiar_el_futuro_no_cambia_el_pasado():
    A, cut = [pool(1), pool(2, perp="BUSDT")], 30
    B = [pool(1), pool(2, perp="BUSDT")]
    for s in B:
        for k in ("px", "pp", "fee_h"):
            s[k][cut * 24:] *= 1.7
        for k in ("Df", "Dt", "var", "fee_d", "up_d"):
            s[k][cut:] *= 3
    a, b = go(A)[0], go(B)[0]
    h = (cut - ys.WARM) * 24
    assert np.allclose(a[:h], b[:h]) and not np.allclose(a[h:], b[h:])
    for d in range(ft.MIN_DAYS, cut + 1):
        q = [dict(fee=s["fee_d"], vol=s["fee_d"] * 400, D=s["Df"], var=s["var"], ret=np.zeros(ND), perp_vol=s["pv_d"], fund=s["fund_d"], gap=s["gap_d"],
                  fee_rate=.0025, dynamic=False, is_tradfi=True, is_orca=False) for s in (A[0], B[0])]
        x, y = (ft.build(z, d) for z in q)
        assert (x is None) == (y is None) and (x is None or np.allclose(x, y))


def test_margen_alto_gana_y_margen_uno_no_opera():
    eq, by, st = go([pool(3, 3.0)])
    assert st["open"] >= 1 and eq[-1] > 5000 * (1 + .045 * 31 / 365)
    eq, by, st = go([pool(3, 1.0)])
    assert st.get("open", 0) == 0 and eq[-1] == pytest.approx(5000 * (1 + .045 / 8760) ** len(eq))


def test_la_cobertura_protege_en_una_caida():
    from dataclasses import replace
    S = [pool(4, 2.5, drift=-0.0015)]
    hedged, bare = go(S)[0], go(S, P=replace(ys.BASE, hedge="none"))[0]
    dd = lambda e: (e / np.maximum.accumulate(e) - 1).min()
    assert hedged[-1] > bare[-1] and dd(hedged) > dd(bare)


def test_vector_completo_o_nada():
    s = pool(5)
    q = dict(fee=s["fee_d"], vol=s["fee_d"], D=s["Df"], var=s["var"], ret=np.zeros(ND), perp_vol=s["pv_d"], fund=s["fund_d"], gap=s["gap_d"], fee_rate=.0025,
             dynamic=False, is_tradfi=True, is_orca=False)
    assert len(ft.build(q, 20)) == len(ft.FEATURE_NAMES) and ft.build(q, 5) is None
    q["D"] = q["D"].copy()
    q["D"][15] = np.nan
    assert ft.build(q, 20) is None
