"""Vigilante de salida: avisa por Telegram cuando cerrar una posición BSC deja el precio a favor, según cómo se entró
(analysis/exit_rule.py). Solo lee y avisa: el cierre lo lanza el usuario con el botón y vuelve a comprobar el precio.

Va en su propio hilo para no retrasar el de seguros. Un pico de basis pierde dos tercios en 15 min, así que lee cada
minuto y exige READS lecturas seguidas en zona (no un print suelto). Dos avisos:
  - verde: en zona y los pagos se agotaron (tres settlements sin cobrar, como CLOSE_SUGGESTED);
  - amarillo: en zona pero el funding aún puede pagar; dice a cuánto se renuncia. Salir siempre aquí rinde menos
    (reports/zone_study_*.md), por eso va como máximo una vez al día.
"""
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from analysis import exit_rule

log = logging.getLogger("bot.exit_watch")

INTERVAL = 60
READS = 3
REPEAT = {"green": 6 * 3600, "yellow": 24 * 3600}
BETTER_PP = 0.25               # repite antes si el resultado mejora al menos esto (pp del nocional)
PROBE_TTL = 6 * 3600           # la sonda mide los tramos al crearse: se rehace de vez en cuando
CO = timezone(timedelta(hours=-5))


def enabled() -> bool:
    return os.environ.get("EXIT_WATCH", "1") == "1"


def level(settled, next_rate, need_neg: int) -> str:
    """green = `need_neg` pagos liquidados ≤ 0 seguidos y el próximo también; yellow = lo demás."""
    dry = next_rate is not None and next_rate <= 0 and len(settled) >= need_neg and all(r <= 0 for r in settled[-need_neg:])
    return "green" if dry else "yellow"


def daily_funding_usd(pos: dict, cur: dict, perp_px: float):
    """USD por día que paga la tasa vigente. None si no se conoce."""
    if not cur or cur.get("fr") is None:
        return None
    hours = float(cur.get("ih") or pos.get("ih") or 8)
    return float(cur["fr"]) * 24 / hours * float(pos.get("perp_qty") or 0) * perp_px


def message(pos: dict, out: dict, cur: dict, lvl: str, perp_px: float, fees: float, now: datetime = None) -> str:
    """Resumen de la posición a esta hora. `fees`: comisiones pagadas al entrar, gas incluido."""
    usd = lambda v: f"{'+' if v >= 0 else '−'}${abs(v):.2f}"  # noqa: E731
    earned = float(pos.get("earned_real") or 0)
    b0 = (float(pos["entry_price"]) / float(pos["spot_entry_price"]) - 1) * 100
    daily = daily_funding_usd(pos, cur, perp_px)
    lines = ["🟢 En zona favorable y el funding se agotó: buen momento para salir." if lvl == "green"
             else "🟡 En zona favorable, pero el funding aún puede pagar.",
             f"Hora Colombia: {(now or datetime.now(CO)).astimezone(CO):%d/%m %H:%M}",
             f"Precio si cierras ahora: {usd(out['price_usd'])} ({out['price_pct']:+.2f} %)",
             f"  spot {usd(out['spot_usd'])} · short {usd(out['perp_usd'])}"
             + (f" · ya realizado {usd(out['realized_usd'])}" if out.get("realized_usd") else ""),
             f"Funding cobrado: {usd(earned)} · comisiones de entrada: −${fees:.2f}",
             f"Neto si cierras ahora: {usd(out['price_usd'] + earned - fees)}",
             f"Perp sobre spot: entrada {b0:+.2f} %, ahora {-out['basis_now']:+.2f} %"]
    if cur and cur.get("fr") is not None:
        mins = cur.get("mins_next")
        lines.append(f"Próximo pago: {float(cur['fr']) * 100:+.4f} %" + (f" en {mins:.0f} min" if mins is not None and mins >= 0 else ""))
    if lvl == "yellow" and daily and daily > 0:
        lines.append(f"Cerrar renuncia a unos ${daily:.2f} al día a la tasa actual.")
    lines.append("El precio se vuelve a comprobar antes de vender.")
    return "\n".join(lines)


class ExitWatcher:
    def __init__(self, runner):
        self.runner = runner
        self.app = runner.app
        self._probe = {}         # pos_id → (sonda, spot_qty, creada)
        self._streak = {}        # pos_id → lecturas seguidas en zona
        self._sent = {}          # (pos_id, nivel) → (ts, resultado en %)

    def start(self):
        if enabled():
            threading.Thread(target=self._loop, daemon=True, name="exit-watch").start()

    def _loop(self):
        time.sleep(90)
        while True:
            try:
                self.tick()
            except Exception as e:
                log.exception(f"exit watch: {e}")
            time.sleep(INTERVAL)

    def _positions(self):
        from core.db_models import ExecutionJob, UserPosition
        from core.db_persistence import DBPersistence
        with self.app.app_context():
            busy = {j.position_id for j in ExecutionJob.query.filter(
                ExecutionJob.status.in_(("queued", "running", "armed")), ExecutionJob.position_id.isnot(None)).all()}
            rows = UserPosition.query.filter(UserPosition.status == "active", UserPosition.spot_venue == "bsc").all()
            dbp = DBPersistence()
            return [(r.user_id, dbp._pos_to_dict(r)) for r in rows
                    if r.id not in busy and r.source in ("auto", "imported") and (r.spot_qty or 0) > 0 and (r.perp_qty or 0) > 0]

    def tick(self):
        live = self._positions()
        ids = {int(p["id"]) for _, p in live}
        for d in (self._probe, self._streak):
            for k in [k for k in d if k not in ids]:
                d.pop(k)
        for uid, pos in live:
            try:
                self._check(uid, pos)
            except Exception as e:
                self._probe.pop(int(pos["id"]), None)
                self._streak.pop(int(pos["id"]), None)
                log.info(f"exit watch {pos.get('symbol')} pos={pos['id']}: {e}")

    def _read(self, uid, pos):
        pid, qty, now = int(pos["id"]), float(pos["spot_qty"]), time.time()
        probe, q, born = self._probe.get(pid) or (None, 0, 0)
        if probe is None or q != qty or now - born > PROBE_TTL:
            from execution.jobs import position_token
            with self.app.app_context():
                token = position_token(pos) or {}
            probe = self.runner._make_probe({"kind": "close", "user_id": uid, "params": {"position_id": pid, "token": token}})
            self._probe[pid] = (probe, qty, now)
        return probe.read()

    def _check(self, uid, pos):
        pid, read = int(pos["id"]), self._read(uid, pos)
        if not read.get("px") or read.get("basis_pct") is None:
            self._streak.pop(pid, None)
            return
        ask = read["px"] / (1 + read["basis_pct"] / 100)
        out = exit_rule.close_now(pos, read["px"], ask)
        if not out or out["price_usd"] < 0:
            self._streak.pop(pid, None)
            return
        self._streak[pid] = self._streak.get(pid, 0) + 1
        if self._streak[pid] < READS:
            return
        from portfolio.manager import position_fees
        from scanner.worker import CLOSE_NEG_SETTLED, settled_rates
        cur = self._market(pos)
        lvl = level(settled_rates(pos), (cur or {}).get("fr"), CLOSE_NEG_SETTLED)
        now = time.time()
        ts, best = self._sent.get((pid, lvl)) or (0, None)
        if best is not None and now - ts < REPEAT[lvl] and out["price_pct"] < best + BETTER_PP:
            return
        self._sent[(pid, lvl)] = (now, out["price_pct"])
        self._alert(uid, pos, message(pos, out, cur, lvl, ask, float(position_fees(pos)[0] or 0)), lvl)

    def _market(self, pos):
        w = self.runner.worker
        try:
            with w.state_manager.lock:
                return dict(w._find_data(pos, w.state_manager.state.get("all_data", [])) or {}) or None
        except Exception as e:
            log.debug(f"mercado {pos.get('symbol')}: {e}")
            return None

    def _alert(self, uid, pos, text, lvl):
        w = self.runner.worker
        if not w or not w.email_notifier:
            return
        ts, sym = int(time.time()), pos.get("symbol", "")
        log.info(f"zona de salida {sym} pos={pos['id']} ({lvl})")
        w._dispatch_alerts_per_user([{
            "type": "EXIT_ZONE", "severity": "INFO", "symbol": sym, "exchange": "", "user_id": uid, "funding_ts": ts,
            "dedup_key": f"EXIT_ZONE_{sym}_{uid}_{pos['id']}_{lvl}_{ts}", "message": text,
            "action": {"kind": "EXIT_ZONE", "position_id": int(pos["id"])}}])
