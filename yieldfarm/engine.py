"""Motor de posiciones: abrir, vigilar, cubrir y cerrar. La misma máquina de estados para papel y real; solo cambia el `broker`.

Cada paso que mueve dinero se guarda con su comprobante antes de enviarse y su resultado se anota en el libro en la misma transacción
de la base. Tras un corte, `step` pregunta qué pasó con el comprobante y sigue sin repetir nada.
"""
import logging
import math
import time

from sqlalchemy.orm.attributes import flag_modified

from core.database import db
from core.db_models import YieldAccount, YieldEquity, YieldLedger, YieldPool, YieldPosition
from yieldfarm import decide, policy as pol, sources as so
from yieldfarm.brokers import holding, split
from yieldfarm.venues import base

log = logging.getLogger("bot")
HOUR, DAY = 3600, 86400
LIVE = ("opening", "open", "closing")
DEFAULTS = {"max_position": 250.0, "max_positions": 3, "lend": True, "daily_loss": .02, "weekly_loss": .04}
LIMITS = {"max_position": (50.0, 50_000.0), "max_positions": (1, 3)}
URGENT = 1.3                            # veces el ancho: sale sin esperar el cierre de la hora
REHEDGE_NOW = .20                       # desvío de cobertura que se corrige sin esperar la hora
DEPEG = .015                            # separación pool–perp que saca la posición
REASONS = {"lower": "el precio salió por abajo", "upper": "el precio salió por arriba", "margin": "las comisiones dejaron de compensar", "depeg": "el token se separó de su referencia",
           "stop": "el short se cerró en Binance", "liq": "el short se acercó a su liquidación", "manual": "cierre pedido por ti", "limit": "límite de pérdida", "abort": "la apertura no se completó"}


class Wait(Exception):
    """Todavía no se sabe qué pasó con un paso enviado: se vuelve a mirar en el siguiente ciclo."""


class GiveUp(Exception):
    """Un paso de la apertura falló y hay que deshacer."""


def config(acc):
    return {**DEFAULTS, **(acc.config or {})}


def rule(acc):
    return pol.RULES[acc.rule]


def capital(acc):
    """Capital asignado: el de la cartera en papel; en real, las posiciones máximas con su garantía."""
    c = config(acc)
    return float((acc.config or {}).get("capital", 5000)) if acc.kind == "paper" else c["max_position"] * c["max_positions"] * 1.5


class Engine:
    def __init__(self, acc, broker, market, notify=None, clock=time.time, busy=None):
        self.acc, self.b, self.m, self.clock = acc, broker, market, clock
        self.P = rule(acc)
        self.notify = notify or (lambda text: None)
        self.busy = busy or (lambda: set())                # símbolos que ya usa otra estrategia en la misma cuenta

    # ── Estado ────────────────────────────────────────────────────
    def state(self, **kw):
        self.acc.state = {**(self.acc.state or {}), **kw}
        db.session.commit()

    def positions(self, *st):
        return YieldPosition.query.filter(YieldPosition.account_id == self.acc.id, YieldPosition.status.in_(st or LIVE)).order_by(YieldPosition.id).all()

    def live(self, pos, **kw):
        pos.live = {**(pos.live or {}), **kw}

    def book(self, pos, kind, usd, qty=None, ref=None, note=None):
        if usd:
            db.session.add(YieldLedger(account_id=self.acc.id, position_id=pos.id if pos is not None else None, ts=int(self.clock()), kind=kind, usd=usd, qty=qty, ref=ref, note=note))

    def step(self, pos, key, do, done, limit=None):
        """Ejecuta un paso una sola vez. `do(sent, intento)` envía y puede devolver el resultado; `done(resultado, ref)` lo anota."""
        steps = pos.steps or []
        s = next((x for x in steps if x["key"] == key), None)
        if s and s["state"] == "ok":
            return s["out"]
        if s is None:
            s = {"key": key, "state": "new", "tries": 0, "ref": None}
            steps = [*steps, s]

        def save():
            pos.steps = list(steps)
            flag_modified(pos, "steps")
            db.session.commit()

        def sent(ref, **data):
            s.update(ref=ref, at=int(self.clock()), **data)
            save()

        if s["ref"]:
            r = self.b.outcome(pos, s)
            if r == "wait":
                raise Wait(key)
            if r == "no":
                s["ref"] = None
        out = None
        if not s["ref"]:
            if limit and s["tries"] >= limit:
                raise GiveUp(s.get("error") or key)
            s["tries"] += 1
            try:
                out = do(sent, s["tries"])
            except Exception as e:
                db.session.rollback()
                s["error"] = str(e)[:200]
                save()
                raise
        if out is None:
            out = self.b.read(pos, s)
            if out is None:
                raise Wait(key)
        s.update(state="ok", out=out, at=int(self.clock()))
        s.pop("error", None)
        done(out, s["ref"])
        save()                                             # paso, libro y cantidades: todo o nada
        return out

    # ── Anotaciones de cada tipo de paso ──────────────────────────
    def _tok(self, pos, d):
        self.live(pos, tok=max(0.0, (pos.live or {}).get("tok", 0) + d))

    def _done_swap(self, pos, sign):
        """sign +1 = compra de token (sale dinero)."""
        def f(o, ref):
            self.book(pos, "swap", -sign * o["usd"], o["tok"], ref)
            self.book(pos, "gas", -o["gas"], ref=ref)
            self._tok(pos, sign * o["tok"])
            px = (self.m.view(pos.pool_id) or {}).get("px")
            if px:
                self.live(pos, slip=(pos.live or {}).get("slip", 0) + sign * (o["usd"] - o["tok"] * px))
        return f

    def _done_perp(self, pos, sign):
        """sign +1 = vender perp (agranda el short)."""
        def f(o, ref):
            self.book(pos, "perp", sign * o["qty"] * o["avg"], o["qty"], ref)
            self.book(pos, "perp_fee", -o["fee"], ref=ref)
            pos.short_qty = max(0.0, (pos.short_qty or 0) + sign * o["qty"])
        return f

    # ── Abrir ─────────────────────────────────────────────────────
    def open(self, pos):
        v, st, m = self.m.view(pos.pool_id), self.m.pool(pos.pool_id), self.m.meta[pos.pool_id]
        if v is None:
            raise Wait("precio")
        lo, hi = base.ticks(st.sqrt, pos.width, pos.width, st.spacing)
        f, _ = split(st, m, lo, hi)
        try:
            if self.b.real:
                self.step(pos, "withdraw", lambda s, n: self.b.withdraw(pos, pos.size_usd * 1.005, s), lambda o, r: self.book(pos, "gas", -o["gas"], ref=r), 3)
            self.step(pos, "buy", lambda s, n: self.b.buy(pos, pos.size_usd * f, s), self._done_swap(pos, 1), 2)
            tok = (pos.live or {})["tok"]
            self.step(pos, "short", lambda s, n: self.b.perp(pos, "sell", tok * pos.ratio, s, f"short{n}"), self._done_perp(pos, 1), 2)

            def lp_done(o, ref):
                self.book(pos, "lp", -o["usd"], ref=ref)
                self.book(pos, "gas", -o["gas"], ref=ref)
                self._tok(pos, -o["tok"])
                pos.tick_lo, pos.tick_hi, pos.liquidity, pos.nft = o["lo"], o["hi"], str(o["L"]), o["nft"]
                if self.b.real:
                    self.m.tick([pos.pool_id])
                s2 = self.m.pool(pos.pool_id)
                now = self.m.view(pos.pool_id) or v
                pos.px0, pos.perp0 = now["px"], now["pp"]
                self.live(pos, g=[str((s2 or st).growth0), str((s2 or st).growth1)], fee=[0.0, 0.0], x=0.0, h=int(self.clock()) // HOUR, fund=int(self.clock()))
            spent = (next(x for x in pos.steps if x["key"] == "buy")["out"])["usd"]
            self.step(pos, "lp", lambda s, n: self.b.lp(pos, tok, pos.size_usd - spent, pos.width, s), lp_done, 4)
        except Wait:
            raise
        except GiveUp as e:
            return self._abort(pos, str(e))
        except Exception as e:
            log.warning(f"yield #{pos.id} {pos.sym} apertura: {e}")
            if not any(x["state"] == "ok" and x["key"] != "withdraw" or x.get("ref") for x in pos.steps or []):
                return self._abort(pos, str(e))            # no se gastó nada
            self.live(pos, error=str(e)[:200])
            db.session.commit()
            return None
        pos.status = "open"
        self.live(pos, error=None)
        db.session.commit()
        self._set_stop(pos)
        self.state(fails=0)
        self.value(pos)
        self.notify(f"🟢 Yield: posición abierta en {pos.sym}/USDC ({pos.venue.capitalize()})\n{pos.size_usd:.0f} USD en rango ±{pos.width * 100:.1f} %, short {pos.short_qty:g} {pos.perp} a {pos.leverage}x")

    def _abort(self, pos, why):
        pos.exit_reason = "abort"
        self.live(pos, error=why[:200])
        spent = any(x["state"] == "ok" and x["key"] != "withdraw" for x in pos.steps or [])
        pos.status = "closing" if spent else "failed"
        if not spent:
            pos.closed_at, pos.pnl = int(self.clock()), self.booked(pos)
        fails = (self.acc.state or {}).get("fails", 0) + 1
        self._cool(pos.pool_id, 6 * HOUR)
        self.state(fails=fails)
        if fails >= 3:
            self.pause("tres aperturas fallidas seguidas")
        self.notify(f"⚠️ Yield: no se abrió {pos.sym}: {why[:160]}" + (". Se deshace lo comprado." if spent else ""))

    def _set_stop(self, pos):
        """Stop de respaldo en Binance: actúa aunque el bot esté caído. Va más allá del borde para no competir con la salida normal."""
        up = (pos.entry or {}).get("up24") or 0
        px = pos.perp0 * math.exp(min(URGENT * pos.width, pos.width + .6 * up))
        try:
            self.live(pos, stop=self.b.stop(pos, px))
        except Exception as e:
            self.live(pos, stop=None, error=f"sin stop en Binance: {str(e)[:120]}")
            if not pos.live.get("warned"):
                self.live(pos, warned=True)
                self.notify(f"⚠️ Yield {pos.sym}: no se pudo poner el stop de respaldo. El bot lo reintenta cada hora.")
        db.session.commit()

    # ── Vigilar ───────────────────────────────────────────────────
    def fees(self, pos, st, m):
        """Suma lo que cobró la posición desde la última lectura, con el contador del pool. Solo cuenta si estaba en rango en las dos lecturas."""
        L, lv = int(pos.liquidity), pos.live or {}
        inside = pos.tick_lo <= st.tick < pos.tick_hi
        d = [(a - int(b)) % 2 ** 128 for a, b in zip((st.growth0, st.growth1), lv["g"])]
        fee = list(lv.get("fee") or [0.0, 0.0])
        if inside and lv.get("in", True):
            own = so.density(L, float(st.sqrt), m)
            k = 1.0 if self.b.real else so.density(st.liquidity, float(st.sqrt), m) / (so.density(st.liquidity, float(st.sqrt), m) + own)
            a, b = (L * x / 2 ** 64 * k for x in d)
            t, u = (a / 10 ** m["dec_a"], b / 1e6) if m["quote_b"] else (b / 10 ** m["dec_b"], a / 1e6)
            fee = [fee[0] + t, fee[1] + u]
        self.live(pos, g=[str(st.growth0), str(st.growth1)], fee=fee, **{"in": inside})
        return fee

    def value(self, pos):
        """Valora la posición con el libro y los precios de ahora. → PnL neto si se cerrara al precio actual, sin el costo de cerrar."""
        v, m = self.m.view(pos.pool_id), self.m.meta.get(pos.pool_id)
        if not v or not m:
            return (pos.live or {}).get("pnl", 0.0)
        by = {}
        for k, u in db.session.query(YieldLedger.kind, db.func.sum(YieldLedger.usd)).filter_by(position_id=pos.id).group_by(YieldLedger.kind):
            by[k] = float(u)
        lv = pos.live or {}
        tok, usd = holding(v["state"], m, pos.tick_lo, pos.tick_hi, int(pos.liquidity)) if pos.liquidity else (0, 0)
        fee = lv.get("fee") or [0, 0]
        fees = owed = fee[0] * v["px"] + fee[1]
        lp = tok * v["px"] + usd
        short = by.get("perp", 0) - (pos.short_qty or 0) * v["pp"]
        pnl = sum(by.values()) + lp + owed + lv.get("tok", 0) * v["px"] - (pos.short_qty or 0) * v["pp"]
        costs = by.get("gas", 0) + by.get("perp_fee", 0) - lv.get("slip", 0)
        fees += lv.get("fees_usd", 0)                       # lo ya cobrado al retirar está en el libro
        fund = by.get("funding", 0)
        x = math.log(v["px"] / pos.px0) if pos.px0 else 0.0
        self.live(pos, pnl=pnl, lp=lp, px=v["px"], pp=v["pp"], x=x, at=int(self.clock()),
                  parts={"fees": fees, "short": short, "funding": fund, "costs": costs, "price": pnl - fees - short - fund - costs})
        db.session.commit()
        return pnl

    def _edges(self, pos, m):
        """Bordes reales del rango en ln(precio/entrada): (abajo, arriba)."""
        s = 10 ** (m["dec_a"] - m["dec_b"])
        p = [float(base.sqrt_at(t)) ** 2 * s for t in (pos.tick_lo, pos.tick_hi)]
        a, b = p if m["quote_b"] else (1 / p[1], 1 / p[0])
        return math.log(a / pos.px0), math.log(b / pos.px0)

    def watch(self, pos):
        v, m = self.m.view(pos.pool_id), self.m.meta.get(pos.pool_id)
        now = int(self.clock())
        if v is None or m is None:
            last = (pos.live or {}).get("at") or pos.opened_at
            if now - last > 900 and now - (pos.live or {}).get("blind", 0) > 6 * HOUR:
                self.live(pos, blind=now)
                db.session.commit()
                self.notify(f"⚠️ Yield {pos.sym}: 15 minutos sin precios. El stop de Binance sigue activo.")
            return
        self.fees(pos, v["state"], m)
        self.value(pos)
        lv = pos.live
        hourly = now // HOUR != lv.get("h")
        x, (a, b) = lv["x"], self._edges(pos, m)
        a, b = min(a, -1e-6), max(b, 1e-6)
        xn = x / -a * pos.width if x < 0 else x / b * pos.width
        why = None
        if abs(xn) >= URGENT * pos.width:
            why = "lower" if xn < 0 else "upper"
        elif abs(v["prem"]) > DEPEG:                       # NaN no entra: sin referencia no se decide por esto
            since = lv.get("depeg") or now
            self.live(pos, depeg=since)
            why = "depeg" if now - since >= 180 else None
        elif lv.get("depeg"):
            self.live(pos, depeg=None)
        if hourly:
            g = self.m.signal(pos.pool_id)
            mar = pol.expected_margin(g[decide.MARGIN], self.P) if g and not math.isnan(g[decide.MARGIN]) else math.inf
            why = why or pol.exit_reason(xn, pos.width, mar, self.P)
            self._funding(pos)
            s = self.b.short(pos)
            if s is not None:
                if pos.short_qty and s["qty"] < .5 * pos.short_qty:
                    why = "stop"                               # el resto lo anota el cierre
                elif s["qty"] < .98 * (pos.short_qty or 0):
                    self._external(pos, s["qty"])              # recorte parcial: la cobertura lo repone abajo
                if s["liq"] and v["pp"] > .97 * s["liq"]:
                    why = why or "liq"
            self.live(pos, h=now // HOUR)
            if not why and not lv.get("stop"):
                self._set_stop(pos)
        db.session.commit()
        if why:
            return self.start_close(pos, why)
        self.hedge(pos, v, m, hourly)

    def hedge(self, pos, v, m, hourly):
        """Lleva el short a la cantidad de token que hay en el LP y en la wallet."""
        pend = next((x for x in pos.steps or [] if x["key"].startswith("rh") and x["state"] != "ok"), None)
        if pend and not pend["ref"]:                       # nunca se envió: se recalcula
            pos.steps, pend = [x for x in pos.steps if x is not pend], None
        if not pend:
            tok, usd = holding(v["state"], m, pos.tick_lo, pos.tick_hi, int(pos.liquidity)) if pos.liquidity else (0, 0)
            tgt = (tok + (pos.live or {}).get("tok", 0)) * pos.ratio
            val, dev = tok * v["px"] + usd, (tgt - pos.short_qty) * v["pp"]
            if abs(dev) < 6 or not (hourly and pol.needs_rehedge(tgt, pos.short_qty, v["pp"], val, self.P) or abs(dev) > REHEDGE_NOW * val):
                return
            done = [x for x in pos.steps or [] if x["key"].startswith("rh")]
            pend = {"key": f"rh{len(done)}", "state": "new", "tries": 0, "ref": None, "side": "sell" if dev > 0 else "buy", "qty": abs(tgt - pos.short_qty)}
            pos.steps = [*(pos.steps or []), pend]
            db.session.commit()
        key, side, qty = pend["key"], pend["side"], pend["qty"]
        self.step(pos, key, lambda s, k: self.b.perp(pos, side, qty, s, f"{key}-{k}"), self._done_perp(pos, 1 if side == "sell" else -1))

    def _external(self, pos, real):
        """Anota lo que otro cerró del short (stop, liquidación, ADL, el usuario). `real`: unidades abiertas ahora en Binance."""
        gone = (pos.short_qty or 0) - real
        if not self.b.real or gone <= .001 * (pos.short_qty or 0) or any(x.get("perp") and x["state"] != "ok" for x in pos.steps or []):
            return
        b = self.b.buyback(pos, gone)
        if b is None:
            raise Wait("recompra")
        self._done_perp(pos, -1)(b, "externo")
        db.session.commit()

    def _funding(self, pos):
        since = (pos.live or {}).get("fund") or pos.opened_at
        seen = {r for (r,) in db.session.query(YieldLedger.ref).filter_by(position_id=pos.id, kind="funding")}
        try:
            for ref, ts, usd in self.b.funding(pos, since):
                if str(ref) not in seen:
                    db.session.add(YieldLedger(account_id=self.acc.id, position_id=pos.id, ts=ts, kind="funding", usd=usd, ref=str(ref)))
                    since = max(since, ts)
            self.live(pos, fund=since)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            log.warning(f"yield funding {pos.sym}: {e}")

    # ── Cerrar ────────────────────────────────────────────────────
    def start_close(self, pos, why):
        pos.status, pos.exit_reason = "closing", why
        db.session.commit()
        self.close(pos)

    def close(self, pos):
        """Retira el LP, vende el token y recompra el short, en ese orden: hasta el final la posición sigue cubierta."""
        now = self.clock()
        if (pos.live or {}).get("next", 0) > now:
            return
        try:
            self._settle(pos)
            if pos.liquidity:
                fee = list((pos.live or {}).get("fee") or [0.0, 0.0])

                def out(o, ref):
                    px = (self.m.view(pos.pool_id) or {}).get("px") or (pos.live or {}).get("px") or 0
                    self.book(pos, "lp", o["usd"] - fee[1], ref=ref)
                    self.book(pos, "fee", fee[1], ref=ref)
                    self.book(pos, "gas", -o["gas"], ref=ref)
                    self._tok(pos, o["tok"])
                    self.live(pos, fees_usd=fee[0] * px + fee[1], fee=[0.0, 0.0])
                    pos.liquidity = None
                if not self.b.real and self.m.view(pos.pool_id) is None:
                    raise Wait("precio")
                self.step(pos, "unlp", lambda s, n: self.b.unlp(pos, fee, s), out)
            tok = (pos.live or {}).get("tok", 0)
            v = self.m.view(pos.pool_id)
            if tok * ((v or {}).get("px") or (pos.live or {}).get("px") or 0) > .5:
                if v is None and not self.b.real:
                    raise Wait("precio")
                self.step(pos, "sell", lambda s, n: self.b.sell(pos, tok, s, n), self._done_swap(pos, -1))
            self._cover(pos)
            if not self.b.unstop(pos):
                raise Wait("stop")
            self._funding(pos)
            self.value(pos)
        except Wait:
            self.live(pos, next=now + 5)
            db.session.commit()
            return
        except Exception as e:
            n = (pos.live or {}).get("fails", 0) + 1
            self.live(pos, fails=n, error=str(e)[:200], next=now + min(600, 15 * 2 ** n))
            db.session.commit()
            log.warning(f"yield #{pos.id} {pos.sym} cierre, intento {n}: {e}")
            if n in (3, 10, 50):
                self.notify(f"🔴 Yield {pos.sym}: el cierre lleva {n} intentos fallidos. Motivo: {str(e)[:160]}. El short sigue puesto mientras haya token.")
            if pos.liquidity and self.m.view(pos.pool_id):       # aún en el pool: se mantiene cubierto
                try:
                    self.hedge(pos, self.m.view(pos.pool_id), self.m.meta[pos.pool_id], False)
                except Exception as e2:
                    log.warning(f"yield #{pos.id} cobertura durante el cierre: {e2}")
            return
        self._cool(pos.pool_id, {"lower": self.P.cooldown_h * HOUR, "upper": 0, "margin": 0}.get(pos.exit_reason, DAY))
        pos.status, pos.closed_at, pos.pnl = "closed", int(now), self.booked(pos)
        self.live(pos, pnl=pos.pnl, error=None, next=0)
        db.session.commit()
        self.notify(f"{'🟢' if pos.pnl >= 0 else '🔻'} Yield: {pos.sym} cerrada, {pos.pnl:+.2f} USD ({pos.pnl / pos.capital_usd * 100:+.2f} %)\nMotivo: {REASONS.get(pos.exit_reason, pos.exit_reason)}")

    def _settle(self, pos):
        """Antes de cerrar: aclara un ajuste de cobertura a medias, sin volver a enviarlo."""
        x = next((x for x in pos.steps or [] if x["key"].startswith("rh") and x["state"] != "ok"), None)
        if not x:
            return
        r = self.b.outcome(pos, x) if x["ref"] else "no"
        if r == "wait":
            raise Wait(x["key"])
        if r == "ok":
            self.step(pos, x["key"], None, self._done_perp(pos, 1 if x["side"] == "sell" else -1))
        else:
            pos.steps = [y for y in pos.steps if y is not x]
            db.session.commit()

    def _cover(self, pos):
        s = self.b.short(pos)
        if s is None:
            raise Wait("posición")
        whole = pos.short_qty or 0
        self._external(pos, s["qty"])
        cov = [x for x in pos.steps or [] if x["key"].startswith("cover")]
        pend = any(x["state"] != "ok" for x in cov)
        if s["qty"] > 0 or pend:
            n = sum(x["state"] == "ok" for x in cov)

            def do(sent, k):
                return self.b.perp(pos, "buy", s["qty"], sent, f"cover{n}-{k}") if s["qty"] > 0 else dict(qty=0, avg=0, fee=0)
            self.step(pos, f"cover{n}", do, self._done_perp(pos, -1))
            if self.b.real:
                left = self.b.short(pos)
                if left is None or left["qty"] > 0 or (pos.short_qty or 0) > .001 * whole:
                    raise Wait("resto del short")
        pos.short_qty = 0.0

    def booked(self, pos):
        return float(db.session.query(db.func.coalesce(db.func.sum(YieldLedger.usd), 0)).filter_by(position_id=pos.id).scalar())

    # ── Elegir y entrar ───────────────────────────────────────────
    def _cool(self, pid, secs):
        c = {k: v for k, v in ((self.acc.state or {}).get("cool") or {}).items() if v > self.clock()}
        if secs:
            c[pid] = int(self.clock() + secs)
        self.state(cool=c)

    def equity(self):
        """(capital + resultado, comprometido en posiciones)."""
        ps = self.positions()
        return capital(self.acc) + self.pnl(ps), sum(p.capital_usd or 0 for p in ps)

    def pnl(self, ps=None):
        """Resultado acumulado: cerradas, préstamo y abiertas al precio de ahora."""
        total = float(db.session.query(db.func.coalesce(db.func.sum(YieldLedger.usd), 0)).filter(YieldLedger.account_id == self.acc.id, YieldLedger.position_id.is_(None)).scalar())
        total += float(db.session.query(db.func.coalesce(db.func.sum(YieldPosition.pnl), 0)).filter(YieldPosition.account_id == self.acc.id, YieldPosition.status.in_(("closed", "failed"))).scalar())
        return total + sum(self.value(p) for p in (self.positions() if ps is None else ps))

    def candidates(self):
        """Evalúa todos los pools. → [(neto, id, estimación, tamaño, vista, señal)] que cumplen y {id: motivo} de los que no."""
        eq, used = self.equity()
        c = config(self.acc)
        cap = None if self.acc.kind == "paper" else c["max_position"]
        taken = {p.perp for p in self.positions()} | self.busy()
        cool = (self.acc.state or {}).get("cool") or {}
        best, why = [], {}
        for pid, m in self.m.meta.items():
            g, v = self.m.signal(pid), self.m.view(pid)
            if v is None or g is None:
                why[pid] = {"why": "sin señal de hoy" if g is None else "sin precio reciente"}
                continue
            r = db.session.get(YieldPool, pid)
            prem = v["prem"] if abs(v["prem"]) <= .05 else math.nan
            s = dict(perp=m["perp"], swap=.01 if r.swap_cost is None else r.swap_cost, px={0: v["px"]}, pp={0: v["pp"]}, prem={0: prem})
            w, e, size = decide.check(s, g, 0, self.P, eq, max_size=cap)
            if w is None and m["perp"] in taken:
                w = "ya hay una posición en ese activo"
            elif w is None and cool.get(pid, 0) > self.clock():
                w = "en pausa tras la última salida"
            why[pid] = {"why": w, **({k: round(float(e[k]), 5) for k in ("net", "margin", "width", "lev") if math.isfinite(e[k])} if e else {})}
            if w is None:
                best.append((e["net"], pid, e, size, v, g))
        return sorted(best, key=lambda z: -z[0]), why, eq - used

    def enter(self):
        slots = min(config(self.acc)["max_positions"], self.P.slots) - len(self.positions())
        best, why, free = self.candidates()
        for net, pid, e, size, v, g in best:
            if slots <= 0:
                why[pid]["why"] = "cupos llenos"
                continue
            if v["perp"] in {p.perp for p in self.positions()}:
                why[pid]["why"] = "ya hay una posición en ese activo"
                continue
            lev = e["lev"] if not self.b.real else max(1, int(e["lev"]))
            need = size * (1 + .5 / lev)
            if not self.b.real and need > free:
                why[pid]["why"] = "sin capital libre"
                continue
            if self.b.real:
                try:
                    no = self.b.preflight(pid, size, lev, e["width"], self.b.funds())
                except Exception as x:
                    no = f"no se pudo comprobar: {str(x)[:120]}"
                if no:
                    why[pid]["why"] = no
                    continue
            m = self.m.meta[pid]
            pos = YieldPosition(account_id=self.acc.id, pool_id=pid, sym=m["sym"], perp=m["perp"], venue=m["venue"], status="opening", opened_at=int(self.clock()), size_usd=size, capital_usd=need,
                                leverage=int(lev), width=e["width"], ratio=(m.get("sig") or {}).get("ref") or v["px"] / v["pp"], short_qty=0.0, steps=[], live={"tok": 0.0},
                                entry={"net": net, "margin": e["margin"], "sigma": g[decide.SIGMA], "up24": g[decide.UP24], "funding": g[decide.FUNDING], "density": g[decide.DENSITY],
                                       "swap": m.get("swap"), "px": v["px"], "pp": v["pp"], "prem": None if math.isnan(v["prem"]) else v["prem"]})
            db.session.add(pos)
            db.session.commit()
            slots, free = slots - 1, free - need
            why[pid]["why"] = None
            try:
                self.open(pos)
            except Wait:
                pass
        self.state(why=why, looked=int(self.clock()))

    # ── Límites y caja ────────────────────────────────────────────
    def pause(self, why):
        self.acc.status = "paused"
        self.state(reason=why)
        self.notify(f"⏸️ Yield en pausa: {why}. No abre posiciones nuevas; las abiertas se siguen vigilando.")

    def limits(self, pnl):
        """Pérdida del día o la semana sobre el capital asignado. Al pasarse, cierra todo y se detiene."""
        if not self.b.real:
            return
        now, c, cap = int(self.clock()), config(self.acc), capital(self.acc)
        since = (self.acc.config or {}).get("resumed", 0)       # al reanudar se cuenta desde ahí
        for span, lim, name in ((DAY, c["daily_loss"], "diario"), (7 * DAY, c["weekly_loss"], "semanal")):
            r = YieldEquity.query.filter(YieldEquity.account_id == self.acc.id, YieldEquity.ts >= max(now - span, since)).order_by(YieldEquity.ts).first()
            if r and pnl - r.pnl < -lim * cap:
                for p in self.positions("open"):
                    self.start_close(p, "limit")
                if self.acc.status == "on":
                    self.pause(f"se alcanzó el límite de pérdida {name} ({pnl - r.pnl:.2f} USD)")
                return

    def cash(self):
        """Dinero ocioso: interés en papel; en real, pasa USDT a USDC y presta en Kamino lo que no se use."""
        now = int(self.clock())
        st = self.acc.state or {}
        if not self.b.real:
            eq, used = self.equity()
            hrs = min(24, (now - st.get("lend_at", now)) / HOUR)
            if self.m.apy and hrs > 0:
                self.book(None, "lend", max(0, eq - used) * self.m.apy * hrs / 8760, note="Kamino")
            return self.state(lend_at=now)
        f = self.b.funds()
        if st.get("rate") and st.get("ctokens"):
            self.book(None, "lend", st["ctokens"] * (f["rate"] - st["rate"]) / 1e6, note="Kamino")
        keep = {k: round(f[k], 4) for k in ("usdc", "usdt", "lent", "sol")}
        self.state(rate=f["rate"], ctokens=f["ctokens"], funds={**keep, "fut": f["fut"], "at": now})
        if self.acc.status != "on" or self.positions("opening", "closing") or f["sol"] < .02:
            return
        moved = self.b.idle(f, config(self.acc)["lend"])
        if moved:
            f = self.b.funds()
            self.state(rate=f["rate"], ctokens=f["ctokens"], funds={**{k: round(f[k], 4) for k in ("usdc", "usdt", "lent", "sol")}, "fut": f["fut"], "at": now})

    # ── Ciclo ─────────────────────────────────────────────────────
    @staticmethod
    def asked(acc):
        """El usuario activó o reanudó: se evalúa ya, sin esperar la hora. Lo escribe la API en `config`; `state` es solo del motor."""
        return acc.status == "on" and (acc.config or {}).get("resumed", 0) > (acc.state or {}).get("looked", 0)

    def tick(self, look=False):
        for pos in self.positions():
            try:
                {"opening": self.open, "open": self.watch, "closing": self.close}[pos.status](pos)
            except Wait:
                pass
            except Exception as e:
                db.session.rollback()
                log.exception(f"yield #{pos.id} {pos.sym}: {e}")
        now, st = int(self.clock()), self.acc.state or {}
        h = now // HOUR
        if h == st.get("hour") and not look and not self.asked(self.acc):
            return
        self.state(hour=h)
        pnl = self.pnl()
        eq, used = self.equity()
        db.session.merge(YieldEquity(account_id=self.acc.id, ts=h * HOUR, pnl=pnl, equity=eq, used=used))
        db.session.commit()
        self.limits(pnl)
        if self.acc.status == "on" and not self.positions("opening"):
            self.enter()
        try:
            self.cash()
        except Exception as e:
            db.session.rollback()
            log.warning(f"yield caja: {e}")


def perps_in_use(uid):
    """Perps de Binance donde Yield tiene (o está montando) un short del usuario."""
    return {p for (p,) in db.session.query(YieldPosition.perp).join(YieldAccount, YieldAccount.id == YieldPosition.account_id)
            .filter(YieldAccount.user_id == uid, YieldAccount.kind == "real", YieldPosition.status.in_(LIVE))}


def paper_accounts():
    """Las carteras de papel del sistema: C1 y R6, en paralelo, 5.000 USD cada una."""
    out = []
    for r in pol.RULES:
        a = YieldAccount.query.filter_by(user_id=None, kind="paper", rule=r).first()
        if not a:
            a = YieldAccount(user_id=None, kind="paper", rule=r, status="on", config={"capital": 5000}, state={})
            db.session.add(a)
            db.session.commit()
        out.append(a)
    return out

