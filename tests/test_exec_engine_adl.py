import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _exec_engine as E  # noqa: E402


def _sym(perp, spot):
    n = len(perp)
    ts = np.arange(n, dtype=np.int64) * 60_000
    p = np.asarray(perp, float)
    s = np.asarray(spot, float)
    d = {"ts": ts, "po": p, "ph": p, "pl": p, "pc": p, "mh": p, "sh": s, "sl": s * 0.999, "sc": s}
    funding = (np.array([0], np.int64), np.array([0.0]), np.array([8.0]))
    return E.Sym("X", d, funding, (0.1, 0.0))


def _crash(n=1000, at=600, to=0.4, spot_lag=0.7):
    """Plano en 1.0 y desplome lineal en 60 min hasta `to`; el on-chain cae más (`spot_lag` del perp)."""
    perp = np.ones(n)
    perp[at:at + 60] = np.linspace(1.0, to, 60)
    perp[at + 60:] = to
    spot = perp.copy()
    spot[at:] = perp[at:] * spot_lag
    return perp, spot


def test_adl_dispara_y_vende_el_spot_desnudo():
    S = _sym(*_crash())
    pol = E.Pol("t", adl_drop=0.4, adl_win=240)
    val, j, case = E.protect(S, 10, S.n - 1, 1.0, 1.0, 1000.0, pol, 1.0)
    assert case == "D"
    # short cerrado en el umbral 0.6; spot vendido al on-chain (≤ 0.42) → pérdida ≥ 18 % del nocional
    assert val < -0.18


def test_sin_adl_el_motor_v1_no_cambia():
    S = _sym(*_crash())
    assert E.protect(S, 10, S.n - 1, 1.0, 1.0, 1000.0, E.Pol("t"), 1.0) is None


def test_sin_desplome_no_hay_adl():
    perp = np.r_[np.ones(500), np.linspace(1.0, 0.8, 500)]   # −20 % lento: no llega al umbral
    S = _sym(perp, perp)
    assert E.protect(S, 10, S.n - 1, 1.0, 1.0, 1000.0, E.Pol("t", adl_drop=0.4), 1.0) is None


@pytest.mark.parametrize("drop,fires", [(0.3, True), (0.5, True), (0.7, False)])
def test_sensibilidad_del_umbral(drop, fires):
    S = _sym(*_crash(to=0.4))
    ev = E.protect(S, 10, S.n - 1, 1.0, 1.0, 1000.0, E.Pol("t", adl_drop=drop), 1.0)
    assert (ev is not None and ev[2] == "D") == fires
