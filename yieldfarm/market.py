"""Datos de mercado en vivo: universo, lectura de pools, registro horario, señal diaria y predictor en sombra.

`Market.tick()` es barato (una o dos lecturas por ciclo) y lo usa el motor. `Market.daily()` es lento (minutos) y corre en su propio hilo.
"""
import json
import logging
import math
import os
import time
from pathlib import Path

import numpy as np

from core.database import db
from core.db_models import YieldDepth, YieldPool, YieldPosition, YieldPrediction, YieldSnapshot
from yieldfarm import defi, features as ft, series as se, solana as sol, sources as so
from yieldfarm.venues import VENUES, base

log = logging.getLogger("bot")
HOUR, DAY = 3600, 86400
MIN_TVL = float(os.environ.get("YIELD_MIN_TVL", "50000"))
ND = 62                                 # días de historia del perp (la peor subida mira 60)
NEED = se.WARM + 3                      # días de liquidez que hacen falta
SEED = Path(__file__).resolve().parent / "seed_depth.json"
MODEL = Path(__file__).resolve().parent.parent / "models" / "yield_model.joblib"


def hour_of(t):
    return int(t) // HOUR * HOUR


def day_of(t):
    return int(t) // DAY * DAY


def row_meta(r: YieldPool) -> dict:
    return dict(r.meta or {}, id=r.id, venue=r.venue, sym=r.sym, mint=r.mint, perp=r.perp)


class Market:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.st, self.meta, self.marks, self.at, self.apy = {}, {}, {}, 0, None
        self._model = None

    # ── Ciclo rápido ──────────────────────────────────────────────
    def load(self):
        self.meta = {r.id: row_meta(r) for r in YieldPool.query.filter_by(active=True)}

    def tick(self, ids=None):
        """Lee el estado de los pools (todos o `ids`) y los precios de los perps. False si alguna fuente falló: no se decide con datos viejos."""
        ids = list(ids if ids is not None else self.meta)
        pi = so.http(so.FAPI + "/fapi/v1/premiumIndex", tries=2, timeout=10)
        if not pi:
            return False
        self.marks = {x["symbol"]: (float(x["markPrice"]), float(x["lastFundingRate"] or 0)) for x in pi}
        try:
            got = sol.accounts(ids)
        except sol.ChainError as e:
            log.warning(f"yield mercado: {e}")
            return False
        now = self.clock()
        for i in ids:
            if i in got and i in self.meta:
                self.st[i] = (now, VENUES[self.meta[i]["venue"]].pool_state(i, got[i][1]))
        self.at = now
        return True

    def pool(self, pid, max_age=90):
        t, s = self.st.get(pid, (0, None))
        return s if s and self.clock() - t <= max_age else None

    def view(self, pid):
        """Lo que `decide.check` necesita, con precios de ahora. None si no hay dato fresco."""
        m, s = self.meta.get(pid), self.pool(pid)
        if not m or not s or m["perp"] not in self.marks:
            return None
        px, pp = base.token_price(s, m), self.marks[m["perp"]][0]
        ref = (m.get("sig") or {}).get("ref")
        prem = px / pp / ref - 1 if ref and pp else math.nan
        return dict(id=pid, perp=m["perp"], px=px, pp=pp, prem=prem, D=so.density(s.liquidity, float(s.sqrt), m), state=s)

    # ── Registro horario ──────────────────────────────────────────
    def record(self):
        """Una foto por pool y hora. → filas nuevas."""
        h = hour_of(self.clock())
        done = {p for (p,) in db.session.query(YieldSnapshot.pool_id).filter_by(ts=h)}
        perp, n = {}, 0
        for pid, m in self.meta.items():
            s = self.pool(pid, 1800)
            if pid in done or not s:
                continue
            p = m["perp"]
            if p not in perp:
                oi = so.http(f"{so.FAPI}/fapi/v1/openInterest?symbol={p}", tries=1, timeout=8) or {}
                k = so.http(f"{so.FAPI}/fapi/v1/klines?symbol={p}&interval=1h&endTime={h * 1000 - 1}&limit=1", tries=1, timeout=8) or []
                perp[p] = (float(oi["openInterest"]) if oi.get("openInterest") else None, float(k[-1][7]) if k else None)
            g = base.growth_usd(s, m)
            mk = self.marks.get(p, (None, None))
            db.session.add(YieldSnapshot(pool_id=pid, ts=h, px=base.token_price(s, m), density=so.density(s.liquidity, float(s.sqrt), m), growth_tok=g[0], growth_usd=g[1],
                                         perp_px=mk[0], perp_funding=mk[1], open_interest=perp[p][0], perp_vol=perp[p][1]))
            n += 1
        if h % DAY == so.ANCHOR_HOUR * HOUR:                       # lectura del día, a la misma hora que el estudio
            have = {p for (p,) in db.session.query(YieldDepth.pool_id).filter_by(day=day_of(h))}
            for pid, m in self.meta.items():
                s = self.pool(pid, 1800)
                if s and pid not in have and not m.get("dyn"):        # con comisión variable hace falta leerla de los eventos
                    db.session.add(YieldDepth(pool_id=pid, day=day_of(h), density=so.density(s.liquidity, float(s.sqrt), m), source="live"))
        db.session.commit()
        return n

    def publish(self):
        """Deja el último estado en la base para la interfaz."""
        for r in YieldPool.query.filter_by(active=True):
            v = self.view(r.id)
            if v:
                r.live = {"px": v["px"], "perp_px": v["pp"], "prem": None if math.isnan(v["prem"]) else v["prem"], "density": v["D"], "at": int(self.clock())}
        db.session.commit()

    # ── Trabajo diario ────────────────────────────────────────────
    def universe(self):
        """Acciones, índices y oro tokenizados contra USDC con perp en Binance. Sin tokens que cobren por transferirse o ejecuten programas."""
        pools = so.list_pools()
        if not pools:
            return False
        pools = [p for p in pools if p["kind"] == "tradfi" and p["tvl"] >= MIN_TVL]
        info = {}
        ms = sorted({p["mint"] for p in pools})
        for i in range(0, len(ms), 100):
            info.update(sol.mint_info(ms[i:i + 100]))
        acc = sol.accounts([p["id"] for p in pools])
        rows, seen = {r.id: r for r in YieldPool.query}, set()
        for p in pools:
            i = info.get(p["mint"])
            if p["id"] not in acc or not i or i["fee"] or i["hook"]:
                continue
            s = VENUES[p["venue"]].pool_state(p["id"], acc[p["id"]][1])
            if (s.mint1 if p["quote_b"] else s.mint0) != sol.USDC:
                continue
            r = rows.get(p["id"])
            if not r:
                r = YieldPool(id=p["id"])
                db.session.add(r)
            r.venue, r.sym, r.mint, r.perp, r.active = p["venue"], p["sym"], p["mint"], p["perp"], True
            keep = {k: (r.meta or {})[k] for k in ("sig", "swap") if k in (r.meta or {})}
            r.meta = dict({k: p[k] for k in ("name", "kind", "quote_b", "dec_a", "dec_b", "fee", "lp", "dyn", "tvl")}, program=i["program"], spacing=s.spacing, **keep)
            seen.add(p["id"])
        held = {p for (p,) in db.session.query(YieldPosition.pool_id).filter(YieldPosition.status.in_(("opening", "open", "closing")))}
        for k, r in rows.items():
            if k not in seen and k not in held:                         # una posición abierta se sigue vigilando
                r.active = False
        db.session.commit()
        self.load()
        return True

    def seed(self):
        """Primer arranque: lecturas del estudio, para no esperar horas al RPC público."""
        if db.session.query(YieldDepth.day).first() or not SEED.exists():
            return 0
        d, ids, n = json.loads(SEED.read_text()), set(self.meta), 0
        for pid, rows in d["pools"].items():
            for day, r in zip(d["days"], rows if pid in ids else []):
                if r:
                    db.session.add(YieldDepth(pool_id=pid, day=day, density=r[0], fee=r[1], source="seed"))
                    n += 1
        db.session.commit()
        return n

    def backfill(self, budget=None):
        """Liquidez de los días que falten, del más reciente al más viejo. → lecturas hechas. Se corta a los `budget` segundos."""
        t0, today = time.time(), day_of(self.clock())
        last = today if self.clock() - today > so.ANCHOR_HOUR * HOUR + HOUR else today - DAY
        days = [last - k * DAY for k in range(NEED)]
        have = {(r.pool_id, r.day) for r in YieldDepth.query.filter(YieldDepth.day >= days[-1])}
        order = [r.id for r in YieldPool.query.filter_by(active=True)]
        order.sort(key=lambda i: -(self.meta.get(i, {}).get("tvl") or 0))
        n = 0
        for d in days:
            todo = [i for i in order if (i, d) not in have]
            if not todo:
                continue
            a = so.anchor(d)
            if not a:
                continue
            for i in todo:
                if budget and time.time() - t0 > budget:
                    return n
                e = so.liq_day(self.meta[i], a[0], a[1])
                if e is None:
                    continue
                fee = [z[3] for z in e if z[3]]
                db.session.merge(YieldDepth(pool_id=i, day=d, density=float(np.median([z[1] for z in e])) if e else None, fee=float(np.median(fee)) if fee else None, source="backfill"))
                db.session.commit()
                n += 1
        return n

    def signals(self, redo=False):
        """Señal de hoy de cada pool, con datos hasta el cierre de ayer. → pools calculados."""
        today = day_of(self.clock())
        t0 = today - (ND - 1) * DAY
        depth = {}
        for r in YieldDepth.query.filter(YieldDepth.day >= today - (NEED + 2) * DAY):
            if r.density:
                depth.setdefault(r.pool_id, {})[r.day] = [[r.day, r.density, 0, r.fee]]
        perps, n = {}, 0
        for r in YieldPool.query.filter_by(active=True).all():
            if r.signal_day == today and not redo or len([d for d in depth.get(r.id, {}) if d < today]) < se.WARM - 3:
                continue
            p = row_meta(r)
            vol = so.gecko_hours(r.id, today, 1000)
            if r.perp not in perps:
                perps[r.perp] = so.perp_hours(r.perp, t0)
            if not vol or not perps[r.perp]:
                continue
            old = (r.meta or {}).get("swap_day", 0)
            if redo or old < today - (0 if (r.live or {}).get("density", 0) > 2.5e5 else 3) * DAY:       # los que se podrían operar, a diario
                c = defi.side_cost(r.mint)
                if c is not None:
                    r.swap_cost, old = c, today
            s = se.build(p, vol, depth[r.id], perps[r.perp], t0, ND, r.swap_cost if r.swap_cost is not None else .01)
            g = se.signals(s, ND)[ND - 1]
            ref = None if math.isnan(s["ref"][-1]) else float(s["ref"][-1])
            r.signal = {"g": [None if math.isnan(x) else float(x) for x in g], "ref": ref, "fee_day": float(s["fee_d"][-2]), "fee14": float(s["fee_d"][-15:-1].sum())}
            r.meta = dict(r.meta or {}, sig=r.signal, swap=r.swap_cost, swap_day=old)
            r.signal_day, r.updated_at = today, _utc()
            db.session.commit()
            self.shadow(r, s, today)
            n += 1
        self.load()
        return n

    def signal(self, pid):
        """Fila de la señal como la espera `decide.check`, o None si no es de hoy."""
        r = db.session.get(YieldPool, pid)
        if not r or not r.signal or r.signal_day != day_of(self.clock()):
            return None
        return [math.nan if x is None else x for x in r.signal["g"]]

    # ── Predictor en sombra ───────────────────────────────────────
    def shadow(self, r, s, today):
        """Guarda lo que predice el modelo, sin decidir nada, y rellena lo que pasó con las predicciones de hace 7 días."""
        try:
            if self._model is None:
                import joblib
                self._model = joblib.load(MODEL) if MODEL.exists() else {}
            q = ft.daily(s, ND)
            v = ft.build(q, ND - 1)
            if self._model and v is not None:
                x = v.reshape(1, -1)
                g = r.signal["g"]
                db.session.merge(YieldPrediction(pool_id=r.id, day=today, model=self._model["version"], predicted=float(self._model["model"].predict(x)[0]),
                                                 rule=g[6], features=[round(float(z), 5) for z in v]))
            a = slice(ND - 8, ND - 1)                                  # los 7 días cerrados
            if not (np.isnan(s["Df"][a]).any() or np.isnan(s["var"][a]).any()):
                y = ft.log_margin(s["fee_d"][a], s["Df"][a], s["var"][a])
                for p in YieldPrediction.query.filter_by(pool_id=r.id, day=today - 7 * DAY):
                    p.actual = y
            db.session.commit()
        except Exception as e:                                        # la sombra nunca frena la operación
            db.session.rollback()
            log.warning(f"yield sombra {r.sym}: {type(e).__name__}: {e}")

    def daily(self, ready=lambda: None):
        """Todo lo lento, en orden. Se puede llamar cada hora: solo hace lo que falta. `ready()` avisa de que hay señales nuevas."""
        today = day_of(self.clock())
        if not self.meta or getattr(self, "_uni", 0) != today:
            if self.universe():
                self._uni = today
        a = defi.kamino_apy()
        self.apy = a if a is not None else self.apy
        self.seed()
        k = self.signals()                                            # primero lo que ya se puede calcular; el relleno es lento
        if k:
            ready()
        n = self.backfill(budget=1500)
        if n and self.signals():
            k += 1
            ready()
        if n or k:
            log.info(f"yield diario: {n} lecturas de liquidez, señales {'nuevas' if k else 'sin cambios'}")
        cut = int(self.clock()) - 400 * DAY
        YieldSnapshot.query.filter(YieldSnapshot.ts < cut).delete()
        db.session.commit()
        return n, k


def _utc():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)
