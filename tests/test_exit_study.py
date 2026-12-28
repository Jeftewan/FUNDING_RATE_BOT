import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import exit_study as X  # noqa: E402
import profit_study as PS  # noqa: E402
from tests.test_exec_engine_adl import _sym  # noqa: E402

V = PS.Var("d", replace(PS.BASE_POL, wait=False, adl_drop=0.30))


def _path(after):
    """Precio 1 → 0,5 en 30 min y luego sigue `after` (perp = spot, funding 0)."""
    p = np.r_[np.ones(2000), np.linspace(1, 0.5, 30), np.linspace(0.5, after, 400), np.full(20000, after)]
    return _sym(p, p)


def _net(S, **k):
    return PS.lifecycle(S, 1900, 1000.0, replace(V, **k), 3000)


@pytest.mark.parametrize("after", [0.25, 0.5, 0.9])
def test_reabrir_inmuniza_del_precio_posterior(after):
    """Cubierto otra vez, lo que haga el precio después ya no cambia el resultado (salvo comisiones)."""
    S = _path(after)
    hold = _net(S, adl_mode="hold")
    assert hold["case"] == 6
    ref = _net(_path(0.5), adl_mode="hold")
    if after <= 0.5:                                  # si sube, el SL del short nuevo puede saltar
        assert hold["net"] == pytest.approx(ref["net"], abs=0.6)


def test_reabrir_gana_a_vender_solo_si_cambia_algo():
    S = _path(0.5)
    assert _net(S)["case"] == 5
    assert _net(S, adl_mode="exit")["t_out"] <= _net(S, adl_mode="hold")["t_out"]


def test_segundo_adl_solo_si_el_desplome_sigue():
    assert _net(_path(0.25), adl_mode="hold", adl_again=True)["t_out"] < _net(_path(0.25), adl_mode="hold")["t_out"]
    assert _net(_path(0.5), adl_mode="hold", adl_again=True) == _net(_path(0.5), adl_mode="hold")


def _wide():
    n = 60
    t = X.ST.Q0 + np.arange(n) * X.ST.DAY // 2
    w = pd.DataFrame({"sym": [f"T{i % 7}" for i in range(n)], "t_ms": t, "p_prod": 10.0 + np.arange(n) % 5, "P": 0.01,
                      "net0": 1.0, "net1": -20.0, "net2": -30.0, "case0": 1, "case1": np.where(np.arange(n) % 3 == 0, 5, 1)})
    for k in "012":
        w["out_ms" + k] = t + 3 * X.ST.DAY
    w["net1"] = np.where(w.case1 == 5, w.net1, w.net0)
    w["net2"] = np.where(w.case1 == 5, w.net2, w.net0)
    w["adl"] = w.case1 == 5
    return w, {(s, a): int(a // X.ST.DAY) for s, a in zip(w.sym, w.t_ms)}


def test_mezcla_en_los_extremos_reproduce_cada_motor():
    w, ref = _wide()
    ev = X.events(w, ref)
    assert (X.draw(w, ev, 0.0, 0)[0] == w.net0).all()
    assert (X.draw(w, ev, 1.0, 0)[0] == w.net2).all()          # p = 1: también el segundo ADL
    m = np.mean([X.draw(w, ev, 0.22, r)[2][w.adl].mean() for r in range(400)])
    assert m == pytest.approx(0.22, abs=0.03)


def test_veda_y_tope_por_token():
    t = np.arange(6, dtype=np.int64) * X.ST.DAY
    sym, out = np.array(["A"] * 6), t + 1
    net, bad = np.array([-9.0, 1, 1, 1, 1, 1]), np.zeros(6, bool)
    took = lambda rule: [i for i, _ in X.portfolio(t, sym, out, net, bad, 0, rule)]  # noqa: E731
    assert took((0, 0, 0)) == list(range(6))
    assert took((3, 0, 0)) == [0, 4, 5]
    assert took((0, 2, 0)) == [0, 1]
    assert [z for _, z in X.portfolio(t, sym, out, net, bad, 0, (0, 0, 0.5))] == [1.0] + [0.5] * 5
