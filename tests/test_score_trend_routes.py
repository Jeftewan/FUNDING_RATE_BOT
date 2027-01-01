"""Tendencia del score en la API: antes fallaba en silencio por un nombre sin definir."""
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from flask import Flask
from flask_login import LoginManager

from api.routes import init_routes
from core.database import db
from core.db_models import ScoreSnapshot, User


@pytest.fixture
def api():
    a = Flask(__name__)
    a.config.update(SQLALCHEMY_DATABASE_URI="sqlite://", SQLALCHEMY_TRACK_MODIFICATIONS=False, SECRET_KEY="x")
    db.init_app(a)
    lm = LoginManager(a)
    lm.user_loader(lambda i: db.session.get(User, int(i)))
    opps = [{"symbol": "AAAUSDT", "exchange": "Binance"}, {"symbol": "NEWUSDT", "exchange": "Binance"}]
    state = SimpleNamespace(lock=threading.RLock(), state={"opportunities": opps})
    init_routes(a, state, SimpleNamespace(start=lambda: None), SimpleNamespace(), db_enabled=True)
    with a.app_context():
        db.create_all()
        db.session.add(User(id=1, email="u@x.co", password_hash="x"))
        t0 = datetime.now(timezone.utc)
        for i, s in enumerate((50, 52, 70, 74)):
            db.session.add(ScoreSnapshot(symbol="AAAUSDT", exchange="Binance", score=s, captured_at=t0 + timedelta(hours=i)))
        db.session.commit()
    c = a.test_client()
    with c.session_transaction() as s:
        s["_user_id"], s["_fresh"] = "1", True
    return a, c


def test_oportunidades_traen_tendencia(api):
    a, c = api
    con, sin = c.get("/api/opportunities").json["opportunities"]
    assert (con["score_trend"], con["score_avg"], con["score_delta"]) == ("rising", 61.5, 24)
    assert "score_trend" not in sin


def test_oportunidades_siguen_si_falla_la_base(api, monkeypatch):
    from core.db_persistence import DBPersistence

    def falla(*_):
        raise RuntimeError("sin base")
    monkeypatch.setattr(DBPersistence, "get_score_trends_batch", falla)
    assert len(api[1].get("/api/opportunities").json["opportunities"]) == 2


def test_historial_del_score_y_sesion(api):
    a, c = api
    r = c.get("/api/score_history/AAAUSDT/Binance").json
    assert r["scores"] == [50, 52, 70, 74] and r["trend"] == "rising" and "error" not in r
    assert a.test_client().get("/api/score_history/AAAUSDT/Binance").status_code == 401
