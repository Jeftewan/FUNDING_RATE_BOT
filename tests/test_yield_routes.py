"""Rutas del módulo Yield: cada usuario ve y toca solo lo suyo, y nada se activa sin llaves ni confirmación."""
import pytest
from flask import Flask
from solders.keypair import Keypair

from api.yield_routes import init_yield_routes
from core.database import db
from core.db_models import User, UserExchangeKey, UserWallet, YieldAccount, YieldLedger, YieldPool, YieldPosition
from yieldfarm.engine import paper_accounts, perps_in_use


@pytest.fixture
def api(monkeypatch):
    from cryptography.fernet import Fernet
    from core import encryption
    monkeypatch.setenv("FERNET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(encryption, "_fernet", None, raising=False)
    a = Flask(__name__)
    a.config.update(SQLALCHEMY_DATABASE_URI="sqlite://", SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(a)
    who = {"uid": 1}
    init_yield_routes(a, lambda f: f, lambda: who["uid"], lambda: None, None)
    with a.app_context():
        db.create_all()
        for i in (1, 2):
            db.session.add(User(id=i, email=f"u{i}@x.co", password_hash="x"))
        db.session.add(YieldPool(id="P1", venue="orca", sym="AAAx", mint="M1", perp="AAAUSDT", signal={"g": [1.9] * 9, "fee_day": 10}, meta={"tvl": 1000}, swap_cost=.001))
        db.session.commit()
        paper_accounts()
        yield a.test_client(), who


def real(uid, status="on"):
    a = YieldAccount(user_id=uid, kind="real", rule="C1", status=status, config={}, state={})
    db.session.add(a)
    db.session.commit()
    p = YieldPosition(account_id=a.id, pool_id="P1", sym="AAAx", perp="AAAUSDT", venue="orca", status="open", opened_at=1, size_usd=250, capital_usd=300, short_qty=1, live={"pnl": 1.5, "pp": 100}, steps=[], entry={})
    db.session.add(p)
    db.session.commit()
    db.session.add(YieldLedger(account_id=a.id, position_id=p.id, ts=1, kind="swap", usd=-125, ref="sig"))
    db.session.commit()
    return a, p


def test_activar_exige_llaves_wallet_y_confirmacion(api):
    c, _ = api
    assert "Binance" in c.post("/api/yield/activate", json={"confirm": "ACTIVAR"}).json["msg"]
    db.session.add(UserExchangeKey(user_id=1, exchange_name="Binance", api_key_encrypted="x", api_secret_encrypted="x"))
    db.session.commit()
    assert "wallet" in c.post("/api/yield/activate", json={"confirm": "ACTIVAR"}).json["msg"]
    key = str(Keypair())
    assert c.post("/api/yield/wallet", json={"private_key": key}).status_code == 400              # sin aceptar el riesgo
    assert c.post("/api/yield/wallet", json={"private_key": "zzz", "accept_risk": True}).status_code == 400
    r = c.post("/api/yield/wallet", json={"private_key": key, "accept_risk": True})
    assert r.json["ok"] and key not in r.text and key not in UserWallet.query.one().pk_encrypted
    assert "ACTIVAR" in c.post("/api/yield/activate", json={}).json["msg"]
    assert c.post("/api/yield/activate", json={"confirm": "activar"}).json["real"]["status"] == "on"
    assert key not in c.get("/api/yield/summary").text
    assert c.post("/api/yield/pause").json["real"]["status"] == "paused"


def test_apagado_en_el_servidor(api, monkeypatch):
    monkeypatch.setenv("YIELD_REAL", "0")
    assert "apagada" in api[0].post("/api/yield/activate", json={"confirm": "ACTIVAR"}).json["msg"]


def test_cada_usuario_toca_solo_lo_suyo(api):
    c, who = api
    a, p = real(1)
    who["uid"] = 2
    assert c.post(f"/api/yield/positions/{p.id}/close").status_code == 404
    assert c.get(f"/api/yield/positions/{p.id}").status_code == 404
    assert c.get("/api/yield/positions").json["open"] == [] and c.get("/api/yield/ledger").json["rows"] == []
    who["uid"] = 1
    assert c.get("/api/yield/positions").json["open"][0]["sym"] == "AAAx" and len(c.get("/api/yield/ledger").json["rows"]) == 1
    assert c.get(f"/api/yield/positions/{p.id}").json["close_cost"] > 0
    assert perps_in_use(1) == {"AAAUSDT"} and perps_in_use(2) == set()
    assert c.post(f"/api/yield/positions/{p.id}/close").json["ok"] and YieldPosition.query.one().status == "closing"
    assert c.post(f"/api/yield/positions/{p.id}/close").status_code == 400                        # no se pide dos veces


def test_wallet_no_se_cambia_con_posiciones_y_papel_no_se_cierra(api):
    c, _ = api
    a, p = real(1)
    assert c.delete("/api/yield/wallet").status_code == 400
    p.account_id = YieldAccount.query.filter_by(kind="paper").first().id
    db.session.commit()
    assert c.post(f"/api/yield/positions/{p.id}/close").status_code == 404


def test_limites_de_configuracion(api):
    c, _ = api
    for bad in ({"max_position": 10}, {"max_position": "x"}, {"max_positions": 9}, {"max_position": float("nan")}):
        assert c.post("/api/yield/config", json=bad).status_code == 400
    assert c.post("/api/yield/config", json={"max_position": 400, "lend": False}).json["real"]["config"]["max_position"] == 400


def test_pausa_con_cierre_y_lectura_de_pools(api):
    c, _ = api
    real(1)
    assert "Cerrando 1" in c.post("/api/yield/pause", json={"close_all": True}).json["msg"]
    r = c.get("/api/yield/pools").json["pools"][0]
    assert r["sym"] == "AAAx" and r["ok"] is False and r["apr_pool"] == pytest.approx(3.65)
    assert c.get("/api/yield/pools/P1").json["ok"] and c.get("/api/yield/pools/nada").status_code == 404
    assert c.get("/api/yield/summary").json["real"]["pnl"] == pytest.approx(1.5)
