"""Registro de préstamo de margin: filas correctas, una foto por hora y apagado por defecto."""
import types

import pytest
from flask import Flask

from core import db_models  # noqa: F401 — registra las tablas antes de create_all
from core.database import db
from exchanges import margin_recorder as mr

PREMIUM = [{"symbol": "AAAUSDT", "lastFundingRate": "-0.0005", "markPrice": "2"},
           {"symbol": "BBBUSDT", "lastFundingRate": "0.0001", "markPrice": "1"},     # funding positivo: fuera
           {"symbol": "CCCUSDT", "lastFundingRate": "-0.001", "markPrice": "3"},     # sin margin: fuera
           {"symbol": "DDDUSDT", "lastFundingRate": "-0.002", "markPrice": "5"}]
DATA = {mr.INVENTORY_URL: {"assets": {"AAA": 1000, "BBB": 9, "DDD": 0}},
        mr.RATES_URL: [{"assetName": "AAA", "specs": [{"vipLevel": "1", "dailyInterestRate": "0.9"},
                                                      {"vipLevel": "0", "dailyInterestRate": "0.001"}]}]}


@pytest.fixture
def app():
    a = Flask(__name__)
    a.config.update(SQLALCHEMY_DATABASE_URI="sqlite://", SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(a)
    with a.app_context():
        db.create_all()
        yield a


def test_filas_y_una_foto_por_hora(app):
    from core.db_models import MarginInventorySnapshot as M
    em = types.SimpleNamespace(get_exchange=lambda _: types.SimpleNamespace(fapiPublicGetPremiumIndex=lambda: PREMIUM))
    now = 1_798_000_000
    db.session.add(M(symbol="OLD", ts_hour=now - 200 * 86400))
    db.session.commit()
    assert mr.record(db, em, now, DATA.get) == 2
    assert mr.record(db, em, now + 60, DATA.get) == 0                              # misma hora: no duplica
    got = {m.symbol: (m.borrowable_usd, m.daily_interest) for m in M.query.all()}
    assert got == {"AAA": (2000.0, 0.001), "DDD": (0.0, None)}                     # inventario 0 también se guarda


def test_apagado_por_defecto(monkeypatch):
    monkeypatch.delenv("MARGIN_RECORD", raising=False)
    assert not mr.enabled()
    monkeypatch.setenv("MARGIN_RECORD", "1")
    assert mr.enabled()
