import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import extremes_study as X  # noqa: E402


def _bars(path):
    """[ts, o, h, l, c] horarias con o = c previo, h/l = max/min(o, c)."""
    c = np.asarray(path, float)
    o = np.r_[c[0], c[:-1]]
    ts = np.arange(len(c)) * 3_600_000
    return np.c_[ts, o, np.maximum(o, c), np.minimum(o, c), c]


def test_long_take_y_stop():
    up = _bars(np.r_[np.full(5, 100.0), np.linspace(100, 140, 20)])
    assert X.simulate(up, 0, 1, 15, 30, 14)[2] == "take"
    down = _bars(np.r_[np.full(5, 100.0), np.linspace(100, 80, 20)])
    g, _, why = X.simulate(down, 0, 1, 15, 30, 14)
    assert why == "stop" and g == -15


def test_short_gana_con_la_caida_y_stop_primero_en_misma_vela():
    down = _bars(np.r_[np.full(5, 100.0), np.linspace(100, 60, 10)])
    assert X.simulate(down, 0, -1, 15, 30, 14)[2] == "take"
    b = np.array([[0, 100, 120, 60, 100.0]] + [[3_600_000 * k, 100, 100, 100, 100.0] for k in range(1, 30)])
    assert X.simulate(b, 0, -1, 15, 30, 14)[2] == "stop"     # misma vela: se asume el stop


def test_eventos_cuentan_el_dia_de_la_racha():
    days = pd.date_range("2024-01-01", periods=6, freq="D")
    fr = pd.DataFrame({"symbol": "X", "day": days, "daily": [0.1, 0.5, 0.6, 0.7, 0.1, 0.4]})
    e = X.events(fr)
    assert list(e.k) == [1, 2, 3, 1]
