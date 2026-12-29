import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _exec_engine as E  # noqa: E402
import exit_target_study as T  # noqa: E402
import profit_study as PS  # noqa: E402
from analysis import exit_rule as R  # noqa: E402

RULE = {r.name.split()[0]: r for r in T.RULES}


@pytest.mark.parametrize("r", [0.4, 1.0, 2.5])
@pytest.mark.parametrize("b0,b1", [(0.5, -0.3), (0.5, 0.3), (-0.5, 0.3), (-0.5, -0.3)])
def test_precio_es_b0_menos_b1_por_r(b0, b1, r):
    """Spot de entrada 1; el perp cotiza b % sobre el spot. En USD por unidad: b0 − b1·r."""
    usd = R.price_result(1.0, 1 + b0 / 100, r, r * (1 + b1 / 100), fee=0)
    assert usd == pytest.approx(b0 - b1 * r)
    if b0 > 0 > b1:
        assert usd > 0
    if b0 < 0 < b1:
        assert usd < 0                                  # entrar con el spot caro y salir con el perp caro: siempre pierde


def test_result_at_basis_coincide_con_el_precio():
    assert R.result_at_basis(1.0, 1.01, 2.0, 0.5) == pytest.approx(R.price_result(1.0, 1.01, 2.01, 2.0))


def test_alcanzable_p90_y_minimo_de_lecturas():
    assert R.reachable([0.1] * 11) is None
    assert R.reachable([None, float("nan")] + [0.1] * 12) == pytest.approx(0.1)
    assert R.reachable([9.0] * 50 + list(np.linspace(0, 1, 72))) == pytest.approx(0.9)   # solo las últimas 72


def test_freno_cobra_pagos_negativos_y_cupo_ocioso():
    d = 86_400
    assert R.brake([(0, -0.1), (d, -0.2)], signal_ts=0, now=2 * d) == pytest.approx(0.2 + 2 * R.IDLE_DAILY)
    assert R.brake([(0, 0.1), (d, 0.1)], 0, 2 * d) == 0                  # si cobra, no cede
    assert R.brake([(0, 0.0), (d, 0.1), (5 * d, -1)], 0, 3 * d) == pytest.approx(R.IDLE_DAILY)   # ignora pagos futuros


def test_objetivo_no_exige_mas_de_lo_que_ofrece_el_token():
    assert R.exit_target(0.04, 0.5, 0.0) == pytest.approx(0.04)
    assert R.exit_target(0.04, -0.6, 0.1) == pytest.approx(-0.7)
    assert R.exit_target(0.04, None, 0.0) == pytest.approx(0.04)


POS = {"spot_entry_price": 1.0, "entry_price": 0.995, "spot_qty": 100.0, "perp_qty": 100.0}


def test_aviso_de_cierre_cuadra_con_las_dos_piernas_y_su_punto_neutro():
    d = R.close_now(POS, 2.0, 2.0)
    assert d["price_usd"] == pytest.approx(d["spot_usd"] + d["perp_usd"], abs=1e-3)
    assert d["price_usd"] < 0 < d["basis_even"]
    even = R.close_now(POS, 2.0 * (1 + d["basis_even"] / 100), 2.0)
    assert even["price_usd"] == pytest.approx(0, abs=0.02)


def test_aviso_de_cierre_suma_lo_realizado_y_calla_sin_datos():
    base = R.close_now(POS, 2.0, 2.0)["price_usd"]
    assert R.close_now({**POS, "realized_price_pnl": 5}, 2.0, 2.0)["price_usd"] == pytest.approx(base + 5)
    assert R.close_now({**POS, "spot_entry_price": None}, 2.0, 2.0) is None
    assert R.close_now(POS, None, 2.0) is None


def _ctx(seed=1, n=60_000, slope=2e-4, rate=lambda i: 0.0001):
    g = np.random.default_rng(seed)
    p = np.exp(np.cumsum(g.normal(0, 2e-4, n)))
    b = np.zeros(n)
    for i in range(1, n):
        b[i] = 0.99 * b[i - 1] + g.normal(0, 5e-4)
    s = p * (1 + b)
    ts = np.arange(n, dtype=np.int64) * 60_000
    f = np.arange(0, n, 480)
    rates = np.array([rate(i) for i in range(len(f))])
    fund = (ts[f], rates, np.full(len(f), 8.0))
    d = {"ts": ts, "po": p, "ph": p, "pl": p, "pc": p, "mh": p, "sh": s, "sl": s * 0.9999, "sc": s}
    return T.Ctx(E.Sym("X", d, fund, (0.05, slope)), rates * 100)


def test_s0_reproduce_el_motor_vigente():
    C = _ctx()
    var = PS.Var("p", T.POL[None], k_neg=3, rebal=T.REBAL, mtm=True)
    a = [PS.lifecycle(C.S, t, T.USD, var, 14_400) for t in range(11_000, 30_000, 900)]
    b = [T.lifecycle(C, t, 14_400, RULE["S0"]) for t in range(11_000, 30_000, 900)]
    ok = [(x, y) for x, y in zip(a, b) if x["frac"] > 0]
    assert len(ok) > 10
    d = np.array([y["net"] - x["net"] for x, y in ok])
    assert np.median(np.abs(d)) < 0.02 and np.abs(d).max() < 0.15


def test_s1_y_s2_no_cierran_por_debajo_de_lo_exigido():
    C = _ctx()
    for t in range(11_000, 25_000, 1500):
        s0, s1 = (T.lifecycle(C, t, 10_000, RULE[k]) for k in ("S0", "S1"))
        if s1["case"] == 1 and s1["frac"] and s1["wait"] < T.MAX_WAIT:
            assert s1["price"] > -0.25                   # el llenado va una vela detrás de la lectura
        assert s1["t_out"] >= s1["t_in"] and s0["frac"] == s1["frac"]


@pytest.mark.parametrize("name", ["S0", "T1", "S1", "S2", "S3", "N1"])
def test_lo_que_pasa_despues_de_salir_no_cambia_la_decision(name):
    rate = lambda i: 0.0001 if i < 40 else -0.0001  # noqa: E731
    A, B = _ctx(rate=rate), _ctx(rate=rate)
    t = next(t for t in range(11_000, 20_000, 360) if T.lifecycle(A, t, 9_000, RULE[name])["frac"] == 1)
    x = T.lifecycle(A, t, 9_000, RULE[name])
    cut = x["t_out"] + 1
    S = B.S
    d = {"ts": S.ts, **{k: getattr(S, k).copy() for k in ("po", "ph", "pl", "pc", "mh", "sc")}}
    d["sh"], d["sl"] = d["sc"].copy(), d["sc"] * 0.9999
    for k in ("po", "ph", "pl", "pc", "mh"):
        d[k][cut:] *= 1.5
    d["sc"][cut:] *= 0.7
    rates = np.array([rate(i) for i in range(len(S.f_ts))])
    Z = T.Ctx(E.Sym("X", d, (S.f_ts, rates, np.full(len(rates), 8.0)), (0.05, 2e-4)), rates * 100)
    y = T.lifecycle(Z, t, 9_000, RULE[name])
    assert y["t_out"] == x["t_out"] and y["net"] == pytest.approx(x["net"], abs=1e-6)


def test_freno_por_minuto_igual_que_la_funcion_de_produccion():
    rate = lambda i: (-0.0005 if i % 3 else 0.0002)  # noqa: E731
    C = _ctx(rate=rate)
    pays = [(t / 1000, rate(i) * 100) for i, t in enumerate(C.S.f_ts)]
    sig, now = 10_123, 14_777
    given = C.paid[now] - C.paid[sig] + C.idle[now] - C.idle[sig]
    assert given == pytest.approx(R.brake(pays, sig * 60, now * 60), abs=1e-3)


# ── Zona favorable en producción ────────────────────────────────────────
def test_precio_minimo_de_venta_deja_el_total_en_cero():
    pos = {**POS, "realized_price_pnl": -3.0}
    px = R.min_sell_price(pos, 2.0)
    assert R.close_now(pos, px, 2.0)["price_usd"] == pytest.approx(0, abs=1e-3)
    assert R.min_sell_price({**POS, "perp_qty": 0}, 2.0) is None


def test_piso_de_compra_cubre_las_dos_comisiones():
    bid = 1.5
    spot = R.max_buy_price(bid)
    assert (bid / spot - 1) * 100 == pytest.approx(R.ENTRY_FLOOR)
    # vendido el perp y recomprado a basis 0, el precio no pierde: el piso paga ambas comisiones
    assert R.price_result(spot, bid * (1 - R.PERP_FEE / 100), spot, spot) == pytest.approx(0, abs=1e-3)


@pytest.mark.parametrize("b0", [-0.3, 0.1, 0.5])
def test_venta_del_spot_en_el_sl_no_pierde_y_se_acota(b0):
    pe, sl = 1 + b0 / 100, 1.72
    px = R.sl_spot(1.0, pe, sl)
    assert R.price_result(1.0, pe, px, sl * (1 + R.SL_SLIP / 100)) == pytest.approx(0, abs=1e-9)
    assert sl * 0.995 <= px <= sl * 1.01
    assert R.sl_spot(1.0, 1.2, sl) == pytest.approx(sl * 0.995)        # entrada muy buena: no regala más de 0,5 %
    assert R.sl_spot(1.2, 1.0, sl) == pytest.approx(sl * 1.01)         # entrada muy mala: tope para que llegue a llenar


def test_la_zona_solo_rige_si_se_entro_con_el_perp_encima(monkeypatch):
    pos = {"spot_entry_price": 1.0, "entry_price": 1.002, "spot_qty": 10, "perp_qty": 10}
    assert R.applies(pos)
    assert not R.applies({**pos, "entry_price": 0.998}) and not R.applies({**pos, "perp_qty": 0})
    monkeypatch.setenv("ZONE_RULES", "0")
    assert not R.applies(pos)
