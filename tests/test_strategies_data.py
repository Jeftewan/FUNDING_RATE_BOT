"""Datos y etiquetas de los estudios 2026-12-28: velas, meses parciales, salida al 3.er pago, censura."""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import _bars as B  # noqa: E402
import binance_dataset as BD  # noqa: E402
import ml_v2  # noqa: E402


def test_resample_agrega_y_descarta_la_incompleta():
    ts = np.arange(9) * B.H
    a = np.column_stack([ts, np.arange(9) + 1, np.arange(9) + 10, np.arange(9) - 5, np.arange(9) + 2, np.ones(9)])
    r = B.resample(a.astype(float), 4)
    assert len(r) == 2                                   # la tercera vela de 4 h solo tiene 1 h
    assert r[1].tolist() == [4 * B.H, 5, 17, -1, 9, 4]


def test_mes_bajado_antes_de_cerrar_es_viejo(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("1")
    os.utime(f, (datetime(2026, 11, 26, tzinfo=timezone.utc).timestamp(),) * 2)
    assert BD._stale(f, "2026-11") and not BD._stale(f, "2026-10")
    os.utime(f, (datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp(),) * 2)
    assert not BD._stale(f, "2026-12")


def test_label_sale_al_tercer_pago_sin_cobrar():
    r = [1, 1, 1, -1, -1, 1, -1, -1, -1, 1, 1]
    fr = pd.DataFrame({"symbol": "X", "rate": np.array(r) / 1000, "interval_hours": 8,
                       "funding_ts": np.arange(len(r)) * 8 * B.H})
    x = ml_v2.h30_labels(fr)
    assert x.hold_H30[0] == pytest.approx(8 * 8 / 24)    # el tercero seguido es el índice 8
    assert x.fund_H30[0] == pytest.approx(sum(r[1:9]) / 1000)
    assert np.isnan(x.fund_H30[7])                       # la serie termina sin salida


def test_entrenamiento_solo_usa_labels_ya_cerrados():
    t = pd.date_range("2026-10-01", periods=40, tz="UTC")
    df = pd.DataFrame({"t": t, "hold_days": 10.0})
    end = pd.Timestamp("2026-11-01", tz="UTC")
    tr = ml_v2.train_slice(df, end, "all")
    assert (tr.t + pd.Timedelta(days=10)).max() < end - pd.Timedelta(days=1)
