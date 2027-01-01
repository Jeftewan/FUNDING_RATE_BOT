"""Motor del módulo Yield: el libro cuadra con el dinero y ningún corte duplica ni deja una pata suelta."""
import itertools
import math
import random
from decimal import Decimal

import pytest
from flask import Flask

from core.database import db
from core.db_models import YieldAccount, YieldEquity, YieldLedger, YieldPool, YieldPosition
from yieldfarm import policy as pol, solana as sol, sources as so
from yieldfarm.brokers import Paper, holding
from yieldfarm.engine import Engine, capital
from yieldfarm.venues import base

T0 = 1_798_700_400
SIG = [1.9, .012, .03, .05, 3e6, .0, 1.8, 2.0, 1.9]


class Mkt:
    """Pool token/USDC (8 y 6 decimales) con precio y comisiones a voluntad."""

    def __init__(self, px=100.0):
        self.t, self.px, self.g, self.sig, self.gap, self.apy = T0, px, 0, list(SIG), 0.0, .045
        self.meta = {"P1": dict(id="P1", venue="orca", sym="AAAx", mint="M1", perp="AAAUSDT", quote_b=True, dec_a=8, dec_b=6, fee=.0025, lp=.87, swap=.0008, program="T", sig={"ref": 1.0})}

    def pool(self, pid, max_age=90):
        s = Decimal(self.px / 100).sqrt()
        L = int(3e6 * 2 / float(s) * 1e6)
        return base.PoolState(pid, "orca", "M1", sol.USDC, "v0", "v1", 8, L, s, math.floor(math.log(self.px / 100) / math.log(1.0001)), 0, self.g)

    marks = property(lambda self: {"AAAUSDT": (self.px * (1 - self.gap), .0001), "SOLUSDT": (100.0, 0)})

    def view(self, pid):
        st = self.pool(pid)
        return dict(id=pid, perp="AAAUSDT", px=self.px, pp=self.marks["AAAUSDT"][0], prem=self.px / self.marks["AAAUSDT"][0] - 1, D=so.density(st.liquidity, float(st.sqrt), self.meta[pid]), state=st)

    def signal(self, pid):
        return self.sig

    def tick(self, ids=None):
        return True


class Boom(Exception):
    pass


class Sim(Paper):
    """Cadena y Binance de mentira con cortes: antes de enviar, tras guardar el comprobante sin que entre, o tras entrar sin respuesta."""
    real = True

    def __init__(self, m, crash=None):
        super().__init__(m, pol.RULES["C1"])
        self.usdc, self.tok, self.fut, self.short_, self.lp_, self.done, self.n, self.crash = 1000.0, 0.0, 1000.0, 0.0, None, {}, itertools.count(), crash or {}
        self.calls, self.stops, self.fund, self.freeze = [], 0, [], False

    def funds(self):
        return dict(usdc=self.usdc, usdt=0, ctokens=0, rate=1.2, lent=0, sol=1, fut=self.fut, lendable=True)

    def idle(self, f, lend):
        return False

    def preflight(self, *a):
        return None

    def _run(self, name, sent, fx, **kw):
        i = next(self.n)
        how = self.crash.get(i)
        self.calls.append(name)
        if how == "antes":
            raise Boom(name)
        sent(f"{name}{i}", **kw)
        if how == "no entra":
            raise Boom(name)
        self.done[f"{name}{i}"] = fx()
        if how == "sin respuesta":
            raise Boom(name)

    def outcome(self, pos, s):
        return "ok" if s["ref"] in self.done else "no"

    def read(self, pos, s):
        return self.done[s["ref"]]

    def withdraw(self, pos, usd, sent):
        return dict(usd=0, tok=0, gas=0)

    def _wrap(self, name, o, sent, usdc, tok):
        def fx():
            self.usdc += usdc(o) - o["gas"]
            self.tok += tok(o)
            return o
        self._run(name, sent, fx)

    def buy(self, pos, usd, sent):
        self._wrap("buy", super().buy(pos, usd, sent), sent, lambda o: -o["usd"], lambda o: o["tok"])

    def sell(self, pos, tok, sent, tries=1):
        self._wrap("sell", super().sell(pos, min(tok, self.tok), sent), sent, lambda o: o["usd"], lambda o: -o["tok"])

    def lp(self, pos, tok, usd, w, sent):
        o = super().lp(pos, tok, usd, w, sent)
        self._wrap("lp", o, sent, lambda o: -o["usd"], lambda o: -o["tok"])

    def unlp(self, pos, fees, sent):
        self._wrap("unlp", super().unlp(pos, fees, sent), sent, lambda o: o["usd"], lambda o: o["tok"])

    def perp(self, pos, side, qty, sent, tag):
        o = super().perp(pos, side, qty, sent, tag)
        sg = 1 if side == "sell" else -1
        assert side == "sell" or qty <= self.short_ + 1e-9, "recompra más de lo que hay"

        def fx():
            self.fut += sg * qty * o["avg"] - o["fee"]
            self.short_ += sg * qty
            return o
        self._run("perp", sent, fx, perp=True)

    def stop(self, pos, price):
        self.stops = 1
        return {"id": "s", "price": price}

    def unstop(self, pos):
        self.stops = 0
        return True

    def short(self, pos):
        return {"qty": self.short_, "liq": 0}

    def buyback(self, pos, qty):
        return dict(qty=qty, avg=self.m.marks[pos.perp][0], fee=0.0)

    def funding(self, pos, since):
        return self.fund


@pytest.fixture
def app():
    a = Flask(__name__)
    a.config.update(SQLALCHEMY_DATABASE_URI="sqlite://", SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(a)
    with a.app_context():
        db.create_all()
        db.session.add(YieldPool(id="P1", venue="orca", sym="AAAx", mint="M1", perp="AAAUSDT", swap_cost=.0008))
        db.session.commit()
        yield a


def make(m, kind="real", crash=None, **cfg):
    acc = YieldAccount(user_id=None, kind=kind, rule="C1", status="on", config=cfg, state={})
    db.session.add(acc)
    db.session.commit()
    msgs = []
    b = Sim(m, crash) if kind == "real" else Paper(m, pol.RULES["C1"])
    return Engine(acc, b, m, notify=msgs.append, clock=lambda: m.t), b, acc, msgs


def book():
    return sum(x.usd for x in YieldLedger.query)


def run(e, m, pxs, step=60):
    for p in pxs:
        m.px, m.t, m.g = p, m.t + step, m.g + 2 ** 64 // 10 ** 7
        e.tick()


def drift(a, b, n):
    return [a + (b - a) * i / n for i in range(1, n + 1)]


def test_ciclo_en_papel_cuadra_con_el_libro(app):
    m = Mkt()
    e, b, acc, msgs = make(m, "paper", capital=5000)
    b.funding = lambda pos, since: []
    e.tick()
    p = YieldPosition.query.one()
    assert p.status == "open" and p.short_qty > 0 and abs(p.short_qty * 100 / p.size_usd - .5) < .05
    assert abs(p.live["pnl"]) < .01 * p.size_usd                                     # al abrir solo se pierden costos
    run(e, m, drift(100, 103, 60))
    p = YieldPosition.query.one()
    assert p.live["parts"]["fees"] > 0 and abs(sum(p.live["parts"].values()) - p.live["pnl"]) < 1e-6
    tok, _ = holding(m.pool("P1"), m.meta["P1"], p.tick_lo, p.tick_hi, int(p.liquidity))
    assert abs(tok + p.live["tok"] - p.short_qty) * 103 < .11 * p.size_usd            # cubierta dentro de la banda
    run(e, m, drift(103, 100 * math.exp(p.width * 1.01), 90))
    run(e, m, [m.px], 3600)
    p = YieldPosition.query.filter_by(id=p.id).one()
    assert p.status == "closed" and p.exit_reason == "upper" and p.short_qty == 0
    assert p.pnl == pytest.approx(sum(x.usd for x in YieldLedger.query.filter_by(position_id=p.id)))
    assert -.01 * p.size_usd < p.pnl < .05 * p.size_usd


@pytest.mark.parametrize("end", [112, 88])
def test_salto_sale_sin_esperar_la_hora(app, end):
    m = Mkt()
    e, b, acc, msgs = make(m)
    e.tick()
    acc.status = "paused"
    run(e, m, [end], 15)
    p = YieldPosition.query.one()
    assert p.status == "closed" and p.exit_reason == ("upper" if end > 100 else "lower")
    assert b.short_ == 0 and b.tok < 1e-9 and b.stops == 0
    assert b.usdc + b.fut - 2000 == pytest.approx(p.pnl, abs=.02)


@pytest.mark.parametrize("how", ["antes", "no entra", "sin respuesta"])
@pytest.mark.parametrize("at", range(8))
def test_corte_en_cada_paso_no_duplica_ni_deja_una_pata(app, at, how):
    """El dinero que falta o sobra en las cuentas es exactamente lo que dice el libro."""
    m = Mkt()
    e, b, acc, msgs = make(m, crash={at: how})
    e.tick()
    acc.status = "paused"
    run(e, m, [100.2] * 6 + drift(100, 103, 80) + [115] + [115] * 80, 20)
    assert not e.positions(), (b.calls, [x["key"] for x in YieldPosition.query.first().steps])
    assert b.short_ == pytest.approx(0) and b.tok * 115 < .5 and b.stops == 0
    assert b.usdc + b.fut - 2000 == pytest.approx(book(), abs=1e-6)


def test_cortes_al_azar(app):
    for seed in range(25):
        rnd = random.Random(seed)
        for t in (YieldLedger, YieldPosition, YieldEquity, YieldAccount):
            t.query.delete()
        m = Mkt()
        e, b, acc, msgs = make(m, crash={i: rnd.choice(["antes", "no entra", "sin respuesta"]) for i in range(40) if rnd.random() < .3})
        e.tick()
        acc.status = "paused"
        px = 100.0
        for _ in range(150):
            px *= math.exp(rnd.gauss(0, .003))
            run(e, m, [px], 30)
        for p in e.positions("open"):
            e.start_close(p, "manual")
        run(e, m, [px] * 200, 60)
        assert not e.positions(), seed
        assert abs(b.short_) < 1e-9 and abs(b.tok) * px < .6, seed
        assert b.usdc + b.fut - 2000 == pytest.approx(book(), abs=1e-6), seed


def test_el_stop_de_binance_cierra_el_resto(app):
    m = Mkt()
    e, b, acc, msgs = make(m)
    e.tick()
    acc.status = "paused"
    b.fut -= b.short_ * 100
    b.short_ = 0.0                                                                    # Binance lo cerró
    run(e, m, [100, 100], 3600)
    p = YieldPosition.query.one()
    assert p.status == "closed" and p.exit_reason == "stop" and b.tok < 1e-9
    assert b.usdc + b.fut - 2000 == pytest.approx(book(), abs=1e-6)


def test_recorte_parcial_se_repone(app):
    m = Mkt()
    e, b, acc, msgs = make(m)
    e.tick()
    q = b.short_
    b.fut -= .3 * q * 100
    b.short_ = .7 * q
    run(e, m, [100], 3600)
    p = YieldPosition.query.one()
    assert p.status == "open" and b.short_ == pytest.approx(p.short_qty) and b.short_ > .9 * q


def test_separacion_del_token_saca_la_posicion(app):
    m = Mkt()
    e, b, acc, msgs = make(m)
    e.tick()
    acc.status = "paused"
    m.gap = .03
    run(e, m, [100], 30)
    assert e.positions("open")                                                       # una lectura suelta no basta
    run(e, m, [100] * 8, 30)
    assert YieldPosition.query.one().exit_reason == "depeg"


def test_limite_diario_cierra_y_pausa(app):
    m = Mkt()
    e, b, acc, msgs = make(m)
    e.tick()
    db.session.add(YieldLedger(account_id=acc.id, position_id=None, ts=m.t, kind="lend", usd=-.021 * capital(acc)))
    db.session.commit()
    run(e, m, [100], 3600)
    assert acc.status == "paused" and "límite" in acc.state["reason"]
    assert YieldPosition.query.one().status == "closed" and any("pausa" in x for x in msgs)


def test_en_pausa_no_abre_y_sin_senal_tampoco(app):
    m = Mkt()
    e, b, acc, msgs = make(m)
    acc.status = "paused"
    e.tick()
    assert not YieldPosition.query.count()
    acc.status, m.sig = "on", None
    run(e, m, [100], 3600)
    assert not YieldPosition.query.count() and acc.state["why"]["P1"]["why"] == "sin señal de hoy"


def test_respeta_el_tope_y_los_simbolos_de_funding(app):
    m = Mkt()
    e, b, acc, msgs = make(m, max_position=200)
    e.busy = lambda: {"AAAUSDT"}
    e.tick()
    assert not YieldPosition.query.count() and "ya hay" in acc.state["why"]["P1"]["why"]
    e.busy = set
    run(e, m, [100], 3600)
    assert YieldPosition.query.one().size_usd == 200


def test_tres_aperturas_fallidas_pausan(app):
    m = Mkt()
    e, b, acc, msgs = make(m, crash={i: "antes" for i in range(9)})
    for _ in range(4):
        acc.state = {**acc.state, "cool": {}}
        run(e, m, [100], 3600)
    assert acc.status == "paused" and b.usdc == 1000 and b.short_ == 0
