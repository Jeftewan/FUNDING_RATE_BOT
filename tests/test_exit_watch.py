"""Vigilante de salida: cuándo avisa, qué dice y qué lanza el botón (sin red)."""
import time
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from execution import exit_watch as W
from execution import jobs as J
from notifications import tg_actions as tga
from tests.test_jobs import env  # noqa: F401  (fixture)
from tests.test_onchain_execution import _armed, _pos, _status
from tests.test_tg_actions import _update, tenv  # noqa: F401  (fixture)

GOOD = {"basis_pct": 0.3, "px": 2.006, "perp": 1.999}
BAD = {"basis_pct": -0.6, "px": 1.988, "perp": 1.999}


@pytest.fixture
def watch(env, monkeypatch):  # noqa: F811
    app, runner, _, uid = env
    pid = _pos(app, uid, entry_price=2.004, spot_entry_price=2.0, earned_real=3.0, entry_fees_real=0.4)
    w = W.ExitWatcher(runner)
    w.reads, w.alerts, w.cur = [GOOD], [], {"fr": 0.0005, "ih": 8, "mins_next": 30}
    monkeypatch.setattr(w, "_read", lambda uid_, pos: w.reads.pop(0) if len(w.reads) > 1 else w.reads[0])
    monkeypatch.setattr(w, "_market", lambda pos: w.cur)
    monkeypatch.setattr(w, "_alert", lambda uid_, pos, text, lvl: w.alerts.append((lvl, text)))
    w.pid = pid
    return w


def test_avisa_tras_tres_lecturas_seguidas_y_una_sola_vez(watch):
    watch.reads = [GOOD, GOOD, BAD, GOOD, GOOD, GOOD]
    for _ in range(5):
        watch.tick()
    assert not watch.alerts                              # un corte reinicia la cuenta
    for _ in range(10):
        watch.tick()
    assert len(watch.alerts) == 1


def test_repite_solo_si_mejora(watch):
    for _ in range(4):
        watch.tick()
    watch.reads = [{**GOOD, "basis_pct": 0.4, "px": 2.008}]
    watch.tick()
    assert len(watch.alerts) == 1
    watch.reads = [{**GOOD, "basis_pct": 0.7, "px": 2.014}]
    watch.tick()
    assert len(watch.alerts) == 2


def test_no_avisa_con_un_cierre_en_espera(watch, env):  # noqa: F811
    app, _, _, uid = env
    _armed(app, uid, kind="close", position_id=watch.pid)
    for _ in range(5):
        watch.tick()
    assert not watch.alerts


def test_un_error_de_lectura_no_tumba_el_ciclo(watch, monkeypatch):
    monkeypatch.setattr(watch, "_read", MagicMock(side_effect=RuntimeError("429")))
    watch.tick()
    assert not watch.alerts


def test_nivel_segun_los_pagos():
    assert W.level([-1e-4, 0.0], -1e-5, 2) == "green"
    assert W.level([1e-4, -1e-4], -1e-5, 2) == "yellow"
    assert W.level([-1e-4, -1e-4], 1e-5, 2) == "yellow"
    assert W.level([-1e-4, -1e-4], None, 2) == "yellow"


def test_el_mensaje_cuadra():
    pos = {"entry_price": 2.004, "spot_entry_price": 2.0, "spot_qty": 100, "perp_qty": 100, "earned_real": 3.0}
    from analysis import exit_rule as R
    out = R.close_now(pos, 2.006, 2.0)
    now = datetime(2026, 12, 29, 20, 5, tzinfo=timezone.utc)
    txt = W.message(pos, out, {"fr": 0.0005, "ih": 8, "mins_next": 30}, "yellow", 2.0, 0.4, now)
    assert "29/12 15:05" in txt and "$0.30 al día" in txt and "en 30 min" in txt
    assert f"Neto si cierras ahora: +${out['price_usd'] + 3.0 - 0.4:.2f}" in txt
    assert "al día" not in W.message(pos, out, {"fr": -0.0005, "ih": 8}, "green", 2.0, 0.4, now)


# ── Umbral de la espera y vencimiento ───────────────────────────────────
def test_espera_de_venta_usa_el_precio_total(env, monkeypatch):  # noqa: F811
    app, runner, _, uid = env
    pid = _pos(app, uid, entry_price=2.004, spot_entry_price=2.0)
    jid = _armed(app, uid, kind="close", position_id=pid, side="sell", theta=0.0, zone=True)
    # entró +0,2 %: con el perp quieto basta vender a −0,15 % (0,2 menos la comisión de recompra)
    reads = [{"basis_pct": b, "px": 2.0 * (1 + b / 100), "perp": 2.0} for b in (-0.3, -0.1)]
    monkeypatch.setattr(runner, "_make_probe", lambda job: MagicMock(read=lambda: reads.pop(0)))
    monkeypatch.setattr(runner, "_run", MagicMock())
    monkeypatch.setattr(J.time, "sleep", lambda s: None)
    runner._watch_armed(jid)
    status, params, _ = _status(app, jid)
    assert status == "queued" and params["fire_read"]["basis_pct"] == -0.1
    assert params["fire_read"]["theta"] == pytest.approx(-0.15, abs=0.01)
    plan = runner._exec_plan(params)
    assert plan["zone"] and plan["min_basis"] == params["fire_read"]["theta"]


def test_parametros_de_espera(monkeypatch):
    pos = {"entry_price": 2.004, "spot_entry_price": 2.0, "spot_qty": 1, "perp_qty": 1}
    assert J.wait_params("buy")["floor"] == 0.10 and J.wait_params("sell", pos)["zone"]
    assert "zone" not in J.wait_params("sell", {**pos, "entry_price": 1.99})
    monkeypatch.setenv("ZONE_RULES", "0")
    assert "floor" not in J.wait_params("buy") and "zone" not in J.wait_params("sell", pos)


def test_vencer_un_cierre_dice_cuanto_cuesta_y_ofrece_botones(env, monkeypatch):  # noqa: F811
    app, runner, _, uid = env
    pid = _pos(app, uid, entry_price=2.004, spot_entry_price=2.0, earned_real=3.0)
    jid = _armed(app, uid, kind="close", position_id=pid)
    runner._update(jid, progress_json=BAD)
    sent = MagicMock()
    monkeypatch.setattr(runner, "_alert", sent)
    runner._expire(runner._load(jid))
    assert _status(app, jid)[0] == "expired"
    assert "Cerrar ya deja −" in sent.call_args.args[2].replace("-", "−") and "+3.00" in sent.call_args.args[2]
    assert sent.call_args.kwargs["action"] == {"kind": "WAIT_EXPIRED", "position_id": pid}


@pytest.mark.parametrize("kind,act,force", [("EXIT_ZONE", "a", False), ("WAIT_EXPIRED", "a", False), ("WAIT_EXPIRED", "f", True)])
def test_botones_lanzan_el_cierre(tenv, kind, act, force):  # noqa: F811
    app, uid, _ = tenv
    alert, got = {"type": kind, "symbol": "ABC", "user_id": uid, "action": {"kind": kind, "position_id": 7}}, []

    def start_close(u, pos_id, force=False):
        got.append((pos_id, force))
        return True, "", 5
    with app.app_context():
        tga.attach(uid, alert)
        tga.handle_update(uid, _update(alert["_signal_id"], act), "s3cret", start_close)
    assert got == [(7, force)]


def test_forzar_no_existe_en_las_demas_senales(tenv):  # noqa: F811
    app, uid, _ = tenv
    alert, got = {"type": "EXIT_ZONE", "symbol": "ABC", "user_id": uid, "action": {"kind": "EXIT_ZONE", "position_id": 7}}, []
    with app.app_context():
        tga.attach(uid, alert)
        tga.handle_update(uid, _update(alert["_signal_id"], "f"), "s3cret", lambda *a: got.append(a))
    assert not got


# ── Resto de una ejecución que salió de la zona ─────────────────────────
def test_resto_de_la_apertura_queda_en_espera(env, monkeypatch):  # noqa: F811
    app, runner, _, uid = env
    pid = _pos(app, uid, entry_price=2.004, spot_entry_price=2.0)
    jid = _armed(app, uid, floor=0.1)
    monkeypatch.setattr(runner, "_watch_armed", MagicMock())
    job = runner._load(jid)
    job["params"].update(capital=400, fired_at=1, fire_read={"basis_pct": 1}, wait_reads=[1])
    new = runner._arm_open_rest(job, {"left_zone": True, "filled_ratio": 0.25}, pid)
    status, params, _ = _status(app, new)
    assert status == "armed" and params["capital"] == 300 and params["topup_of"] == pid == params["position_id"]
    assert not {"fired_at", "fire_read", "wait_reads"} & set(params) and params["wait"] == job["params"]["wait"]
    assert runner._arm_open_rest(job, {"left_zone": True, "filled_ratio": 0.95}, pid) is None       # resto chico
    assert runner._arm_open_rest(job, {"left_zone": False, "filled_ratio": 0.25}, pid) is None
    job["params"]["wait"]["deadline"] = time.time() + 60
    assert runner._arm_open_rest(job, {"left_zone": True, "filled_ratio": 0.25}, pid) is None       # ya vence


@pytest.mark.parametrize("sold", [0.0, 25.0])
def test_cierre_que_pierde_la_zona_repone_seguros_y_sigue_en_espera(env, monkeypatch, sold):  # noqa: F811
    from core.db_models import ExecutionJob, UserPosition
    from exchanges import trade_executor as te
    app, runner, _, uid = env
    pid = _pos(app, uid, entry_price=2.004, spot_entry_price=2.0)
    jid = _armed(app, uid, kind="close", position_id=pid, zone=True)
    monkeypatch.setattr(te, "execute_close", MagicMock(return_value={
        "ok": True, "complete": False, "left_zone": True, "partial_note": "zona", "spot_sold": sold, "perp_closed": sold,
        "price_pnl": 0.1 if sold else None, "exit_fees_usd": 0.0}))
    calls = []
    monkeypatch.setattr(runner, "_creds", lambda *a: {"binance": {}})
    monkeypatch.setattr(runner, "_spot_leg_factory", lambda *a: None)
    monkeypatch.setattr(runner, "_restore_protection", lambda *a, **k: calls.append("seguros"))
    monkeypatch.setattr(runner, "_watch_armed", MagicMock())
    monkeypatch.setattr(runner, "_alert", MagicMock())
    monkeypatch.setattr(J.threading, "Timer", MagicMock())
    runner._run_close(runner._load(jid))
    with app.app_context():
        armed = [j.id for j in ExecutionJob.query.filter_by(position_id=pid, status="armed").all()]
        qty = UserPosition.query.get(pid).spot_qty
    assert calls == ["seguros"] and qty == 100 - sold and len(armed) == 1
    assert (armed == [jid]) is (sold == 0)               # sin operar: el mismo job; con un parcial: uno nuevo
