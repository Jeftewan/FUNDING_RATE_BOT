"""Background monitor — v8.4 minimal API calls.

Scans happen in 3 moments:
1. ~10 min before a funding payment (verify rate is still good, alerts)
2. ~3 min after a funding payment (capture exact settled rate from
   exchange history + refresh next_funding_ts in one pass)
3. Manual scan (user clicks button)

NO periodic scan loop. Monitor runs every 30s checking timestamps
locally (zero API calls) and triggers scans only when needed.
"""
import time
import logging
import threading
from datetime import datetime
from analysis.indicators import detect_exceptional
from analysis import ml_scorer

log = logging.getLogger("bot")

# Pre-payment scan: minutes before payment to trigger verification scan
PRE_PAYMENT_SCAN_MINS = 10
# Post-settlement delay: seconds after the actual settlement before the
# post-payment scan fires. Gives the exchange time to (a) expose the
# settled rate via fetch_funding_rate_history and (b) update
# nextFundingTime to the following period. Replaces the old
# POST_PAYMENT_SCAN_MINS + REFRESH_AFTER_PAYMENT_SECS pair.
POST_SETTLEMENT_DELAY_SECS = 3 * 60
# Tolerance (in seconds) when matching a settlement timestamp against
# historical entries returned by the exchange / DB snapshots.
SETTLEMENT_RATE_TOLERANCE_SECS = 120
# Si la tasa liquidada aún no aparece en el historial, se reintenta durante
# este tiempo antes de caer a la tasa vigente (no grabar la predicha de inmediato).
SETTLEMENT_RETRY_SECS = 15 * 60
# Scan periódico aunque no haya posiciones: oportunidades, snapshots y alertas
# de excepcionales siempre frescos (antes sin posiciones el bot quedaba mudo).
PERIODIC_SCAN_SECS = 3600
PERIODIC_SCAN_OFFSET_SECS = 4 * 60      # :04 de cada hora → tras los settlements de :00
# Liquidación: fracción de la distancia a liquidación del short que, al
# consumirse, dispara la alarma LIQUIDATION_PROXIMITY. Con margen aislado la
# liquidación del short está ~1/leverage por encima de la entrada; 0.70 avisa
# al consumir el 70% de ese recorrido (deja colchón vs. el maintenance-margin).
LIQ_PROXIMITY_THRESHOLD = 0.70
# CLOSE_SUGGESTED: liquidados seguidos ≤ 0 (además del próximo ≤ 0) → 3 settlements sin cobrar.
CLOSE_NEG_SETTLED = 2


def settled_rates(pos: dict) -> list:
    """Tasas de los pagos de funding liquidados (sin entradas de auditoría), en orden.
    Sin historial de pagos → la última tasa usada si hubo algún pago."""
    out = []
    for p in pos.get("payments") or []:
        if p.get("kind") or "rate" not in p:
            continue
        try:
            out.append(float(p["rate"]))
        except (TypeError, ValueError):
            continue
    if not out and pos.get("payment_count", 0) and pos.get("last_fr_used") is not None:
        out = [float(pos["last_fr_used"])]
    return out
# Low, fixed floor used when scanning the opportunity universe. Per-user
# volume filtering is done client-side from the Filtros panel, so the scan
# itself only drops genuinely illiquid noise. DeFi venues that report
# volume_24h=0 (unknown) are not excluded by this floor.
SCAN_MIN_VOLUME = 100_000


class ScannerWorker:
    def __init__(self, exchange_manager, arbitrage_scanner, state_manager,
                 coinglass_client, config, email_notifier=None,
                 defi_manager=None):
        self.exchange_manager = exchange_manager
        self.arb_scanner = arbitrage_scanner
        self.state_manager = state_manager
        self.coinglass = coinglass_client
        self.config = config
        self.email_notifier = email_notifier
        self.defi_manager = defi_manager
        self._flask_app = None  # Set by app.py for DB access
        self._started = False
        self._last_scan_ts = 0
        self._scan_lock = threading.Lock()
        # {event_key: timestamp} — purged by age in _cleanup_events.
        self._scanned_events: dict = {}
        # {alert_dedup_key: timestamp} — purged by age in _cleanup_events.
        # Keys are the same dedup_key carried on each alert dict so we never
        # re-emit a key for the same funding window.
        self._notified_alerts: dict = {}
        self._sl_tp_review_sent = {}  # {position_id: last_sent_timestamp}
        self._db_persist = None  # Lazy-init DBPersistence
        self._last_switch_analysis = 0  # Timestamp of last switch analysis
        self._switch_results = {}  # {position_id: switch_analysis_result}
        self._prev_exceptional_keys = set()  # Exceptional keys from previous scan
        self._mf_collector = None   # MarketFeatureCollector (lazy)
        self._mf_hour = None        # hora UTC ya recolectada / en curso
        self._mf_purge_day = None

    def start(self):
        if self._started:
            return
        self._started = True
        # Only ONE thread — the monitor. No periodic scan loop.
        threading.Thread(target=self._monitor_loop, daemon=True).start()
        log.info("Monitor started (scans only on payment events + manual)")

    # ── Monitor Loop (runs every 30s, ZERO api calls) ─────────

    def _monitor_loop(self):
        """Every 30s: check payment schedule locally, trigger scan if needed."""
        # Initial scan to have data on first load
        time.sleep(5)
        try:
            log.info("Initial scan on startup...")
            self._run_scan()
        except Exception as e:
            log.error(f"Initial scan failed: {e}")

        while True:
            try:
                self._monitor_tick()
            except Exception as e:
                log.exception(f"Monitor error: {e}")
            time.sleep(30)

    def _periodic_scan_key(self, now: float):
        """Clave del scan horario si toca (≥ :04 de la hora y sin scan reciente).

        Los settlements de Binance caen en horas en punto; a :04 el exchange ya
        publicó las tasas liquidadas. Si un scan por evento ya corrió en esta
        hora (o hace < 30 min) no se repite.
        """
        hour_start = int(now // PERIODIC_SCAN_SECS) * PERIODIC_SCAN_SECS
        if now - hour_start < PERIODIC_SCAN_OFFSET_SECS:
            return None
        if self._last_scan_ts >= hour_start + PERIODIC_SCAN_OFFSET_SECS or now - self._last_scan_ts < 1800:
            return None
        return f"periodic_{hour_start}"

    def _get_db_persist(self):
        """Lazy-init DBPersistence."""
        if self._db_persist is None and self._flask_app:
            from core.db_persistence import DBPersistence
            self._db_persist = DBPersistence()
        return self._db_persist

    def _load_all_positions_from_db(self) -> list:
        """Load all active positions from DB (all users). Returns list of dicts."""
        if not self._flask_app:
            return []
        try:
            with self._flask_app.app_context():
                db_persist = self._get_db_persist()
                if not db_persist:
                    return []
                db_positions = db_persist.get_all_active_positions()
                out = [self._db_pos_to_dict(p) for p in db_positions]
                self._attach_real_liquidation(out)
                return out
        except Exception as e:
            log.error(f"Failed to load positions from DB: {e}")
            return []

    @staticmethod
    def _attach_real_liquidation(positions: list):
        """Precio de liquidación REAL (positionRisk vía sync) en posiciones Binance."""
        uids = {p["user_id"] for p in positions if (p.get("exchange") or "").lower() == "binance"}
        if not uids:
            return
        try:
            from core.db_models import UserAccountSnapshot
            snaps = UserAccountSnapshot.query.filter(
                UserAccountSnapshot.user_id.in_(uids),
                UserAccountSnapshot.exchange == "binance").all()
        except Exception as e:
            log.debug(f"liq snapshot load failed: {e}")
            return
        liq = {}
        for sn in snaps:
            for rp in (sn.data_json or {}).get("positions") or []:
                if rp.get("side") == "short" and rp.get("liq_price"):
                    liq[(sn.user_id, (rp.get("symbol") or "").upper())] = rp["liq_price"]
        for p in positions:
            v = liq.get((p["user_id"], (p.get("symbol") or "").upper()))
            if v and (p.get("exchange") or "").lower() == "binance":
                p["liq_price"] = v

    @staticmethod
    def _db_pos_to_dict(pos) -> dict:
        """Convert a UserPosition ORM object to a dict for scanner use."""
        return {
            "db_id": pos.id,
            "user_id": pos.user_id,
            "id": str(pos.id),
            "symbol": pos.symbol,
            "exchange": pos.exchange,
            "mode": pos.mode,
            "entry_fr": pos.entry_fr,
            "entry_price": pos.entry_price,
            "entry_time": pos.entry_time,
            "capital_used": pos.capital_used,
            "leverage": pos.leverage or 1,
            "exposure": pos.exposure or (pos.capital_used / 2),
            "ih": pos.ih,
            "earned_real": pos.earned_real,
            "last_earn_update": pos.last_earn_update or (pos.entry_time / 1000 if pos.entry_time else 0),
            "last_fr_used": pos.last_fr_used or 0,
            "long_exchange": pos.long_exchange or "",
            "short_exchange": pos.short_exchange or "",
            "payment_count": pos.payment_count or 0,
            "avg_rate": pos.avg_rate or 0,
            "entry_fees": pos.entry_fees or 0,
            "exit_fees_est": getattr(pos, "exit_fees_est", 0) or 0,
            "entry_fees_real": getattr(pos, "entry_fees_real", None),
            "exit_fees_real": getattr(pos, "exit_fees_real", None),
            "source": getattr(pos, "source", "") or "manual",
            "earnings_source": getattr(pos, "earnings_source", "") or "estimated",
            "spot_qty": getattr(pos, "spot_qty", None),
            "perp_qty": getattr(pos, "perp_qty", None),
            "spot_venue": getattr(pos, "spot_venue", "") or "",
            "payments": pos.payments_json or [],
        }

    def _monitor_tick(self):
        """Single monitor tick — check positions, trigger scans if needed.

        Loads positions from DB (all users), checks payment triggers,
        updates earnings, and generates alerts.
        """
        scan_reason = None
        alerts = []
        now = time.time()

        # Load positions from DB (all users' active positions)
        positions = self._load_all_positions_from_db()

        with self.state_manager.lock:
            s = self.state_manager.state
            all_data = s.get("all_data", [])
            defi_data = s.get("defi_data", [])

            self._refresh_mins_next(all_data, now, defi_data)

            # Optimize: deduplicate positions by (symbol, exchange) for trigger checks
            # Multiple users with same symbol/exchange only need ONE trigger check
            triggered_keys = []
            triggered_labels = []
            periodic_key = self._periodic_scan_key(now)
            if periodic_key and periodic_key not in self._scanned_events:
                triggered_keys.append(periodic_key)
                triggered_labels.append("Scan horario")
            combined = all_data + defi_data
            seen_pairs = set()  # (symbol, exchange) already checked

            for pos in positions:
                sym = pos["symbol"]
                ex = pos["exchange"]
                if pos.get("mode") == "cross_exchange":
                    pair_key = f"{sym}_{pos.get('long_exchange', '')}_{pos.get('short_exchange', ex)}"
                else:
                    pair_key = f"{sym}_{ex}"
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)

                # Each leg of the position has its own funding schedule.
                # For cross_exchange we evaluate both legs independently.
                legs = []
                if pos.get("mode") == "cross_exchange":
                    long_ex = pos.get("long_exchange", "")
                    short_ex = pos.get("short_exchange", pos.get("exchange", ""))
                    long_d = next(
                        (d for d in combined
                         if d["symbol"] == sym and d["exchange"] == long_ex),
                        None,
                    )
                    short_d = next(
                        (d for d in combined
                         if d["symbol"] == sym and d["exchange"] == short_ex),
                        None,
                    )
                    if long_d:
                        legs.append((long_ex, long_d))
                    if short_d:
                        legs.append((short_ex, short_d))
                else:
                    cur = self._find_data(pos, all_data, defi_data)
                    if cur:
                        legs.append((ex, cur))

                for leg_ex, leg in legs:
                    mn = leg.get("mins_next", -1)
                    nts = leg.get("next_funding_ts", 0)
                    ih = leg.get("ih", 8)
                    interval_secs = max(1, int(ih) * 3600)

                    # PRE: 1-10 min before next payment (rate verification + alerts)
                    if PRE_PAYMENT_SCAN_MINS >= mn > 0:
                        pre_key = f"pre_{sym}_{leg_ex}_{nts}"
                        if pre_key not in self._scanned_events:
                            triggered_keys.append(pre_key)
                            triggered_labels.append(
                                f"Pre-pago {sym}@{leg_ex} en {mn:.0f}min"
                            )

                    # POST: settlement happened ≥ POST_SETTLEMENT_DELAY_SECS ago
                    # (and within the current interval, so we don't backfill old
                    # payments). Captures the exact settled rate via history and
                    # refreshes next_funding_ts in a single pass.
                    last_pay = self._calc_last_payment_ts(nts, interval_secs, now)
                    if last_pay > 0:
                        elapsed = now - last_pay
                        if POST_SETTLEMENT_DELAY_SECS <= elapsed < interval_secs:
                            post_key = f"post_{sym}_{leg_ex}_{int(last_pay)}"
                            if post_key not in self._scanned_events:
                                triggered_keys.append(post_key)
                                triggered_labels.append(f"Pago {sym}@{leg_ex}")

            if triggered_keys:
                scan_reason = " + ".join(triggered_labels)
                now_ts = time.time()
                for ek in triggered_keys:
                    self._scanned_events[ek] = now_ts

        # Trigger scan if needed (outside lock)
        if scan_reason:
            log.info(f"Scan trigger: {scan_reason}")
            try:
                self._run_scan()
            except Exception as e:
                log.error(f"Triggered scan failed: {e}")

        # Process earnings and alerts (re-read market data after possible scan).
        # Se copia el estado bajo el lock y se procesa FUERA: resolver la tasa
        # liquidada es una llamada de red y antes bloqueaba todas las rutas API.
        with self.state_manager.lock:
            s = self.state_manager.state
            self._refresh_mins_next(s.get("all_data", []), time.time(), s.get("defi_data", []))
            all_data = [dict(d) for d in s.get("all_data", [])]
            defi_data = [dict(d) for d in s.get("defi_data", [])]
            outlook = dict(s.get("position_outlook") or {})
        combined = all_data + defi_data

        if not combined:
            log.debug(f"Monitor tick: no market data (all_data={len(all_data)}, defi={len(defi_data)})")
        elif positions:
            self._update_earnings_db(positions, combined)
            alerts = self._check_alerts_db(positions, combined, outlook)
            alerts.extend(self._check_sl_tp_reviews(positions))
            with self.state_manager.lock:
                self.state_manager.state["alerts"] = alerts

                if not alerts and int(now) % 300 < 35:
                    for pos in positions:
                        log.info(f"  Monitor {pos['symbol']} ({pos.get('mode','spot_perp')}): "
                                 f"entry_fr={pos['entry_fr']*100:.4f}%, "
                                 f"last_fr={pos.get('last_fr_used',0)*100:.4f}%")

        # Save updated earnings to DB in background
        if positions and self._flask_app:
            updated = [p for p in positions if p.get("_earnings_updated")]
            if updated:
                threading.Thread(
                    target=self._batch_save_earnings,
                    args=(updated,),
                    daemon=True
                ).start()

        # Switch analysis removed from auto-loop — now on-demand via /api/positions/ai

        # Send Telegram alerts — route per-user so each user gets their own alerts.
        if alerts:
            log.info(f"Alerts detected: {[a['type'] for a in alerts]}")
            if self.email_notifier:
                try:
                    sent = self._dispatch_alerts_per_user(alerts)
                    log.info(f"Telegram: {sent}/{len(alerts)} alert(s) sent")
                    # Register ALL dispatched alerts in _notified_alerts regardless
                    # of whether they were actually sent or dedup-skipped at the
                    # Telegram layer.  Without this, dedup-skipped alerts would
                    # keep being re-generated on every tick, flooding the logs.
                    from notifications.email import build_alert_dedup_key
                    now_ts = time.time()
                    for a in alerts:
                        self._notified_alerts[build_alert_dedup_key(a)] = now_ts
                    with self.state_manager.lock:
                        self.state_manager.state["alerts"] = []
                except Exception as e:
                    log.error(f"Telegram dispatch error: {e}")

        self._cleanup_events()

    def _dispatch_alerts_per_user(self, alerts: list) -> int:
        """Send each alert using the Telegram credentials of its owning user.

        Groups alerts by user_id, loads each user's config from DB, then sends
        with explicit credentials (no shared-state mutation, no cross-user
        races). Orphan alerts (no user_id) are dropped with a warning rather
        than routed to whoever was last in state.
        """
        if not self.email_notifier:
            return 0

        by_user: dict = {}
        for a in alerts:
            uid = a.get("user_id")
            if uid:
                by_user.setdefault(uid, []).append(a)
            else:
                log.warning(f"Discarding orphan alert (no user_id): "
                            f"{a.get('type')} {a.get('symbol')}")

        if not by_user:
            return 0

        sent_total = 0
        for uid, user_alerts in by_user.items():
            cfg = self._load_user_telegram_config(uid)
            if not cfg or not cfg.get("email_enabled") or not cfg.get("tg_chat_id") or not cfg.get("tg_bot_token"):
                log.warning(
                    f"Telegram: skipping {len(user_alerts)} alert(s) for user {uid} "
                    f"(config incomplete/disabled)"
                )
                continue

            actions = cfg.get("tg_actions_enabled") and self._flask_app
            if actions:
                self._tg_actions(uid, user_alerts, "attach")
            try:
                sent_total += self.email_notifier.send_alerts(
                    user_alerts,
                    chat_id=cfg["tg_chat_id"],
                    token=cfg["tg_bot_token"],
                )
            except Exception as e:
                log.error(f"Telegram send failed for user {uid}: {e}")
            if actions:
                self._tg_actions(uid, user_alerts, "record_sent")

        return sent_total

    def _tg_actions(self, uid, alerts, step):
        """Botones de Telegram (notifications/tg_actions.py): attach antes de enviar,
        record_sent después. Un fallo solo deja la alerta sin botones."""
        from notifications import tg_actions
        fn = getattr(tg_actions, step)
        for a in alerts:
            if not (a.get("action") or a.get("type") in tg_actions.REBALANCE_TYPES):
                continue
            try:
                with self._flask_app.app_context():
                    fn(uid, a) if step == "attach" else fn(a)
            except Exception as e:
                log.warning(f"tg_actions.{step} {a.get('type')} user={uid}: {e}")
                a.pop("reply_markup", None)

    def _load_user_telegram_config(self, user_id) -> dict:
        """Load a user's Telegram config from DB."""
        if not self._flask_app:
            return {}
        try:
            with self._flask_app.app_context():
                db_persist = self._get_db_persist()
                if not db_persist:
                    return {}
                us = db_persist.load_user_state(user_id)
                return {
                    "email_enabled": us.get("email_enabled", False),
                    "tg_chat_id": us.get("tg_chat_id", ""),
                    "tg_bot_token": us.get("tg_bot_token", ""),
                    "tg_actions_enabled": us.get("tg_actions_enabled", False),
                }
        except Exception as e:
            log.error(f"Failed to load Telegram config for user {user_id}: {e}")
            return {}

    def _broadcast_alerts_all_users(self, alerts: list) -> int:
        """Send alerts to every user who has Telegram notifications enabled.

        Used for market-wide alerts (EXCEPTIONAL_OPPORTUNITY, etc.) that are
        not tied to a specific user's position.
        """
        if not self.email_notifier or not alerts or not self._flask_app:
            return 0

        try:
            with self._flask_app.app_context():
                db_persist = self._get_db_persist()
                if not db_persist:
                    return 0
                user_configs = db_persist.get_all_users_telegram()
        except Exception as e:
            log.error(f"Broadcast: failed to load user configs: {e}")
            return 0

        if not user_configs:
            log.debug("Broadcast: no users with Telegram enabled, skipping")
            return 0

        from notifications.email import build_alert_dedup_key
        sent_total = 0
        for cfg in user_configs:
            uid = cfg["user_id"]
            # Personalize each alert copy with the recipient's user_id so the
            # per-user dedup_key (built by build_alert_dedup_key) is distinct.
            per_user_alerts = []
            for a in alerts:
                a2 = dict(a)
                a2["user_id"] = uid
                a2["dedup_key"] = build_alert_dedup_key(a2)
                per_user_alerts.append(a2)
            try:
                sent_total += self.email_notifier.send_alerts(
                    per_user_alerts,
                    chat_id=cfg["tg_chat_id"],
                    token=cfg["tg_bot_token"],
                )
            except Exception as e:
                log.error(f"Broadcast: send failed for user {uid}: {e}")

        return sent_total

    def _batch_save_earnings(self, positions: list):
        """Save earnings for multiple positions to DB (background thread)."""
        if not self._flask_app:
            return
        try:
            with self._flask_app.app_context():
                db_persist = self._get_db_persist()
                if not db_persist:
                    return
                for pos in positions:
                    db_persist.update_position_earnings(
                        pos["db_id"],
                        earned=pos.get("earned_real", 0),
                        payment_count=pos.get("payment_count", 0),
                        avg_rate=pos.get("avg_rate", 0),
                        last_fr=pos.get("last_fr_used", 0),
                        payments=pos.get("payments", []),
                        ih=pos.get("ih"),
                    )
                log.debug(f"Saved earnings for {len(positions)} positions to DB")
        except Exception as e:
            log.error(f"Batch earnings save failed: {e}")

    def _refresh_mins_next(self, all_data: list, now: float,
                            defi_data: list = None):
        """Recalculate mins_next from next_funding_ts. Zero API calls."""
        for d in all_data:
            nts = d.get("next_funding_ts", 0)
            if nts and nts > 0:
                d["mins_next"] = max(0, (nts / 1000 - now) / 60)
        if defi_data:
            for d in defi_data:
                nts = d.get("next_funding_ts", 0)
                if nts and nts > 0:
                    d["mins_next"] = max(0, (nts / 1000 - now) / 60)

    def run_switch_analysis(self, positions: list, alerts: list = None):
        """Run switch analysis for active positions against current opportunities.
        Called on-demand from /api/positions/ai endpoint.
        """
        from analysis.switch_analyzer import analyze_switch

        with self.state_manager.lock:
            s = self.state_manager.state
            opportunities = s.get("opportunities", []) + s.get("defi_opportunities", [])
            all_data = s.get("all_data", []) + s.get("defi_data", [])
            outlook = dict(s.get("position_outlook") or {})

        if not opportunities:
            return
        for pos in positions:
            o = outlook.get(f"{pos.get('symbol')}_{pos.get('exchange')}") or {}
            pos["_outlook_pred"] = o.get("pred")

        db_persist = None
        if self._flask_app:
            with self._flask_app.app_context():
                db_persist = self._get_db_persist()

                for pos in positions:
                    pos_id = str(pos.get("id", ""))
                    if not pos.get("earned_real"):
                        continue  # Skip positions with no earnings yet

                    result = analyze_switch(
                        pos, opportunities, all_data, db_persist
                    )
                    self._switch_results[pos_id] = result

                    # Generate alert if SWITCH recommended (only if alerts list provided)
                    if alerts is not None and result["recommendation"] == "SWITCH":
                        best = result.get("best_switch")
                        if best:
                            # Daily bucket — at most one SWITCH alert per
                            # position per day per target.
                            day = datetime.now().strftime("%Y%m%d")
                            alert_key = (
                                f"SWITCH_OPPORTUNITY_{pos.get('symbol','')}_"
                                f"{pos_id}_{pos.get('user_id','')}_"
                                f"{best.get('symbol','')}_{best.get('exchange','')}_{day}"
                            )
                            if alert_key not in self._notified_alerts:
                                alerts.append({
                                    "type": "SWITCH_OPPORTUNITY",
                                    "severity": "INFO",
                                    "symbol": pos.get("symbol", ""),
                                    "exchange": pos.get("exchange", ""),
                                    "user_id": pos.get("user_id"),
                                    "funding_ts": day,
                                    "dedup_key": alert_key,
                                    "message": (
                                        f"Alternativa superior: {best['symbol']} en {best['exchange']} "
                                        f"APR {best['apr']:.1f}%. "
                                        f"Beneficio neto: ${best['adjusted_switch_value']:.2f}. "
                                        f"Break-even: {best['break_even_h']:.0f}h"
                                    ),
                                })
                                self._notified_alerts[alert_key] = time.time()

                # Drop switch results of closed positions to bound memory.
                active_ids = {str(p.get("id", "")) for p in positions}
                self._switch_results = {
                    k: v for k, v in self._switch_results.items()
                    if k in active_ids
                }

                log.info(f"Switch analysis: {len(self._switch_results)} positions analyzed")

    def _cleanup_events(self):
        """Remove old tracking entries to avoid memory growth.

        Age-based purge — the dedup keys carry their own funding-window
        bucket so distinct buckets produce distinct keys; we only need to
        forget keys that are safely past their window.  No wholesale clear()
        that would let an in-flight alert re-fire.
        """
        now = time.time()

        # Scanned events: 12h is more than any single funding interval.
        cutoff_events = now - 12 * 3600
        self._scanned_events = {
            k: ts for k, ts in self._scanned_events.items() if ts > cutoff_events
        }
        if len(self._scanned_events) > 2000:
            # Defensive cap: drop oldest half.
            keep = sorted(self._scanned_events.items(), key=lambda kv: kv[1])
            self._scanned_events = dict(keep[len(keep) // 2:])

        # Notified alerts: 24h covers all funding windows + daily buckets
        # (EXCEPTIONAL/SWITCH).  Persistent dedup in the DB (notification_log)
        # is the source of truth across restarts; this is just the in-process
        # short-cut.
        cutoff_alerts = now - 24 * 3600
        self._notified_alerts = {
            k: ts for k, ts in self._notified_alerts.items() if ts > cutoff_alerts
        }
        if len(self._notified_alerts) > 2000:
            keep = sorted(self._notified_alerts.items(), key=lambda kv: kv[1])
            self._notified_alerts = dict(keep[len(keep) // 2:])

        # _sl_tp_review_sent stores timestamps, purge entries older than 24h.
        cutoff = now - 86400
        self._sl_tp_review_sent = {
            k: v for k, v in self._sl_tp_review_sent.items() if v > cutoff
        }

    # ── Scan (called only by triggers or manual) ──────────────

    def _run_scan(self):
        with self._scan_lock:
            try:
                self._run_scan_inner()
            except Exception:
                with self.state_manager.lock:
                    self.state_manager.set("scanning", False)
                raise

    def _run_scan_inner(self):
        log.info("Scan starting...")
        with self.state_manager.lock:
            self.state_manager.set("status", "Escaneando...")
            self.state_manager.set("scanning", True)
            # Scan a broad universe with a low fixed floor; per-user volume
            # filtering happens client-side in the Filtros panel.
            min_volume = SCAN_MIN_VOLUME

        # 1. Fetch rates from all exchanges via CCXT
        all_rates = self.exchange_manager.fetch_all_funding_rates()

        # Build flat all_data list
        all_data = []
        for exchange, rates in all_rates.items():
            for fr in rates:
                all_data.append(fr.to_dict())

        if not all_data:
            with self.state_manager.lock:
                self.state_manager.update(
                    status="Error: sin conexion",
                    last_error="Sin conexion a exchanges",
                    scanning=False,
                )
            return

        # 2. Try Coinglass for additional data
        cg_opps = []
        if self.coinglass and self.config.COINGLASS_API_KEY:
            try:
                cg_opps = self.coinglass.fetch_arbitrage_opportunities()
                log.info(f"Coinglass: {len(cg_opps)} opportunities")
            except Exception as e:
                log.warning(f"Coinglass fetch failed: {e}")

        # 3. Scan for spot-perp opportunities
        spot_perp_opps = self.arb_scanner.scan_spot_perp_opportunities(
            all_rates, min_volume=min_volume
        )

        # 3b. Pronóstico del modelo para cada posición spot_perp abierta (aunque
        # su tasa ya no la deje entre los candidatos): base de CLOSE_SUGGESTED y
        # del "APR neto esperado" que ve el usuario en Posiciones.
        position_outlook = self._position_outlook(all_rates, spot_perp_opps)

        # 4. Scan for cross-exchange opportunities
        cross_ex_opps = self.arb_scanner.scan_cross_exchange_opportunities(
            all_rates, min_volume=min_volume
        )

        # 5. Fetch DeFi rates (parallel with CEX scan results)
        defi_rates = {}
        defi_data = []
        defi_opportunities = []
        if self.defi_manager:
            try:
                defi_rates = self.defi_manager.fetch_all_funding_rates()
                for exchange, rates in defi_rates.items():
                    for fr in rates:
                        defi_data.append(fr.to_dict())

                # DeFi cross-exchange opportunities (same logic as CEX).
                # DeFi venues reporting volume_24h=0 (unknown) pass the floor.
                defi_cross = self.arb_scanner.scan_cross_exchange_opportunities(
                    defi_rates, min_volume=min_volume
                )
                for o in defi_cross:
                    d = o.to_dict()
                    d["_id"] = f"{d['symbol']}_{d['long_exchange']}_{d['short_exchange']}_defi_cross"
                    d["is_defi"] = True
                    defi_opportunities.append(d)

                # Also scan CEX vs DeFi cross-exchange. The DeFi leg may report
                # volume_24h=0 (unknown), which is treated as passing the floor.
                combined_rates = {**all_rates, **defi_rates}
                cex_defi_cross = self.arb_scanner.scan_cross_exchange_opportunities(
                    combined_rates, min_volume=min_volume
                )
                for o in cex_defi_cross:
                    d = o.to_dict()
                    oid = f"{d['symbol']}_{d['long_exchange']}_{d['short_exchange']}_mixed_cross"
                    d["_id"] = oid
                    le = d.get("long_exchange", "")
                    se = d.get("short_exchange", "")
                    defi_exs = set(getattr(self.config, 'DEFI_EXCHANGES', []))
                    is_mixed = (le in defi_exs) != (se in defi_exs)
                    if is_mixed or (le in defi_exs and se in defi_exs):
                        d["is_defi"] = True
                        # Avoid duplicates
                        if not any(x["_id"] == oid for x in defi_opportunities):
                            defi_opportunities.append(d)

                defi_opportunities.sort(key=lambda o: o.get("score", 0), reverse=True)
                log.info(f"DeFi: {len(defi_data)} pairs, {len(defi_opportunities)} opportunities")
            except Exception as e:
                log.error(f"DeFi scan error: {e}")

        # 6. Build unified CEX opportunities list
        opportunities = []
        for o in spot_perp_opps:
            d = o.to_dict()
            d["_id"] = f"{d['symbol']}_{d['exchange']}_spot_perp"
            opportunities.append(d)
        for o in cross_ex_opps:
            d = o.to_dict()
            d["_id"] = f"{d['symbol']}_{d['long_exchange']}_{d['short_exchange']}_cross"
            opportunities.append(d)

        # Sort by score DESC
        opportunities.sort(key=lambda o: o.get("score", 0), reverse=True)
        # Consenso del panel de analistas (no cambia el orden; chip de la tarjeta).
        self._attach_consensus(opportunities, all_data)

        # 6b. El análisis IA es bajo demanda (POST /api/opportunities/<id>/ai).

        # 6c. Detect exceptional opportunities (global Net APR percentile)
        # One global query for the p95 threshold over the predicted net APR
        # (model_prediction), then check each top opp. Only alerts NEW
        # exceptional opportunities (not in previous scan). Opps without an ML
        # prediction (model down) are skipped.
        exceptional_alerts = []
        current_exceptional_keys = set()
        if self._flask_app:
            try:
                with self._flask_app.app_context():
                    db_persist = self._get_db_persist()
                    global_p95 = db_persist.get_global_netapr_p95() if db_persist else None
                    if global_p95 is not None:
                        for opp in opportunities[:10]:
                            net_apr = opp.get("net_apr_risk")      # descontado por riesgo de desplome
                            if net_apr is None:
                                net_apr = opp.get("model_prediction")
                            if net_apr is None:
                                continue
                            exc = detect_exceptional(
                                net_apr=net_apr,
                                global_netapr_p95=global_p95,
                            )
                            opp["is_exceptional"] = exc["is_exceptional"]
                            opp["exceptional_reasons"] = exc["reasons"]
                            if exc["is_exceptional"]:
                                sym = opp.get("symbol", "")
                                ex = opp.get("exchange", opp.get("short_exchange", ""))
                                ekey = f"{sym}_{ex}"
                                current_exceptional_keys.add(ekey)
                                if ekey not in self._prev_exceptional_keys:
                                    day = datetime.now().strftime("%Y%m%d")
                                    exceptional_alerts.append({
                                        "type": "EXCEPTIONAL_OPPORTUNITY",
                                        "severity": "INFO",
                                        "symbol": sym,
                                        "exchange": ex,
                                        "_score": net_apr,
                                        "funding_ts": day,
                                        # user_id/dedup_key are injected per
                                        # recipient in _broadcast_alerts_all_users
                                        # so each user has their own dedup row.
                                        "_exc_bucket": day,
                                        "message": (
                                            f"Oportunidad excepcional: {sym} en {ex}. "
                                            f"Net APR {net_apr:.1f}%, APR {opp.get('apr', 0):.1f}%. "
                                            + " | ".join(exc["reasons"][:2])
                                        ),
                                    })
            except Exception as e:
                log.warning(f"Exceptional detection skipped: {e}")
        self._prev_exceptional_keys = current_exceptional_keys

        # 7. Update state (BEFORE snapshot storage — snapshots are slow and non-critical)
        status_parts = [f"{len(r)}{n[:2].upper()}" for n, r in all_rates.items() if r]
        status_str = "+".join(status_parts)
        defi_parts = [f"{len(r)}{n[:2].upper()}" for n, r in defi_rates.items() if r]
        if defi_parts:
            status_str += " | DeFi:" + "+".join(defi_parts)

        with self.state_manager.lock:
            s = self.state_manager.state
            s["all_data"] = all_data
            s["defi_data"] = defi_data
            s["defi_opportunities"] = defi_opportunities
            # Earnings are updated in _monitor_tick via _update_earnings_db
            s["opportunities"] = opportunities
            s["position_outlook"] = position_outlook
            s["coinglass_data"] = cg_opps
            s["last_scan"] = time.time()
            s["scan_count"] = s.get("scan_count", 0) + 1
            s["last_scan_time"] = datetime.now().strftime("%H:%M:%S")
            n_sp = len(spot_perp_opps)
            n_cx = len(cross_ex_opps)
            n_defi = len(defi_opportunities)
            s["status"] = (
                f"OK — {status_str} | "
                f"{n_sp} spot-perp, {n_cx} cross-ex, {n_defi} defi | "
                f"{len(opportunities) + n_defi} total"
            )
            s["last_error"] = ""
            s["scanning"] = False

        self._last_scan_ts = time.time()
        log.info(
            f"Scan #{self.state_manager.get('scan_count')}: "
            f"{len(all_data)} pairs, {n_sp} spot-perp, {n_cx} cross-exchange"
        )

        # Send exceptional opportunity alerts via WhatsApp to ALL users with
        # notifications enabled (max 1 best alert per scan, broadcast to everyone).
        if exceptional_alerts and self.email_notifier:
            try:
                exceptional_alerts.sort(
                    key=lambda a: a.get("_score", 0), reverse=True
                )
                best = exceptional_alerts[:1]  # Only the single best new exceptional
                sent = self._broadcast_alerts_all_users(best)
                if sent > 0:
                    log.info(f"Exceptional alert broadcast: {best[0].get('symbol')} "
                             f"(score {best[0].get('_score')}) → {sent} user(s)")
            except Exception as e:
                log.warning(f"Exceptional alert broadcast failed: {e}")

        # 8. Store funding rate snapshots in background (non-blocking)
        snapshot_data = all_data + defi_data
        scan_count = self.state_manager.get("scan_count", 0)
        threading.Thread(
            target=self._store_rate_snapshots,
            args=(snapshot_data,),
            daemon=True,
        ).start()

        # 9. Store score snapshots (rolling window, non-blocking)
        all_opps = opportunities + defi_opportunities
        if all_opps:
            threading.Thread(
                target=self._store_score_snapshots,
                args=(all_opps, scan_count),
                daemon=True,
            ).start()

        # 10. Señales de mercado horarias (OI, ratios, basis…) de los candidatos
        # Binance spot_perp: una vez por hora UTC, la primera vez que escanea.
        self._maybe_store_market_features(spot_perp_opps, opportunities)

    def _position_outlook(self, all_rates: dict, spot_perp_opps: list) -> dict:
        """{"SYM_Exchange": {pred, score, ts}} para las posiciones spot_perp activas."""
        out = {}
        by_key = {f"{o.symbol}_{o.exchange}": o for o in spot_perp_opps}
        try:
            positions = self._load_all_positions_from_db()
        except Exception as e:
            log.debug(f"outlook positions: {e}")
            return out
        for pos in positions:
            if pos.get("mode", "spot_perp") != "spot_perp":
                continue
            key = f"{pos['symbol']}_{pos['exchange']}"
            if key in out:
                continue
            opp = by_key.get(key)
            if opp is None:
                fr = next((r for rates in all_rates.values() for r in rates
                           if r.symbol == pos["symbol"] and r.exchange == pos["exchange"]), None)
                if fr is None:
                    continue
                try:
                    opp = self.arb_scanner._analyze_spot_perp(fr)
                except Exception as e:
                    log.warning(f"outlook {key}: {e}")
                    continue
            out[key] = {"pred": opp.model_prediction, "score": opp.score,
                        "rate": opp.funding_rate, "ts": time.time()}
        return out

    # ── Rate Snapshot Storage (data accumulation for ML) ─────

    def _store_rate_snapshots(self, all_data: list):
        """Store funding rate snapshots to PostgreSQL for future analysis.

        Runs in a background thread. Uses bulk INSERT with ON CONFLICT
        to avoid individual SELECT queries per row.
        """
        if not self._flask_app:
            return

        try:
            with self._flask_app.app_context():
                from core.database import db
                from core.db_models import FundingRateSnapshot
                from datetime import datetime, timezone

                now = datetime.now(timezone.utc)

                # Build batch of rows to insert.  Track per-exchange skip
                # counts so we can spot adapters returning next_funding_ts=0.
                # Keyed por la constraint única: ON CONFLICT DO UPDATE rechaza el
                # lote entero si trae dos veces la misma clave (CardinalityViolation).
                by_key: dict = {}
                skipped_by_exchange: dict = {}
                for d in all_data:
                    funding_ts = d.get("next_funding_ts", 0)
                    if not funding_ts:
                        ex = d.get("exchange", "?")
                        skipped_by_exchange[ex] = skipped_by_exchange.get(ex, 0) + 1
                        continue
                    key = (d.get("symbol", ""), d.get("exchange", ""), int(funding_ts))
                    by_key[key] = {
                        "symbol": d.get("symbol", ""),
                        "exchange": d.get("exchange", ""),
                        "rate": d.get("fr", 0),
                        "volume_24h": d.get("vol24h", 0),
                        "mark_price": d.get("price", 0),
                        "interval_hours": int(d.get("ih", 8)),
                        "funding_ts": int(funding_ts),
                        "captured_at": now,
                    }
                rows = list(by_key.values())
                n_valid = len(all_data) - sum(skipped_by_exchange.values())
                if n_valid > len(rows):
                    log.debug(f"Snapshot dedup: {n_valid - len(rows)} filas repetidas en el lote")

                if skipped_by_exchange:
                    log.warning(
                        f"Snapshot filter: dropped {sum(skipped_by_exchange.values())} "
                        f"rows with funding_ts<=0 — {skipped_by_exchange}"
                    )

                if not rows:
                    return

                # Upsert: la fila de cada (symbol, exchange, funding_ts) queda con la
                # ÚLTIMA estimación antes del settlement (la más cercana a la tasa
                # liquidada). Con DO NOTHING quedaba la primera, de hasta 8 h antes,
                # y labels/historia offline salían de estimaciones tempranas.
                from sqlalchemy.dialects.postgresql import insert as pg_insert
                stmt = pg_insert(FundingRateSnapshot.__table__).values(rows)
                stmt = stmt.on_conflict_do_update(
                    constraint="uq_snapshot_symbol_exchange_ts",
                    set_={"rate": stmt.excluded.rate, "volume_24h": stmt.excluded.volume_24h,
                          "mark_price": stmt.excluded.mark_price,
                          "interval_hours": stmt.excluded.interval_hours,
                          "captured_at": stmt.excluded.captured_at},
                )
                result = db.session.execute(stmt)
                db.session.commit()
                inserted = result.rowcount if result.rowcount else 0

                # Cleanup old snapshots (>90 days) — run occasionally
                scan_count = self.state_manager.get("scan_count", 0)
                if scan_count % 50 == 0:
                    from datetime import timedelta
                    cutoff = now - timedelta(days=90)
                    deleted = FundingRateSnapshot.query.filter(
                        FundingRateSnapshot.captured_at < cutoff
                    ).delete()
                    db.session.commit()
                    if deleted:
                        log.info(f"Cleaned {deleted} old rate snapshots")

                # Distinguish "constraint dedup'd as expected" from "all
                # timestamps are stale — investigate".  The unique constraint
                # (symbol, exchange, funding_ts) naturally dedupes within a
                # single funding window, so Stored 0 is the common case and
                # only a concern when every funding_ts is in the past.
                now_ms = int(time.time() * 1000)
                min_ts = min(r["funding_ts"] for r in rows)
                max_ts = max(r["funding_ts"] for r in rows)
                if inserted == 0 and max_ts <= now_ms:
                    log.warning(
                        f"Snapshots 0/{len(rows)} inserted — all next_funding_ts "
                        f"are in the past (min={min_ts}, max={max_ts}). "
                        f"Exchanges may be returning stale data."
                    )
                else:
                    log.info(
                        f"Upserted {inserted}/{len(rows)} rate snapshots "
                        f"(funding_ts range: {min_ts}..{max_ts})"
                    )

        except Exception as e:
            log.exception(f"Rate snapshot storage failed (non-critical): {e}")

    # ── Market Feature Snapshots (señales horarias para el modelo) ──

    @staticmethod
    def _shown_values(opportunities: list) -> dict:
        """{símbolo: lo que la UI muestra} de las spot_perp Binance (validación en vivo)."""
        out = {}
        for o in opportunities or []:
            if o.get("mode") != "spot_perp" or o.get("exchange") != "Binance":
                continue
            out[o["symbol"]] = {"model_prediction": o.get("model_prediction"),
                                "rel_width": o.get("rel_width"), "consensus": o.get("consensus"),
                                "consensus_p": o.get("consensus_p"),
                                "consensus_version": o.get("consensus_version")}
        return out

    def _maybe_store_market_features(self, spot_perp_opps: list, opportunities: list = None):
        symbols = sorted({o.symbol for o in spot_perp_opps if o.exchange == "Binance"})
        hour = int(time.time() // PERIODIC_SCAN_SECS)
        if not symbols or not self._flask_app or self._mf_hour == hour:
            return
        self._mf_hour = hour  # marca antes de lanzar: evita dos hilos en la misma hora
        threading.Thread(target=self._store_market_features,
                         args=(symbols, hour, self._shown_values(opportunities)),
                         daemon=True).start()

    def _store_market_features(self, symbols: list, hour: int = None, shown: dict = None):
        """Recolecta y upsertea market_feature_snapshots. Nunca lanza."""
        try:
            from exchanges import market_features as mf
            if self._mf_collector is None:
                self._mf_collector = mf.MarketFeatureCollector(self.exchange_manager)
            t0 = time.time()
            rows = self._mf_collector.collect(symbols)
            for r in rows:
                r.update((shown or {}).get(r["symbol"], {}))
            with self._flask_app.app_context():
                from core.database import db
                n = mf.upsert_rows(db, rows)
                day = int(time.time() // 86400)
                if self._mf_purge_day != day:
                    self._mf_purge_day = day
                    deleted = mf.purge_old(db)
                    if deleted:
                        log.info(f"Cleaned {deleted} old market feature snapshots")
            with_oi = sum(1 for r in rows if r.get("open_interest") is not None)
            log.info(f"Market features: {n}/{len(symbols)} pares ({with_oi} con OI) "
                     f"en {time.time() - t0:.0f}s")
            if not rows and hour is not None and self._mf_hour == hour:
                self._mf_hour = None  # nada guardado → reintenta en el próximo scan
        except Exception as e:
            log.warning(f"Market feature storage failed (non-critical): {e}")
            if hour is not None and self._mf_hour == hour:
                self._mf_hour = None
        self._record_margin()

    def _record_margin(self):
        """Préstamo de margin disponible (estudio del carry inverso, sin órdenes). Nunca lanza."""
        from exchanges import margin_recorder as mr
        if not mr.enabled():
            return
        try:
            with self._flask_app.app_context():
                from core.database import db
                log.info(f"Margin: {mr.record(db, self.exchange_manager)} activos registrados")
        except Exception as e:
            log.warning(f"Registro de margin falló (no crítico): {e}")

    # ── Consenso de analistas por oportunidad ─────────────────

    def _recent_signal_rows(self, symbols: set, hours: int = 80) -> dict:
        """{símbolo: filas horarias de market_feature_snapshots (últimas `hours`)} o {}."""
        if not symbols or not self._flask_app:
            return {}
        try:
            with self._flask_app.app_context():
                from core.db_models import MarketFeatureSnapshot as M
                lo = int(time.time() // 3600 * 3600) - hours * 3600
                q = (M.query.with_entities(M.symbol, M.ts_hour, M.basis_pct, M.open_interest,
                                           M.open_interest_usd, M.top_long_short_pos_ratio, M.volatility_7d)
                     .filter(M.exchange == "Binance", M.ts_hour >= lo, M.symbol.in_(list(symbols)))
                     .order_by(M.ts_hour.asc()).all())
            out = {}
            for r in q:
                out.setdefault(r.symbol, []).append({
                    "ts_hour": r.ts_hour, "basis_pct": r.basis_pct, "open_interest": r.open_interest,
                    "open_interest_usd": r.open_interest_usd,
                    "top_long_short_pos_ratio": r.top_long_short_pos_ratio, "volatility_7d": r.volatility_7d})
            return out
        except Exception as e:
            log.warning(f"Señales para consenso no disponibles: {e}")
            return {}

    def _attach_consensus(self, opportunities: list, all_data: list):
        """Agrega consensus/consensus_label/consensus_med_apr/consensus_reach a las
        spot_perp Binance con predicción (analysis/analysts). Las rachas (necesitan
        historia larga) solo se evalúan en el modal; aquí ese analista se abstiene."""
        try:
            from analysis import analysts
            from analysis.opportunity_analysis import regime_median
            from analysis.signal_features import signal_features
            tbl = analysts.table()
            if not tbl:
                return
            cands = [o for o in opportunities if o.get("mode") == "spot_perp"
                     and o.get("exchange") == "Binance" and o.get("model_prediction") is not None]
            sig = self._recent_signal_rows({o["symbol"] for o in cands})
            regime, now = regime_median(all_data), time.time()
            for o in cands:
                h = o.get("history") or {}
                vals = {"p_prod": o["model_prediction"], "relw": o.get("rel_width"),
                        "streak": h.get("streak"), "pct": h.get("pct"), "regime_median_daily": regime}
                vals.update(signal_features(sig.get(o["symbol"], []), now))
                ev = analysts.evaluate(vals, tbl)
                if not ev or ev.get("consensus") is None:
                    continue
                cal = ev.get("calib") or {}
                voted = [a for a in ev["analysts"] if a["votes"] and a["vote"] is not None]
                sm = analysts.size_mult(ev["consensus"], tbl)
                if sm is not None:          # reemplaza el sizing por ancho relativo
                    o["size_mult"] = sm
                o.update(consensus=ev["consensus"], consensus_label=ev["label"],
                         consensus_version=str(tbl.get("version") or ""),
                         consensus_med_apr=cal.get("med"), consensus_reach=cal.get("reach5"),
                         consensus_votes=f"{sum(a['vote'] > 0 for a in voted)}/{len(voted)}")
        except Exception as e:
            log.warning(f"Consenso no calculado: {e}")

    # ── Score Snapshot Storage (rolling window) ────────────────

    MAX_SCORE_HISTORY = 30  # Max entries per symbol+exchange pair

    def _store_score_snapshots(self, opportunities: list, scan_count: int):
        """Store score snapshots with rolling window cleanup.

        Keeps max 30 entries per symbol+exchange pair (~10 days of data).
        Runs in background thread.
        """
        if not self._flask_app:
            return

        try:
            with self._flask_app.app_context():
                from core.database import db
                from core.db_models import ScoreSnapshot
                from datetime import datetime, timezone

                now = datetime.now(timezone.utc)

                rows = []
                for opp in opportunities:
                    indicators = opp.get("indicators", {})
                    rows.append(ScoreSnapshot(
                        symbol=opp.get("symbol", ""),
                        exchange=opp.get("exchange", opp.get("short_exchange", "")),
                        mode=opp.get("mode", "spot_perp"),
                        score=opp.get("score", 0),
                        funding_rate=opp.get("funding_rate", 0) or opp.get("rate_differential", 0),
                        apr=opp.get("apr", 0),
                        volume_24h=opp.get("volume_24h", 0) or 0,
                        z_score=indicators.get("z_score", 0) if isinstance(indicators, dict) else 0,
                        momentum_signal=indicators.get("momentum_signal", "flat") if isinstance(indicators, dict) else "flat",
                        model_prediction=opp.get("model_prediction"),
                        model_version=ml_scorer.model_version,
                        confidence=opp.get("confidence"),
                        scan_number=scan_count,
                        captured_at=now,
                    ))

                if rows:
                    db.session.add_all(rows)
                    db.session.commit()

                # Rolling window cleanup: every 10 scans, trim old entries
                if scan_count % 10 == 0:
                    self._trim_score_snapshots(db, ScoreSnapshot)

                log.info(f"Stored {len(rows)} score snapshots")

        except Exception as e:
            log.warning(f"Score snapshot storage failed (non-critical): {e}")

    def _trim_score_snapshots(self, db, ScoreSnapshot):
        """Keep only the most recent MAX_SCORE_HISTORY entries per pair."""
        try:
            from sqlalchemy import func, text

            # Find pairs that exceed the limit
            pairs = db.session.query(
                ScoreSnapshot.symbol,
                ScoreSnapshot.exchange,
                func.count(ScoreSnapshot.id).label("cnt")
            ).group_by(
                ScoreSnapshot.symbol, ScoreSnapshot.exchange
            ).having(
                func.count(ScoreSnapshot.id) > self.MAX_SCORE_HISTORY
            ).all()

            total_deleted = 0
            for symbol, exchange, cnt in pairs:
                excess = cnt - self.MAX_SCORE_HISTORY
                # Delete oldest entries for this pair
                oldest_ids = db.session.query(ScoreSnapshot.id).filter(
                    ScoreSnapshot.symbol == symbol,
                    ScoreSnapshot.exchange == exchange,
                ).order_by(
                    ScoreSnapshot.captured_at.asc()
                ).limit(excess).subquery()

                deleted = ScoreSnapshot.query.filter(
                    ScoreSnapshot.id.in_(oldest_ids)
                ).delete(synchronize_session=False)
                total_deleted += deleted

            if total_deleted:
                db.session.commit()
                log.info(f"Trimmed {total_deleted} old score snapshots")

        except Exception as e:
            log.warning(f"Score snapshot trim failed: {e}")

    # ── Data helpers ──────────────────────────────────────────

    def _find_data(self, pos: dict, all_data: list,
                    defi_data: list = None) -> dict:
        """Find current market data for a position (searches CEX + DeFi)."""
        sym = pos["symbol"]
        ex = pos["exchange"]
        result = next(
            (d for d in all_data if d["symbol"] == sym and d["exchange"] == ex),
            None,
        )
        if result is None and defi_data:
            result = next(
                (d for d in defi_data
                 if d["symbol"] == sym and d["exchange"] == ex),
                None,
            )
        return result

    # ── Earnings ──────────────────────────────────────────────

    def _update_earnings_db(self, positions: list, all_data: list) -> list:
        """Accumulate real earnings for DB-loaded positions.

        Returns list of positions that had earnings updated.
        """
        now = time.time()
        updated = []
        for pos in positions:
            pos.pop("_earnings_updated", None)
            mode = pos.get("mode", "spot_perp")
            # Earnings reales (income FUNDING_FEE) los escribe el AccountSyncer.
            if pos.get("earnings_source") == "real":
                continue

            if mode == "spot_perp":
                self._update_spot_perp_earnings(pos, all_data, now)
            else:
                self._update_cross_exchange_earnings(pos, all_data, now)

            if pos.get("_earnings_updated"):
                updated.append(pos)
        return updated

    def _update_spot_perp_earnings(self, pos: dict, all_data: list, now: float):
        """Spot-perp earnings: detect funding payments using next_funding_ts."""
        cur = self._find_data(pos, all_data)
        if not cur:
            return

        # Use current market ih (not position's stored ih) to handle interval changes
        ih = cur.get("ih", pos.get("ih", 8))
        if ih != pos.get("ih", 8):
            log.info(f"  {pos['symbol']}: interval changed {pos.get('ih')}h -> {ih}h, updating")
            pos["ih"] = ih
            pos["_earnings_updated"] = True   # persiste el ih nuevo (antes el log se repetía cada 30 s)
        interval_secs = max(1, ih * 3600)
        cfr = cur["fr"]
        nts = cur.get("next_funding_ts", 0)

        last_payment_ts = self._calc_last_payment_ts(nts, interval_secs, now)
        if last_payment_ts <= 0:
            self._update_earnings_elapsed(pos, cfr, ih, now)
            return

        last_up = pos.get("last_earn_update", pos["entry_time"] / 1000)
        payments = self._count_payments_since(last_up, last_payment_ts, interval_secs)
        if payments < 1:
            return

        # Un registro por pago, cada uno con SU tasa liquidada (antes N pagos
        # perdidos se colapsaban en uno a la última tasa).
        pay_ts = [last_payment_ts - k * interval_secs for k in range(payments)][::-1]
        settled = self._resolve_settlement_rates(pos["exchange"], pos["symbol"], pay_ts)
        if settled.get(last_payment_ts) is None and now - last_payment_ts < SETTLEMENT_RETRY_SECS:
            # El exchange aún no publica la tasa liquidada: se reintenta en el
            # próximo tick en vez de grabar para siempre la tasa predicha.
            return

        # Short-perp side: receives when settled_rate > 0, PAYS when < 0.
        # Always apply the sign so negative rates are recorded as losses.
        exposure = pos.get("exposure", pos["capital_used"] / 2)
        for ts in pay_ts:
            rate = settled.get(ts)
            if rate is None:
                log.warning(f"Settlement rate not found {pos['symbol']}@{pos['exchange']} "
                            f"ts={int(ts)}; using current={cfr*100:.4f}%")
                rate = cfr
            self._record_earnings(pos, exposure * rate, rate, now, 1, payment_ts=ts)

    def _update_cross_exchange_earnings(self, pos: dict, all_data: list, now: float):
        """Cross-exchange earnings: track each side's payments independently.

        Each exchange pays at its own schedule (potentially different intervals
        and different times).  We detect payments on each side independently
        and record the net earnings per side per payment event.
        """
        long_ex = pos.get("long_exchange", "")
        short_ex = pos.get("short_exchange", pos.get("exchange", ""))

        long_data = next(
            (d for d in all_data
             if d["symbol"] == pos["symbol"] and d["exchange"] == long_ex),
            None,
        )
        short_data = next(
            (d for d in all_data
             if d["symbol"] == pos["symbol"] and d["exchange"] == short_ex),
            None,
        )
        if not long_data or not short_data:
            return

        exposure = pos.get("exposure", pos["capital_used"] / 2)
        long_ih = long_data.get("ih", 8)
        short_ih = short_data.get("ih", 8)
        long_interval = max(1, long_ih * 3600)
        short_interval = max(1, short_ih * 3600)

        long_nts = long_data.get("next_funding_ts", 0)
        short_nts = short_data.get("next_funding_ts", 0)

        # Track last update per side (so each side counts independently)
        last_up = pos.get("last_earn_update", pos["entry_time"] / 1000)
        long_last = pos.get("_long_last_update", last_up)
        short_last = pos.get("_short_last_update", last_up)

        total_earned = 0
        any_payment = False
        last_settlement_ts = 0
        short_settled = short_data["fr"]  # fallback if no payment on this side
        long_settled = long_data["fr"]
        short_payments = 0
        long_payments = 0

        # --- SHORT side payments ---
        short_fr = short_data["fr"]
        short_last_pay = self._calc_last_payment_ts(short_nts, short_interval, now)
        if short_last_pay > 0:
            short_payments = self._count_payments_since(short_last, short_last_pay, short_interval)
        else:
            short_payments = int((now - short_last) / short_interval)

        if short_payments >= 1:
            # Short side: we are SHORT, so we RECEIVE when rate > 0
            if short_last_pay > 0:
                short_settled = self._resolve_settlement_rate(
                    short_ex, pos["symbol"], short_last_pay, fallback=short_fr
                )
                last_settlement_ts = max(last_settlement_ts, short_last_pay)
            short_earn = exposure * short_settled * short_payments
            total_earned += short_earn
            pos["_short_last_update"] = now
            any_payment = True
            log.debug(f"  Cross {pos['symbol']} SHORT@{short_ex}: {short_payments} pays, "
                       f"fr={short_settled*100:.4f}%, earn=${short_earn:.4f}")

        # --- LONG side payments ---
        long_fr = long_data["fr"]
        long_last_pay = self._calc_last_payment_ts(long_nts, long_interval, now)
        if long_last_pay > 0:
            long_payments = self._count_payments_since(long_last, long_last_pay, long_interval)
        else:
            long_payments = int((now - long_last) / long_interval)

        if long_payments >= 1:
            # Long side: we are LONG, so we PAY when rate > 0
            if long_last_pay > 0:
                long_settled = self._resolve_settlement_rate(
                    long_ex, pos["symbol"], long_last_pay, fallback=long_fr
                )
                last_settlement_ts = max(last_settlement_ts, long_last_pay)
            long_earn = -(exposure * long_settled * long_payments)
            total_earned += long_earn
            pos["_long_last_update"] = now
            any_payment = True
            log.debug(f"  Cross {pos['symbol']} LONG@{long_ex}: {long_payments} pays, "
                       f"fr={long_settled*100:.4f}%, earn=${long_earn:.4f}")

        if not any_payment:
            return

        # Record with the settled differential as the rate
        differential = short_settled - long_settled
        total_payments = max(short_payments, long_payments)
        self._record_earnings(
            pos, total_earned, differential, now, total_payments,
            payment_ts=last_settlement_ts or None,
        )

    def _calc_last_payment_ts(self, next_funding_ts: int, interval_secs: int,
                              now: float) -> float:
        if not next_funding_ts or next_funding_ts <= 0:
            return 0

        next_ts_sec = next_funding_ts / 1000

        if next_ts_sec > now:
            last_pay = next_ts_sec - interval_secs
        else:
            ts = next_ts_sec
            while ts + interval_secs <= now:
                ts += interval_secs
            last_pay = ts

        # Safety: last payment can never be in the future
        if last_pay > now:
            return 0
        return last_pay

    def _count_payments_since(self, last_update: float, last_payment_ts: float,
                              interval_secs: int) -> int:
        if last_payment_ts <= last_update:
            return 0

        count = 0
        ts = last_payment_ts
        while ts > last_update:
            count += 1
            ts -= interval_secs

        return count

    def _resolve_settlement_rates(self, exchange: str, symbol: str, ts_list: list) -> dict:
        """{ts: tasa liquidada | None} — una sola llamada al historial (CEX)."""
        try:
            if self.defi_manager and self.defi_manager.is_defi_exchange(exchange):
                return {ts: self.defi_manager.fetch_settlement_rate(
                    symbol, exchange, ts, tolerance_secs=SETTLEMENT_RATE_TOLERANCE_SECS)
                    for ts in ts_list}
            return self.exchange_manager.fetch_settlement_rates(
                symbol, exchange, ts_list, tolerance_secs=SETTLEMENT_RATE_TOLERANCE_SECS)
        except Exception as e:
            log.warning(f"Settlement rates lookup failed {symbol}@{exchange}: {e}")
            return {ts: None for ts in ts_list}

    def _resolve_settlement_rate(self, exchange: str, symbol: str,
                                  settlement_ts: float,
                                  fallback: float) -> float:
        """Return the rate the exchange actually applied at settlement_ts.

        Uses the exchange's funding history (CCXT) for CEX, and snapshots
        from funding_rate_snapshots for DeFi adapters. Falls back to the
        provided rate (typically the current scan's cfr) if no historic
        match is found within the tolerance window.
        """
        try:
            if (self.defi_manager
                    and self.defi_manager.is_defi_exchange(exchange)):
                rate = self.defi_manager.fetch_settlement_rate(
                    symbol, exchange, settlement_ts,
                    tolerance_secs=SETTLEMENT_RATE_TOLERANCE_SECS,
                )
            else:
                rate = self.exchange_manager.fetch_settlement_rate(
                    symbol, exchange, settlement_ts,
                    tolerance_secs=SETTLEMENT_RATE_TOLERANCE_SECS,
                )
        except Exception as e:
            log.warning(f"Settlement rate lookup failed {symbol}@{exchange}: {e}")
            rate = None

        if rate is None:
            log.warning(
                f"Settlement rate not found {symbol}@{exchange} "
                f"ts={int(settlement_ts)}; using fallback={fallback*100:.4f}%"
            )
            return fallback

        if abs(rate - fallback) > 1e-9:
            log.info(
                f"Settled {symbol}@{exchange} ts={int(settlement_ts)}: "
                f"cfr={fallback*100:.6f}% historic={rate*100:.6f}%"
            )
        return rate

    def _update_earnings_elapsed(self, pos: dict, cfr: float, ih: int, now: float):
        """Fallback: elapsed-time earnings when no timestamp available."""
        last_up = pos.get("last_earn_update", pos["entry_time"] / 1000)
        elapsed_h = (now - last_up) / 3600
        full_ivs = int(elapsed_h / ih)
        if full_ivs < 1:
            return

        # Short-perp side: receives when cfr > 0, PAYS when cfr < 0.
        # Always apply the sign so negative rates are recorded as losses.
        exposure = pos.get("exposure", pos["capital_used"] / 2)
        earn_per_iv = exposure * cfr

        self._record_earnings(pos, earn_per_iv * full_ivs, cfr, now, full_ivs)

    def _record_earnings(self, pos: dict, earned_now: float, rate: float,
                         now: float, full_ivs: int,
                         payment_ts: float = None):
        """Record earnings for a position (positive and negative).

        payment_ts (optional, seconds): timestamp of the actual settlement
        to stamp on the payment record. Falls back to `now` when not given
        (used by the elapsed-time fallback path).
        """
        if "payments" not in pos:
            pos["payments"] = []
        record_ts = int(payment_ts) if payment_ts else int(now)
        pos["payments"].append({
            "ts": record_ts,
            "rate": rate,
            "earned": earned_now,
            "cumulative": pos.get("earned_real", 0) + earned_now,
        })

        pos["earned_real"] = pos.get("earned_real", 0) + earned_now
        pos["last_earn_update"] = now
        pos["last_fr_used"] = rate
        # Los ajustes manuales llevan "rate":0 pero no son pagos de funding.
        funding = [p for p in pos["payments"] if "rate" in p and p.get("kind") != "manual_adjust"]
        pos["payment_count"] = len(funding)
        pos["avg_rate"] = sum(p["rate"] for p in funding) / len(funding) if funding else rate
        pos["_earnings_updated"] = True

        if earned_now > 0:
            log.info(f"  +${earned_now:.4f} {pos['symbol']} ({full_ivs}ivs @ {rate*100:.4f}%)")
        elif earned_now < 0:
            log.info(f"  -${abs(earned_now):.4f} {pos['symbol']} ({full_ivs}ivs @ {rate*100:.4f}%) [pago funding]")

    # ── Alerts ────────────────────────────────────────────────

    def _check_alerts_db(self, positions: list, all_data: list, outlook: dict = None) -> list:
        """Check DB-loaded positions for alerts. Same logic as _check_alerts.

        Salida orientada a ganancia: los fees de salida se pagan igual cierres
        hoy o después, así que solo conviene cerrar cuando el funding FUTURO
        esperado deja de ser positivo → CLOSE_SUGGESTED cuando el último pago
        liquidado fue ≤ 0 y la tasa vigente del próximo también lo es (dos
        settlements seguidos sin cobrar; la misma regla del label "realista" con
        que se valida el modelo). RATE_REVERSAL queda informativa, una vez por
        posición (antes re-disparaba en cada ventana: spam cada hora en 1h).
        """
        outlook = outlook or {}
        alerts = []
        alert_mins = self.state_manager.get("alert_minutes_before", 5)
        active_keys = set()

        for i, pos in enumerate(positions):
            is_cross = pos.get("mode") == "cross_exchange"

            if is_cross:
                long_ex = pos.get("long_exchange", "")
                short_ex = pos.get("short_exchange", pos.get("exchange", ""))
                long_d = next(
                    (d for d in all_data
                     if d["symbol"] == pos["symbol"] and d["exchange"] == long_ex),
                    None,
                )
                short_d = next(
                    (d for d in all_data
                     if d["symbol"] == pos["symbol"] and d["exchange"] == short_ex),
                    None,
                )
                if not long_d or not short_d:
                    continue
                cfr = short_d["fr"] - long_d["fr"]
                mins_candidates = [d for d in (long_d, short_d) if d.get("mins_next", -1) >= 0]
                mins_next = min((d["mins_next"] for d in mins_candidates), default=-1)
                # Use the soonest funding_ts of the two legs as the window bucket
                nts_candidates = [d.get("next_funding_ts", 0) for d in (long_d, short_d)
                                  if d.get("next_funding_ts", 0)]
                funding_ts = min(nts_candidates) if nts_candidates else 0
                display_ex = f"{short_ex}/{long_ex}"
            else:
                cur = self._find_data(pos, all_data)
                if not cur:
                    continue
                cfr = cur["fr"]
                mins_next = cur.get("mins_next", -1)
                funding_ts = cur.get("next_funding_ts", 0) or 0
                display_ex = pos["exchange"]

            sym = pos["symbol"]
            uid = pos.get("user_id", "")
            # Funding window bucket: distinct alerts per funding period.  For
            # PRE_PAYMENT_UNFAVORABLE this is the upcoming settlement; for
            # RATE_REVERSAL/RATE_DROP we still tie to the current window so
            # the same condition mid-window doesn't re-fire on every tick.
            bucket = int(funding_ts) if funding_ts else 0

            pid = pos.get("id", "")
            last_settled = pos.get("last_fr_used")
            # Salida: tres settlements seguidos sin cobrar (los dos últimos liquidados ≤ 0 y el
            # próximo también). reports/profit_study_20261117.md: con el costo de salida, esperar
            # al tercero rinde +0.04 pp por operación frente a dos (4/5 trimestres).
            settled = settled_rates(pos)
            if not is_cross and pos["entry_fr"] > 0 and cfr <= 0 \
                    and len(settled) >= CLOSE_NEG_SETTLED and all(r <= 0 for r in settled[-CLOSE_NEG_SETTLED:]):
                key = f"CLOSE_SUGGESTED_{sym}_{display_ex}_{uid}_{pid}"
                active_keys.add(key)
                if key not in self._notified_alerts:
                    o = outlook.get(f"{sym}_{pos['exchange']}") or {}
                    pred_txt = (f" APR neto esperado del par: {o['pred']:.1f}%."
                                if o.get("pred") is not None else "")
                    alerts.append({
                        "type": "CLOSE_SUGGESTED", "severity": "WARNING",
                        "position_idx": i, "symbol": sym, "exchange": display_ex,
                        "user_id": pos.get("user_id"),
                        "funding_ts": bucket,
                        "dedup_key": key,
                        "message": (f"Tres settlements seguidos sin cobrar: últimos pagos "
                                    f"{settled[-2]*100:.4f}% y {settled[-1]*100:.4f}%, próximo "
                                    f"{cfr*100:.4f}%. Los fees de "
                                    f"salida se pagan igual: cerrar ahora evita pagar funding."
                                    + pred_txt),
                    })
                    if pos.get("source") in ("auto", "imported") and pid:
                        alerts[-1]["action"] = {"kind": "CLOSE_SUGGESTED", "position_id": int(pid)}
            elif (pos["entry_fr"] > 0 and cfr < 0) or (pos["entry_fr"] < 0 and cfr > 0):
                key = f"RATE_REVERSAL_{sym}_{display_ex}_{uid}_{pid}"
                active_keys.add(key)
                if key not in self._notified_alerts:
                    alerts.append({
                        "type": "RATE_REVERSAL", "severity": "WARNING",
                        "position_idx": i, "symbol": sym, "exchange": display_ex,
                        "user_id": pos.get("user_id"),
                        "funding_ts": bucket,
                        "dedup_key": key,
                        "message": (f"La tasa del próximo pago es negativa: {cfr*100:.4f}% "
                                    f"(entrada {pos['entry_fr']*100:.4f}%). Un pago negativo aislado "
                                    f"no justifica cerrar; si el siguiente también lo es, se avisará."),
                    })

            if 0 < mins_next <= alert_mins:
                if cfr <= 0 and pos["entry_fr"] > 0:
                    key = f"PRE_PAYMENT_UNFAVORABLE_{sym}_{display_ex}_{uid}_{bucket}"
                    active_keys.add(key)
                    if key not in self._notified_alerts:
                        alerts.append({
                            "type": "PRE_PAYMENT_UNFAVORABLE", "severity": "WARNING",
                            "position_idx": i, "symbol": sym, "exchange": display_ex,
                            "user_id": pos.get("user_id"),
                            "funding_ts": bucket,
                            "dedup_key": key,
                            "message": f"Proximo pago en {mins_next:.0f}min — tasa desfavorable: {cfr*100:.4f}%",
                        })

            # ── Proximidad a liquidación del short (precio sube vs. entrada) ──
            short_price = (short_d.get("price", 0) if is_cross else cur.get("price", 0)) or 0
            entry_price = pos.get("entry_price", 0) or 0
            leverage = pos.get("leverage", 1) or 1
            real_liq = pos.get("liq_price")
            if entry_price > 0 and short_price > 0 and leverage > 0:
                rise = (short_price - entry_price) / entry_price  # solo subidas importan
                liq_consumed = leverage * rise
                if real_liq and real_liq > entry_price:
                    # Liquidación REAL del exchange (positionRisk) en vez de 1/leverage.
                    liq_consumed = (short_price - entry_price) / (real_liq - entry_price)
                if rise > 0 and liq_consumed >= LIQ_PROXIMITY_THRESHOLD:
                    key = f"LIQUIDATION_PROXIMITY_{sym}_{display_ex}_{uid}"
                    active_keys.add(key)
                    if key not in self._notified_alerts:
                        liq_price = real_liq or entry_price * (1 + 1.0 / leverage)
                        alerts.append({
                            "type": "LIQUIDATION_PROXIMITY", "severity": "CRITICAL",
                            "position_idx": i, "symbol": sym, "exchange": display_ex,
                            "user_id": pos.get("user_id"),
                            "dedup_key": key,
                            "message": (
                                f"Precio del short subio {rise*100:.1f}% vs entrada "
                                f"(${entry_price:.4f} -> ${short_price:.4f}). Consumido "
                                f"{liq_consumed*100:.0f}% de la distancia a liquidacion "
                                f"(x{leverage:g}, liq.~${liq_price:.4f})."
                            ),
                        })

        # Allow alerts to re-fire when the condition has cleared on the
        # current scan (e.g. funding flipped back to favorable).  Only
        # touches keys for the currently-active alert types/funding windows
        # — leaves daily-bucket keys (EXCEPTIONAL/SWITCH) untouched.
        stale = [k for k in self._notified_alerts if (
            k.startswith(("RATE_REVERSAL_", "CLOSE_SUGGESTED_",
                          "PRE_PAYMENT_UNFAVORABLE_", "LIQUIDATION_PROXIMITY_"))
            and k not in active_keys
        )]
        if stale:
            log.info(f"Alert conditions cleared: {stale}")
            for k in stale:
                self._notified_alerts.pop(k, None)

        return alerts

    def _check_sl_tp_reviews(self, positions: list) -> list:
        """Generate SL_TP_REVIEW alerts for positions open > 144h, every 144h."""
        SL_TP_REVIEW_INTERVAL = 144 * 3600  # 144 hours in seconds
        alerts = []
        now = time.time()

        for pos in positions:
            pos_id = str(pos.get("id", ""))
            entry_time_s = (pos.get("entry_time", 0) or 0) / 1000
            if entry_time_s <= 0:
                continue

            elapsed_s = now - entry_time_s
            if elapsed_s < SL_TP_REVIEW_INTERVAL:
                continue

            last_sent = self._sl_tp_review_sent.get(pos_id, 0)
            if now - last_sent < SL_TP_REVIEW_INTERVAL:
                continue

            elapsed_h = elapsed_s / 3600
            sym = pos.get("symbol", "???")
            ex = pos.get("exchange", "")
            if pos.get("mode") == "cross_exchange":
                ex = f"{pos.get('short_exchange', '')}/{pos.get('long_exchange', '')}"
            earned = pos.get("earned_real", 0) or 0

            # 144h review buckets so each SL/TP cycle is a distinct dedup key.
            review_bucket = int(now // SL_TP_REVIEW_INTERVAL)
            alerts.append({
                "type": "SL_TP_REVIEW",
                "severity": "WARNING",
                "symbol": sym,
                "exchange": ex,
                "user_id": pos.get("user_id"),
                "funding_ts": review_bucket,
                "dedup_key": (
                    f"SL_TP_REVIEW_{sym}_{ex}_{pos.get('user_id','')}_"
                    f"{pos_id}_{review_bucket}"
                ),
                "message": (
                    f"Posicion abierta {elapsed_h:.0f}h ({elapsed_h/24:.0f} dias) "
                    f"— revisar SL/TP y margen. Ganancia acum: ${earned:.2f}. Mientras el "
                    f"funding siga positivo conviene mantener (reports/exit_policy_20261022.md: "
                    f"hasta ~30 d rinde más que cerrar por tiempo)"
                ),
            })
            self._sl_tp_review_sent[pos_id] = now

        # Cleanup: remove entries for positions no longer active
        active_ids = {str(p.get("id", "")) for p in positions}
        stale = [k for k in self._sl_tp_review_sent if k not in active_ids]
        for k in stale:
            del self._sl_tp_review_sent[k]

        return alerts


        return alerts
