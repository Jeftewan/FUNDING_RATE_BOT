"""Hilos del módulo Yield: el ciclo rápido (vigilar, cubrir, entrar) y el trabajo diario (universo, liquidez, señales).

Corre dentro de la app (`YIELD_WORKER=inline`, por defecto) o aparte con `python -m yieldfarm.worker`. Un candado en Postgres impide que
dos procesos operen a la vez, también durante un redeploy: el nuevo espera a que el viejo suelte la conexión.
"""
import logging
import os
import threading
import time

from core.database import db
from yieldfarm import policy as pol
from yieldfarm.brokers import Paper, Real
from yieldfarm.engine import LIVE, Engine, paper_accounts
from yieldfarm.market import HOUR, Market

log = logging.getLogger("bot")
LOCK = 7_301_122
FAST, FULL = 15, 300                   # s entre ciclos; s entre lecturas de todos los pools


def mode():
    return os.environ.get("YIELD_WORKER", "inline").strip().lower()


def real_enabled():
    return os.environ.get("YIELD_REAL", "1") == "1"


def telegram(uid, text):
    """Aviso al usuario. Nunca interrumpe la operación."""
    try:
        from core.db_persistence import DBPersistence
        from notifications.tg_actions import tg_call
        for u in DBPersistence().get_all_users_telegram():
            if u["user_id"] == uid:
                tg_call(u["tg_bot_token"], "sendMessage", {"chat_id": u["tg_chat_id"], "text": text})
    except Exception as e:
        log.warning(f"yield telegram: {type(e).__name__}")


class YieldWorker:
    def __init__(self, app):
        self.app, self.market = app, Market()
        self._started, self._conn, self._real = False, None, {}
        self._full = self._hour = 0
        self.look = False
        self.ready = threading.Event()                     # hay candado: este proceso es el que opera

    def start(self):
        if self._started or mode() == "off":
            return
        self._started = True
        threading.Thread(target=self._fast, daemon=True, name="yield-fast").start()
        threading.Thread(target=self._slow, daemon=True, name="yield-daily").start()

    # ── Candado ───────────────────────────────────────────────────
    def _locked(self):
        if db.engine.dialect.name != "postgresql":
            return True
        from sqlalchemy import text
        try:
            if self._conn is None:
                self._conn = db.engine.connect()
                if not self._conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK}).scalar():
                    self._conn.close()
                    self._conn = None
                    return False
            else:
                self._conn.execute(text("SELECT 1"))       # si la conexión murió, el candado también
            self._conn.commit()
            return True
        except Exception as e:
            log.warning(f"yield candado: {e}")
            try:
                self._conn and self._conn.invalidate()
            finally:
                self._conn = None
            return False

    # ── Ciclos ────────────────────────────────────────────────────
    def _fast(self):
        time.sleep(10)
        while True:
            t = time.time()
            try:
                with self.app.app_context():
                    if self._locked():
                        self.ready.set()
                        self.cycle()
                    else:
                        self.ready.clear()
                    db.session.remove()
            except Exception as e:
                log.exception(f"yield ciclo: {e}")
            time.sleep(max(2.0, FAST - (time.time() - t)))

    def _slow(self):
        while True:
            self.ready.wait()
            try:
                with self.app.app_context():
                    _, k = self.market.daily()
                    self.look = self.look or bool(k)        # hay señales nuevas: se evalúan sin esperar la hora
                    db.session.remove()
            except Exception as e:
                log.exception(f"yield diario: {e}")
            time.sleep(900)

    def _accounts(self):
        from core.db_models import YieldAccount
        return paper_accounts() + YieldAccount.query.filter(YieldAccount.kind == "real").all()

    def cycle(self):
        from core.db_models import YieldPosition
        m, now = self.market, time.time()
        if not m.meta:
            m.load()
            if not m.meta:
                return                                     # el universo lo crea el hilo diario
        accs = self._accounts()
        held = {p for (p,) in db.session.query(YieldPosition.pool_id).filter(YieldPosition.status.in_(LIVE))}
        hour = int(now) // HOUR
        full = now - self._full > FULL or hour != self._hour or self.look or any(Engine.asked(a) for a in accs)
        if not full and not held:
            return
        if not m.tick(None if full else held):
            return
        if full:
            self._full = now
            m.publish()
        look, self.look = self.look, False
        for a in accs:
            e = self._engine(a)
            if e:
                try:
                    e.tick(look)
                except Exception as x:
                    db.session.rollback()
                    log.exception(f"yield cuenta {a.id}: {x}")
        if hour != self._hour:                             # al final: son muchas lecturas y lo primero es vigilar
            m.record()
            self._hour = hour

    def _engine(self, a):
        if a.kind == "paper":
            return Engine(a, Paper(self.market, pol.RULES[a.rule]), self.market)
        from core.db_models import UserPosition, YieldPosition
        from core.db_persistence import DBPersistence
        alive = YieldPosition.query.filter(YieldPosition.account_id == a.id, YieldPosition.status.in_(LIVE)).count()
        if not real_enabled() and not alive or a.status == "off" and not alive:
            return None
        uid, d = a.user_id, DBPersistence()
        creds = d.load_user_exchange_keys(uid, "Binance") or d.load_user_exchange_keys(uid, "binance")
        w = d.load_user_wallet(uid, "solana")
        if not creds or not w:
            self._complain(a, "faltan las llaves de Binance o la wallet de Solana", alive)
            return None
        key = (w["private_key"], creds["api_key"], creds["api_secret"], a.rule)
        if self._real.get(uid, (None,))[0] != key:
            self._real[uid] = (key, Real(self.market, creds, w["private_key"], pol.RULES[a.rule]))

        def busy():
            return {f"{(p.symbol or '').upper()}USDT" for p in UserPosition.query.filter_by(user_id=uid, status="active") if (p.exchange or "").lower() == "binance"}
        return Engine(a, self._real[uid][1], self.market, notify=lambda t: telegram(uid, t), busy=busy)

    def _complain(self, a, why, alive):
        st = a.state or {}
        if time.time() - st.get("nokeys", 0) > 6 * HOUR:
            a.state = {**st, "nokeys": int(time.time()), "reason": why}
            db.session.commit()
            telegram(a.user_id, f"⚠️ Yield: {why}." + (" Hay una posición abierta sin vigilar." if alive else ""))


def main():
    """Proceso aparte: pon `YIELD_WORKER=off` en la app web para que no compitan por el candado."""
    from flask import Flask
    from core.database import init_db
    app = Flask(__name__)
    init_db(app)
    os.environ["YIELD_WORKER"] = "inline"
    YieldWorker(app).start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
