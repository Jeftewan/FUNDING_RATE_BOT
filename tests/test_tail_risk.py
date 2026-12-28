import math
import sys
import types
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from analysis import tail_risk as TR  # noqa: E402
from analysis.arbitrage import ArbitrageScanner  # noqa: E402

H = TR.HOUR_MS


def _bars(n=400, seed=1):
    r = np.random.default_rng(seed)
    c = np.exp(np.cumsum(r.normal(0, 0.03, n)))
    h, lo = c * (1 + r.random(n) * .03), c * (1 - r.random(n) * .03)
    ts = np.arange(n) * H + 1_700_000_000_000 // H * H
    return np.column_stack([ts, c, h, lo, c, r.random(n) * 1e6])          # ts, o, h, l, c, vol USD


@pytest.mark.parametrize("seed", range(5))
def test_factores_iguales_a_los_del_estudio(seed):
    import tail_hazard_study as TH
    a, i = _bars(seed=seed), 390
    ref = TH.features_at(a, np.array([i])).iloc[0]
    now = int(a[i, 0]) + 1234                                             # dentro de la vela i, aún abierta
    got = TR.price_features(a[i - 169:i + 1][:, [0, 2, 3, 4, 5]].tolist(), int(a[0, 0]), now)
    for k, v in got.items():
        assert v == pytest.approx(ref[k], rel=1e-9), k


def test_la_vela_en_curso_no_se_usa():
    a = _bars()
    now = int(a[390, 0]) + 5
    b = a.copy()
    b[390:, 1:] *= 9
    f = lambda x: TR.price_features(x[200:391][:, [0, 2, 3, 4, 5]].tolist(), 1, now)  # noqa: E731
    assert f(a) == f(b)


def test_probabilidad_igual_a_sklearn_y_descuento():
    m = TR._load()
    f = {k: mu + sd for k, mu, sd in zip(m["feats"], m["mu"], m["sd"])}
    x = (np.clip([f[k] for k in m["feats"]], m["lo"], m["hi"]) - m["mu"]) / m["sd"]
    assert TR.probability(f) == pytest.approx(1 / (1 + math.exp(-(m["b0"] + x @ np.array(m["coef"])))))
    assert m["penalty"] == pytest.approx(0.22 * 40 * 52, abs=1e-3)
    assert TR.discounted(30.0, 0.02) == pytest.approx(30 - m["penalty"] * 0.02)


def _scan(monkeypatch, bars, venue="bsc", pred=30.0, on="1"):
    monkeypatch.setenv("TAIL_PENALTY", on)
    TR._cache.clear()
    calls = []

    def fetch(sym, n):
        calls.append(sym)
        if bars is None:
            raise RuntimeError("sin red")
        return bars, 1

    s = ArbitrageScanner(types.SimpleNamespace(hourly_bars=fetch), types.SimpleNamespace(DEFI_EXCHANGES=[]))
    fr = types.SimpleNamespace(symbol="X", exchange="Binance", payments_per_day=6)
    monkeypatch.setattr(TR.time, "time", lambda: (_bars()[390, 0] + 5) / 1000)
    return s._crash_risk(fr, venue, pred, [0.0001] * 10), s._crash_risk(fr, venue, pred, [0.0001] * 10), calls


def test_solo_alpha_con_prediccion_positiva_y_encendido(monkeypatch):
    ok = _bars()[200:391][:, [0, 2, 3, 4, 5]].tolist()
    r, again, calls = _scan(monkeypatch, ok)
    assert 0 < r[0] < 1 and r[1] < 30 and r == again and calls == ["X"]   # una consulta por hora
    for k in ({"venue": "cex"}, {"pred": -1.0}, {"pred": None}, {"on": "0"}):
        r, _, calls = _scan(monkeypatch, ok, **k)
        assert r == (None, None, False) and not calls


def test_encendido_por_defecto(monkeypatch):
    monkeypatch.delenv("TAIL_PENALTY", raising=False)
    assert TR.enabled() is True


def test_sin_velas_no_falla_y_se_marca(monkeypatch):
    r, _, calls = _scan(monkeypatch, None)
    assert r == (None, None, True) and len(calls) == 1


def test_velas_del_manager_con_el_mercado_ya_recortado():
    """`_ensure_markets` borra `info`: la fecha de listado sale de `created` (fallo visto en un escaneo real)."""
    from exchanges.manager import ExchangeManager
    m = {"id": "XUSDT", "created": 1_600_000_000_000, "info": {}}
    raw = [["1700000000000", "1", "1.2", "0.9", "1.1", "5", "1700003599999", "5.5", "3", "0", "0", "0"]]
    ex = types.SimpleNamespace(markets={"X/USDT:USDT": m}, market=lambda p: m, fapiPublicGetKlines=lambda q: raw)
    em = ExchangeManager.__new__(ExchangeManager)
    em._exchanges = {"binance": ex}
    assert em.hourly_bars("X", 170) == ([[1700000000000, 1.2, 0.9, 1.1, 5.5]], 1_600_000_000_000)
