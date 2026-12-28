"""Reconciliación de jobs con spot en BSC tras un reinicio (FOLKS, job #84, 2026-12-28): un redeploy
mató la apertura en el tramo 4 de 6 y las piernas quedaron sin posición ni seguros."""
import time
from datetime import datetime, timedelta, timezone

import pytest

from core.database import db
from exchanges import onchain_bsc as ob
from exchanges import trade_executor as te
from tests.test_exec_safety import SafeEx
from tests.test_jobs import env  # noqa: F401 (fixture)
from tests.test_onchain_bsc import OPP, TOKEN, WALLET, chain  # noqa: F401 (fixture)

TOK, USDT = TOKEN["address"].lower(), ob.USDT.lower()
PERP = "XYZ/USDT:USDT"
PARAMS = {"symbol": "XYZ", "opportunity": {**OPP, "funding_rate": 0.0001, "interval_hours": 4},
          "capital": 600, "leverage": 1, "spot_venue": "bsc", "token": TOKEN,
          "fired_at": 1798475502.76, "fire_read": {"basis_pct": 0.5}}


def _topic(addr):
    return "0x" + addr.lower().replace("0x", "").rjust(64, "0")


@pytest.fixture
def bsc(env, chain, monkeypatch):  # noqa: F811
    """Runner + wallet BSC + perp con clientOrderId; `swap()` hace un swap con recibo real."""
    app, runner, _, uid = env
    ex = SafeEx()
    ex.book.update({PERP: (2.0, 2.002), "BNB/USDT:USDT": (600, 600)})
    ex.markets[PERP] = {"id": "XYZUSDT", "base": "XYZ", "spot": False, "contract": True, "contractSize": 1,
                        "precision": {"amount": 0.1}, "limits": {"amount": {"min": 0.1}, "cost": {"min": 5}}}
    monkeypatch.setattr(te, "_build_client", lambda *a, **k: ex)
    monkeypatch.setattr(ob, "get_aggregator", lambda: chain)
    monkeypatch.setattr(ob, "alpha_token", lambda *a, **k: TOKEN)
    monkeypatch.setattr(runner, "_load_wallet", lambda uid: WALLET)
    receipts, protected, alerts = {}, [], []

    def receipt(h, timeout=0):
        if h not in receipts:
            raise TimeoutError(h)
        return receipts[h]
    monkeypatch.setattr(ob, "wait_receipt", receipt)

    def place(creds, pos, **kw):
        protected.append((int(pos["id"]), pos["spot_qty"], pos["perp_qty"]))
        return {"ok": True, "status": "active", "sl_price": 3.5}
    monkeypatch.setattr(te, "place_protection", place)
    monkeypatch.setattr(runner, "_alert", lambda uid, sym, msg, **kw: alerts.append((kw.get("severity"), msg)))

    class B:
        pass
    b = B()
    b.app, b.runner, b.uid, b.ex, b.chain = app, runner, uid, ex, chain
    b.receipts, b.protected, b.alerts = receipts, protected, alerts

    def swap(qty, usdt, side="buy"):
        """Movimiento real en la wallet, con su recibo → hash."""
        k = 1 if side == "buy" else -1
        q, u = ob.to_wei(qty, 18), ob.to_wei(usdt, 18)
        chain.bal[TOK] += k * q
        chain.bal[USDT] -= k * u
        h, pool = f"0xswap{len(receipts)}", "0x" + "ee" * 20
        flow = [(TOK, q, pool, WALLET["address"]), (USDT, u, WALLET["address"], pool)]
        receipts[h] = {"status": "0x1", "gasUsed": hex(150000), "effectiveGasPrice": hex(50_000_000), "logs": [
            {"address": t, "data": hex(a), "topics": [ob.TRANSFER_TOPIC, *map(_topic, (f, to) if k > 0 else (to, f))]}
            for t, a, f, to in flow]}
        return h

    def hedge(jid, n, qty, side="sell"):
        ex.create_order(PERP, "market", side, qty, None, {"clientOrderId": f"bsy{jid}-p{n}"})

    def job(kind="open", progress=None, status="running", position_id=None, params=None, **kw):
        from core.db_models import ExecutionJob
        with app.app_context():
            j = ExecutionJob(user_id=uid, kind=kind, status=status, params_json=params or PARAMS,
                             progress_json=progress or {}, position_id=position_id, **kw)
            db.session.add(j)
            db.session.commit()
            return j.id

    def set_progress(jid, progress):
        runner._update(jid, progress_json=progress)

    def position(**kw):
        from core.db_models import UserPosition
        f = {"symbol": "XYZ", "exchange": "Binance", "mode": "spot_perp", "status": "active", "source": "auto",
             "spot_venue": "bsc", "entry_price": 2.0, "spot_entry_price": 1.99, "leverage": 1,
             "capital_used": 400, "exposure": 200, "entry_time": time.time() * 1000,
             "protection_json": {"status": "active"}, "payments_json": [], **kw}
        with app.app_context():
            r = UserPosition(user_id=uid, **f)
            db.session.add(r)
            db.session.commit()
            return r.id

    def rows():
        from core.db_models import UserPosition
        with app.app_context():
            return UserPosition.query.filter_by(user_id=uid, status="active").all()

    def load(jid):
        from core.db_models import ExecutionJob
        with app.app_context():
            j = ExecutionJob.query.get(jid)
            return j.status, j.position_id, j.error
    b.swap, b.hedge, b.job, b.set_progress = swap, hedge, job, set_progress
    b.position, b.rows, b.load = position, rows, load
    return b


def _four_slices(b, jid):
    txs = []
    for i in range(4):
        txs.append(b.swap(25.02, 49.9))
        b.hedge(jid, i + 1, 25.0)
    return txs


# ── Apertura ────────────────────────────────────────────────────────────────
def test_job84_without_hashes_is_adopted_on_next_boot(bsc):
    jid = bsc.job(status="interrupted", error="Interrumpido y NO reconciliado: reconciliación automática solo "
                                              "para spot_perp en CEX — revisa el exchange")
    _four_slices(bsc, jid)
    bsc.set_progress(jid, {"phase": "open", "spot_net": 100.08, "perp_hedged": 100.0, "slices_done": 3})
    n_orders = len(bsc.ex.orders)
    bsc.runner._recover()

    pos, = bsc.rows()
    assert pos.spot_qty == pytest.approx(100.08) and pos.perp_qty == pytest.approx(100.0)
    assert pos.spot_venue == "bsc" and pos.source == "auto" and pos.job_id == jid
    assert pos.entry_price == pytest.approx(2.0)
    assert pos.spot_entry_price == pytest.approx(2.0 / 1.005)          # estimado con el basis del disparo
    assert pos.entry_time == int(PARAMS["fired_at"] * 1000)
    assert bsc.protected == [(pos.id, pos.spot_qty, pos.perp_qty)]
    assert len(bsc.ex.orders) == n_orders                             # ya estaba cubierto: no opera
    status, pid, err = bsc.load(jid)
    assert status == "interrupted" and pid == pos.id and "estimado" in err
    assert any("Completar apertura" in m for _, m in bsc.alerts)

    bsc.runner._recover()                                             # otro reinicio: no duplica
    assert len(bsc.rows()) == 1 and len(bsc.protected) == 1


def test_open_with_hashes_uses_exact_cost(bsc):
    jid = bsc.job()
    txs = _four_slices(bsc, jid)
    bsc.set_progress(jid, {"spot_txs": txs})
    bsc.runner._recover()
    pos, = bsc.rows()
    assert pos.spot_qty == pytest.approx(100.08)
    assert pos.spot_entry_price == pytest.approx(4 * 49.9 / 100.08)
    assert pos.capital_used == pytest.approx(4 * 49.9 + 100 * 2.0, rel=1e-6)
    assert pos.entry_fees_real > 0
    assert "estimado" not in bsc.load(jid)[2]


def test_death_between_swap_and_hedge_covers_the_delta(bsc):
    jid = bsc.job()
    txs = [bsc.swap(25.0, 49.9)]
    bsc.hedge(jid, 1, 25.0)
    txs.append(bsc.swap(25.0, 49.9))                                  # murió antes de cubrir este
    bsc.set_progress(jid, {"spot_txs": txs, "spot_net": 25.0})
    bsc.runner._recover()
    pos, = bsc.rows()
    assert bsc.ex.short == pytest.approx(50.0)
    assert pos.spot_qty == pytest.approx(50.0) and pos.perp_qty == pytest.approx(50.0)


def test_unmined_hash_is_ignored_when_wallet_agrees(bsc):
    jid = bsc.job()
    txs = [bsc.swap(25.0, 49.9)]
    bsc.hedge(jid, 1, 25.0)
    bsc.set_progress(jid, {"spot_txs": txs + ["0xnunca_minado"]})
    bsc.runner._recover()
    assert bsc.rows()[0].spot_qty == pytest.approx(25.0)


@pytest.mark.parametrize("break_it", ["wallet", "orders", "positions", "short", "receipt"])
def test_mismatch_or_failed_read_does_not_operate(bsc, monkeypatch, break_it):
    jid = bsc.job()
    txs = [bsc.swap(25.0, 49.9), bsc.swap(25.0, 49.9)]
    bsc.hedge(jid, 1, 25.0)                                           # hay delta: si operara, se vería
    bsc.set_progress(jid, {"spot_txs": txs})

    def boom(*a, **k):
        raise RuntimeError("timeout")
    if break_it == "wallet":
        bsc.chain.bal[TOK] += ob.to_wei(10, 18)                       # compra que el job no registró
    elif break_it == "orders":
        monkeypatch.setattr(bsc.ex, "fetch_orders", boom)
    elif break_it == "positions":
        bsc.ex.fail_positions = True
    elif break_it == "short":
        bsc.ex.short = 5.0
    else:
        monkeypatch.setattr(ob, "wait_receipt", boom)
    n_orders = len(bsc.ex.orders)
    bsc.runner._recover()
    assert len(bsc.ex.orders) == n_orders and not bsc.rows() and not bsc.protected
    status, pid, err = bsc.load(jid)
    assert status == "interrupted" and pid is None and "NO reconciliado" in err
    assert any("no se pudo reconciliar" in m for _, m in bsc.alerts)


def test_transient_failure_is_retried(bsc, monkeypatch):
    jid = bsc.job()
    bsc.set_progress(jid, {"spot_txs": [bsc.swap(25.0, 49.9)]})
    bsc.hedge(jid, 1, 25.0)
    real, calls = bsc.ex.fetch_orders, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("timeout")
        return real(*a, **k)
    monkeypatch.setattr(bsc.ex, "fetch_orders", flaky)
    bsc.runner._recover()
    assert len(calls) == 2 and len(bsc.rows()) == 1


def test_nothing_executed_leaves_no_position(bsc):
    jid = bsc.job()
    bsc.runner._recover()
    assert not bsc.rows() and not bsc.ex.orders
    assert "NO reconciliado" not in bsc.load(jid)[2]


def test_old_or_already_tracked_interrupted_jobs_are_not_retried(bsc):
    err = "Interrumpido y NO reconciliado: x"
    old = bsc.job(status="interrupted", error=err, created_at=datetime.now(timezone.utc) - timedelta(days=8))
    bsc.runner._recover()
    assert bsc.load(old)[2] == err and not bsc.alerts
    bsc.position(spot_qty=10, perp_qty=10)
    dup = bsc.job(status="interrupted", error=err)
    bsc.runner._recover()
    assert bsc.load(dup)[2] == err and len(bsc.rows()) == 1


def test_position_saved_before_dying_is_not_duplicated(bsc):
    jid = bsc.job()
    pid = bsc.position(spot_qty=25.0, perp_qty=25.0, job_id=jid, protection_json=None)
    bsc.runner._recover()
    assert [r.id for r in bsc.rows()] == [pid]
    assert bsc.load(jid)[1] == pid and [p[0] for p in bsc.protected] == [pid]


def test_old_container_that_finishes_wins(bsc, monkeypatch):
    jid = bsc.job()
    from execution import jobs as jm

    def sleep(s):
        if s == jm.RECONCILE_GRACE_S:                                 # el viejo vio la cancelación y terminó
            assert bsc.runner._cancelled(jid)
            bsc.runner._update(jid, status="done")
    monkeypatch.setattr(jm.time, "sleep", sleep)
    bsc.runner._recover()
    assert bsc.load(jid)[0] == "done" and not bsc.rows()


# ── «Completar apertura» y cierre ───────────────────────────────────────────
def test_interrupted_topup_adds_to_position(bsc, monkeypatch):
    monkeypatch.setattr(te, "cancel_protection", lambda *a, **k: {"perp_filled": 0, "spot_filled": 0})
    bsc.swap(100.0, 199.0)
    bsc.ex.short = 100.0
    pid = bsc.position(spot_qty=100.0, perp_qty=100.0)
    jid = bsc.job(position_id=pid, params={**PARAMS, "topup_of": pid, "position_id": pid})
    bsc.set_progress(jid, {"spot_txs": [bsc.swap(25.0, 50.0)]})
    bsc.hedge(jid, 1, 25.0)
    bsc.runner._recover()
    pos, = bsc.rows()
    assert pos.id == pid and pos.spot_qty == pytest.approx(125.0) and pos.perp_qty == pytest.approx(125.0)
    assert pos.payments_json[-1]["kind"] == "topup"
    assert bsc.protected == [(pid, pytest.approx(125.0), pytest.approx(125.0))]


def _closing(b, monkeypatch, short=100.0):
    monkeypatch.setattr(te, "cancel_protection", lambda *a, **k: {"perp_filled": 0, "spot_filled": 0})
    b.swap(100.0, 199.0)
    b.ex.short = short
    pid = b.position(spot_qty=100.0, perp_qty=100.0)
    return pid, b.job("close", position_id=pid, params={"position_id": pid, "symbol": "XYZ"})


def test_interrupted_close_keeps_the_rest_protected(bsc, monkeypatch):
    pid, jid = _closing(bsc, monkeypatch)
    bsc.set_progress(jid, {"spot_txs": [bsc.swap(40.0, 82.0, "sell")]})  # vendido y sin recomprar
    bsc.runner._recover()
    pos, = bsc.rows()
    assert bsc.ex.short == pytest.approx(60.0)
    assert pos.spot_qty == pytest.approx(60.0) and pos.perp_qty == pytest.approx(60.0)
    assert pos.realized_price_pnl == pytest.approx(82.0 - 1.99 * 40 + 2.0 * 40 - 2.002 * 40, abs=1e-6)
    assert bsc.protected == [(pid, pytest.approx(60.0), pytest.approx(60.0))]


def test_interrupted_close_fully_sold_is_finalized(bsc, monkeypatch):
    from core.db_models import UserHistory
    monkeypatch.setattr(bsc.runner, "_final_income", lambda *a: None)
    pid, jid = _closing(bsc, monkeypatch)
    bsc.set_progress(jid, {"spot_txs": [bsc.swap(100.0, 205.0, "sell")]})
    bsc.hedge(jid, 1, 100.0, "buy")
    bsc.runner._recover()
    assert not bsc.rows() and not bsc.protected
    with bsc.app.app_context():
        h = UserHistory.query.filter_by(position_id=pid).one()
        assert h.price_pnl == pytest.approx(205.0 - 199.0 + 200.0 - 200.2, abs=1e-6)


def test_interrupted_naked_exit_never_opens_a_short(bsc, monkeypatch):
    # El SL ya había cerrado el short: queda spot desnudo y lo termina el vigilante.
    pid, jid = _closing(bsc, monkeypatch, short=0.0)
    bsc.set_progress(jid, {"spot_txs": [bsc.swap(25.0, 60.0, "sell")]})
    bsc.runner._recover()
    pos, = bsc.rows()
    assert bsc.ex.short == 0 and not bsc.ex.orders and not bsc.protected
    assert pos.spot_qty == pytest.approx(75.0) and pos.perp_qty == pytest.approx(100.0)
    assert pos.payments_json[-1]["price_pnl_unknown"] and pos.realized_price_pnl is None


# ── Persistencia del hash ───────────────────────────────────────────────────
def test_swap_hash_is_persisted_before_the_receipt(bsc, monkeypatch):
    from core.db_models import ExecutionJob
    jid = bsc.job()
    seen = []

    def dies(h, timeout=0):
        with bsc.app.app_context():
            seen.append((h, (ExecutionJob.query.get(jid).progress_json or {}).get("spot_txs")))
        raise RuntimeError("el proceso muere aquí")
    monkeypatch.setattr(ob, "wait_receipt", dies)
    ctx = bsc.runner._ctx(jid)
    ctx.progress({"phase": "open"})                                   # deja activo el límite de 1 s
    leg = ob.BscSpotLeg(WALLET, TOKEN, ctx, bsc.ex, PERP, aggregator=bsc.chain)
    bsc.chain.allow[USDT] = 10 ** 40
    with pytest.raises(RuntimeError):
        leg.trade("buy", 10, lambda *a: None, 0, None)
    h, txs = seen[0]
    assert txs == [h]
    ctx.progress({"phase": "open", "spot_net": 1.0})
    assert ctx.spot_txs == [h]                                        # los siguientes no lo borran


def test_cex_open_reconciled_gets_protection(bsc):
    jid = bsc.job(params={"symbol": "BTC", "capital": 300, "leverage": 1, "opportunity": {
        "mode": "spot_perp", "symbol": "BTC", "exchange": "Binance", "price": 100.0}})
    bsc.ex.create_order("BTC/USDT", "market", "buy", 1.0, None, {"clientOrderId": f"bsy{jid}-s1"})
    bsc.ex.create_order("BTC/USDT:USDT", "market", "sell", 1.0, None, {"clientOrderId": f"bsy{jid}-p1"})
    bsc.runner._recover()
    pos, = bsc.rows()
    assert [p[0] for p in bsc.protected] == [pos.id]
