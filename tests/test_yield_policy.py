"""Matemática del LP y reglas del módulo Yield."""
import hashlib
import math
import struct

import numpy as np
import pytest

from scripts import yield_dataset as yd
from yieldfarm.edge import Range, margin
from yieldfarm import policy as pol

P = pol.Policy()


def clmm_value(x, w):
    """Fórmula cerrada de Uniswap v3, normalizada a 1 USD en x = 0."""
    def v(y):
        s, a, b = math.exp(min(max(y, -w), w) / 2), math.exp(-w / 2), math.exp(w / 2)
        return (1 / s - 1 / b) * math.exp(y) + (s - a)
    return v(x) / v(0)


@pytest.mark.parametrize("w", [0.02, 0.05, 0.2])
def test_rango_spot_coincide_con_la_formula_cerrada(w):
    r = Range(w)
    assert r.value(0) == pytest.approx(1, abs=1e-3)
    for x in (-1.5 * w, -w, -w / 2, w / 2, w, 1.5 * w):
        assert r.value(x) == pytest.approx(clmm_value(x, w), abs=2e-3 + w * w / 20)


@pytest.mark.parametrize("shape", ["spot", "curve", "bidask"])
def test_en_los_bordes_queda_un_solo_activo(shape):
    r = Range(0.1, shape)
    assert r.token(0.1) == pytest.approx(0, abs=1e-9) and r.usd(-0.1) == 0
    assert r.density(0.11) == 0


@pytest.mark.parametrize("shape", ["spot", "curve", "bidask"])
def test_cubierto_pierde_el_lvr(shape):
    """Con cobertura continua y sin comisiones, la pérdida media es ∫ D·σ²/2: la forma no la evita."""
    rng, r, sd = np.random.default_rng(1), Range(0.1, shape), 0.002
    pnl, lvr = 0.0, 0.0
    for _ in range(150):
        x = 0.0
        for z in rng.normal(0, sd, 300):
            nx = x + z
            if abs(nx) >= 0.1:
                break
            pnl += r.value(nx) - r.value(x) - r.token(x) * (math.exp(nx) - math.exp(x))
            lvr += r.density(x) * sd ** 2 / 2
            x = nx
    assert pnl == pytest.approx(-lvr, rel=0.12)


def test_margen():
    assert margin(10, 1_000_000, 0.0004) == pytest.approx(0.05)
    assert math.isnan(margin(1, 0, 0.1))


def test_apalancamiento_aguanta_el_borde_superior():
    lev = pol.leverage(0.05, 0.08, P)
    assert 1 / lev >= 0.05 + 0.08 + P.mmr - 1e-12 or lev == 1
    assert pol.leverage(0.01, 0.0, P) == P.max_lev
    assert pol.leverage(0.9, 0.9, P) == 1


def test_no_entra_con_margen_uno_y_entra_con_margen_alto():
    kw = dict(density=5e6, sigma_d=0.02, funding_apr=0, swap_cost=0.0005, size=1500, up24=0.05, p=P)
    assert not pol.should_enter(pol.net_apr(1.0, **kw), P)
    assert pol.should_enter(pol.net_apr(2.0, **kw), P)


def test_el_tamano_diluye():
    kw = dict(density=5e5, sigma_d=0.02, funding_apr=0, swap_cost=0.0005, up24=0.05, p=P)
    assert pol.net_apr(2.0, size=50_000, **kw)["net"] < pol.net_apr(2.0, size=1500, **kw)["net"]


def test_salidas_y_cobertura():
    assert pol.exit_reason(-0.05, 0.05, 2, P) == "lower"
    assert pol.exit_reason(0.05, 0.05, 2, P) == "upper"
    assert pol.exit_reason(0, 0.05, 1.05, P) == "margin"
    assert pol.exit_reason(0, 0.05, 1.2, P) is None
    assert pol.needs_rehedge(0.7, 0.5, 1, 1, P) and not pol.needs_rehedge(0.55, 0.5, 1, 1, P)


# ── eventos ───────────────────────────────────────────────────────
PID = "3ucNos4NbumPLZNWztqGHNFFgkHeRMBQAVemeeomsUxv"
POOL = dict(id=PID, quote_b=True, dec_a=9, dec_b=6)


def test_evento_raydium():
    rp = math.sqrt(60 * 10 ** (6 - 9))
    d = (hashlib.sha256(b"event:SwapEvent").digest()[:8] + yd.b58d(PID) + bytes(96) + struct.pack("<4Q", 10 ** 9, 0, 6 * 10 ** 7, 0)
         + b"\x01" + int(rp * 2 ** 64).to_bytes(16, "little") + (5 * 10 ** 12).to_bytes(16, "little") + struct.pack("<i", -28000)
         + struct.pack("<2Q", 400_000, 0))
    e = yd.parse_event(d, POOL)
    assert e["px"] == pytest.approx(60, rel=1e-6) and e["fee"] == pytest.approx(0.0004)
    assert e["D"] == pytest.approx(5e12 * rp / 2 / 1e6, rel=1e-6)
    assert yd.parse_event(d, dict(POOL, id="921d4b7a".replace("0", "1"))) is None


def test_evento_orca_recupera_la_liquidez():
    L, p0 = 4e12, math.sqrt(60 * 10 ** (6 - 9))
    p1 = p0 * 0.9999
    out = int(L * (p0 - p1))
    d = (hashlib.sha256(b"event:Traded").digest()[:8] + yd.b58d(PID) + b"\x01" + int(p0 * 2 ** 64).to_bytes(16, "little")
         + int(p1 * 2 ** 64).to_bytes(16, "little") + struct.pack("<6Q", 10 ** 8, out, 0, 0, 34_800, 5_200))
    e = yd.parse_event(d, POOL)
    assert e["D"] == pytest.approx(L * p1 / 2 / 1e6, rel=1e-3) and e["fee"] == pytest.approx(0.0004)


