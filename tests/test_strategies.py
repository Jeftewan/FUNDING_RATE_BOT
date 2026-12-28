"""Estudios 2026-12-28: indicadores contra valores a mano y prueba de anticipación (el futuro no cambia la decisión)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _study as ST  # noqa: E402
import equity_carry_study as EQ  # noqa: E402
import tail_hazard_study as TH  # noqa: E402
from analysis import trend_indicators as TI  # noqa: E402


def walk(n=600, seed=3):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = np.r_[100, c[:-1]]
    h, l = np.maximum(o, c) * 1.005, np.minimum(o, c) * 0.995
    return o, h, l, c


def test_indicadores_a_mano():
    h, l, c = np.array([10, 12, 13.0]), np.array([8, 9, 12.0]), np.array([9, 11, 12.5])
    assert TI.true_range(h, l, c).tolist() == [2, 3, 2]
    assert TI.atr(h, l, c, 2).tolist()[1:] == [2.5, 2.25]
    assert TI.rsi(np.array([1, 2, 1, 2.0]), 2)[-1] == pytest.approx(75.0)      # g: .5→.75, p: .5→.25
    hi, lo = TI.donchian_prev(np.arange(5.0), np.arange(5.0) - 1, 3)
    assert (hi[3], lo[3]) == (2, -1)                                            # sin la vela actual
    up = np.arange(1, 80.0)
    assert TI.adx(up + 1, up - 1, up)[-1] == pytest.approx(100)
    assert TI.supertrend(up + 1, up - 1, up)[-1] == 1
    assert TI.supertrend(up[::-1] + 1, up[::-1] - 1, up[::-1])[-1] == -1
    md = TI.mcginley(np.array([10, 11.0]))
    assert md[1] == pytest.approx(10 + 1 / (0.6 * 14 * 1.1 ** 4))


def test_receta_no_mira_el_futuro():
    o, h, l, c = walk()
    full = TI.guide_signal(o, h, l, c)
    cut = TI.guide_signal(*(x[:400] for x in (o, h, l, c)))
    for a, b in zip(full, cut):
        assert np.allclose(a[:400].astype(float), b.astype(float), equal_nan=True)
    assert (full[0] != 0).any()


def test_factores_de_cola_no_miran_el_futuro():
    o, h, l, c = walk(1000)
    a = np.column_stack([np.arange(1000) * 3_600_000.0, o, h, l, c, np.full(1000, 1e5)])
    i = np.array([300, 500])
    x = TH.features_at(a, i)
    b = a.copy()
    b[500:, 1:5] *= 7                                                            # se altera la vela 500 en adelante
    pd.testing.assert_frame_equal(x, TH.features_at(b, i))
    assert x.rng24[0] == pytest.approx((h[276:300].max() / l[276:300].min() - 1) * 100)


def test_etiqueta_de_desplome():
    n = 24 * 12
    a = np.column_stack([np.arange(n) * 3_600_000.0] + [np.full(n, 100.0)] * 4 + [np.ones(n)])
    a[100, 3] = 69.0
    y = TH.crash_label(a, np.array([0, 24, 106, 200]))
    assert y[:3].tolist() == [1, 1, 0]
    assert np.isnan(y[3])                                                        # faltan días y no hubo caída


def test_cartera_un_token_y_cupos():
    d = pd.DataFrame({"sym": ["A", "A", "B", "C"], "t_ms": [0, 1, 1, 2], "out_ms": [10, 5, 10, 10], "net": 1.0,
                      "s": [1, 9, 1, 1]}).sort_values("t_ms")
    tk = ST.book(d.sym.to_numpy(), d.t_ms.to_numpy(), d.out_ms.to_numpy(), np.ones(4), 2, 0)
    assert d.iloc[tk].sym.tolist() == ["A", "B"]


def test_impacto_y_carry_de_acciones():
    assert EQ.impact_bp([[100, 1], [101, 10]], 100) == 0
    assert EQ.impact_bp([[100, 1], [101, 1]], 1e6) == float("inf")
    n = 24 * 120
    ts = np.arange(n) * 3_600_000 + ST.DAY
    d = pd.DataFrame({"P": 100.0, "S": 100.0, "V": 1e6, "f": np.where(np.arange(n) % 8 == 0, 0.01, 0.0)}, index=ts)
    d["neg3"], d["F7"], d["VM"], d["age"] = 0, 0.03 * 365, 24e6, np.arange(n) / 24
    s, ops, dd = EQ.simulate({"X": d}, slots=1, enter=6, leave=1, lev=1, cost=0.4)
    held = (ops.out_ms[0] - ops.t_ms[0]) / ST.DAY
    assert len(ops) == 1 and ops.net[0] == pytest.approx(0.03 * held - 0.4, abs=0.03)
    assert s.sum() == pytest.approx((ops.net[0] + 0.2) / 2, abs=1e-6)            # capital 2x el nocional; falta el cierre


def test_labels_al_corte():
    import ml_recalib_study as MR
    ts = np.arange(200) * 8 * 3_600_000
    r = np.full(200, 0.001)
    r[10:13] = -0.001                                                             # 3 pagos ≤ 0: sale en el 12
    fr = pd.DataFrame({"symbol": "A", "funding_ts": ts, "rate": r})
    df = pd.DataFrame({"symbol": "A", "funding_ts": ts[[2, 20, 190]], "alpha": 0})
    L = MR.Labels(df, fr, 3, 30)
    assert L.exit_ms[0] == ts[12] and L.exit_ms[1] == ts[110] and L.exit_ms[2] > ts[-1]
    fee = MR.ml_v2.FEE_CEX
    net, days, ok = L.at(ts[-1])
    assert net[0] == pytest.approx(0.007 - 0.003 - fee) and net[1] == pytest.approx(0.09 - fee)
    assert ok.tolist() == [True, True, False]                                    # la última tiene < 7 d de vida
    net, days, ok = L.at(ts[50])                                                  # abierta en el corte: solo lo cobrado
    assert net[1] == pytest.approx(0.03 - fee) and days[1] == 10 and ok.tolist() == [True, True, False]


def test_interes_historico():
    import reverse_carry_study as RC
    s = [(0, 0.1), (ST.DAY, 0.3)]
    assert RC.interest(s, ST.DAY // 2, 2 * ST.DAY) == pytest.approx(0.05 + 0.3)
    assert np.isnan(RC.interest([(3 * ST.DAY, 0.1)], 0, 4 * ST.DAY)) and np.isnan(RC.interest([], 0, 1))
