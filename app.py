#!/usr/bin/env python3
"""
Funding Rate Arbitrage Bot v10.0
4 CEX (Binance, Bybit, OKX, Bitget) + 5 DeFi via CCXT
Multi-user SaaS with PostgreSQL + email/password auth
"""
import os
import logging
from flask import Flask

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("bot")

# ── Configuration ──────────────────────────────────────────────
from config import Config

if not os.path.exists(Config.DATA_DIR):
    try:
        os.makedirs(Config.DATA_DIR, exist_ok=True)
    except OSError:
        Config.DATA_DIR = "."

# ── Core components ────────────────────────────────────────────
# State manager holds ONLY shared scan data (opportunities, market data).
# All per-user data (positions, history, config) lives in PostgreSQL.
from core.persistence import JSONPersistence
from core.state import StateManager

persistence = JSONPersistence(os.path.join(Config.DATA_DIR, "portfolio_state.json"))
state_manager = StateManager(persistence)
state_manager.load()

# ── ML scoring model (optional) ───────────────────────────────
# El modelo entrenado offline (scripts/ml_train.py) manda el ranking de
# oportunidades; si no carga, el scan cae al heurístico v11.0 (fallback).
from analysis import ml_scorer

_MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "models", "scoring_model.joblib")
ml_scorer.load_model(_MODEL_PATH)
# Confianza por oportunidad (scripts/confidence_study.py): opcional, sin ella la
# tarjeta no muestra confianza/rango.
from analysis import ml_confidence
ml_confidence.load_model(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "models", "confidence_model.joblib"))
# Panel de analistas / consenso (scripts/analyst_study.py): opcional, sin él el
# modal "Análisis" muestra solo gráficas y rachas.
from analysis import analysts
analysts.load_table()

# ── Exchange Manager (CCXT) ───────────────────────────────────
from exchanges.manager import ExchangeManager

exchange_manager = ExchangeManager(Config)

# ── DeFi Exchange Manager ─────────────────────────────────────
from exchanges.defi_manager import DefiExchangeManager

# Apagado por defecto: sin DeFi no hay fetch de 5 venues por scan ni cross mixto.
defi_manager = DefiExchangeManager(Config) if Config.DEFI_ENABLED else None

# ── Arbitrage Scanner ─────────────────────────────────────────
from analysis.arbitrage import ArbitrageScanner

arb_scanner = ArbitrageScanner(exchange_manager, Config, defi_manager=defi_manager)

# ── Coinglass Client (optional) ───────────────────────────────
from coinglass.client import CoinglassClient

coinglass_client = None
if Config.COINGLASS_API_KEY:
    coinglass_client = CoinglassClient(Config.COINGLASS_API_KEY)
    log.info("Coinglass API configured")

# ── Email Notifications ───────────────────────────────────────
from notifications.email import EmailNotifier

email_notifier = EmailNotifier(state_manager)

# ── Scanner Worker ────────────────────────────────────────────
from scanner.worker import ScannerWorker

scanner_worker = ScannerWorker(
    exchange_manager, arb_scanner, state_manager, coinglass_client, Config,
    email_notifier=email_notifier, defi_manager=defi_manager,
)

# ── Flask App ─────────────────────────────────────────────────
# API pura: el HTML/JS/CSS lo sirve el servicio "web" (frontend/, Caddy), que
# hace proxy de /api, /auth y /health hasta aquí por la red privada.
app = Flask(__name__, static_folder=None)
app.secret_key = Config.SECRET_KEY

from werkzeug.middleware.proxy_fix import ProxyFix

app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# ── Database + Auth (SaaS mode — required) ────────────────────
db_enabled = False
if Config.USE_DB and Config.DATABASE_URL:
    try:
        from core.database import init_db
        db_enabled = init_db(app)
        if db_enabled:
            from flask_login import LoginManager
            from core.db_models import User

            login_manager = LoginManager()
            login_manager.init_app(app)
            login_manager.login_view = "landing"

            @login_manager.user_loader
            def load_user(user_id):
                return User.query.get(int(user_id))

            @login_manager.unauthorized_handler
            def unauthorized():
                from flask import request as req, jsonify as jfy, redirect as rdr
                # JSON for AJAX / API / auth fetches; redirect HTML page loads to landing with login modal open
                if req.path.startswith("/api/") or req.path.startswith("/auth/"):
                    return jfy({"ok": False, "msg": "No autenticado"}), 401
                accept = req.headers.get("Accept", "")
                if "application/json" in accept and "text/html" not in accept:
                    return jfy({"ok": False, "msg": "No autenticado"}), 401
                return rdr("/?login=1")

            from auth.routes import init_auth, auth_bp

            @auth_bp.route("/page")
            def login_page():
                from flask import redirect as rdr
                return rdr("/?login=1", code=301)

            init_auth(app, Config)
            log.info("SaaS mode enabled: PostgreSQL + email/password auth")

    except Exception as e:
        log.error(f"Failed to initialize SaaS mode: {e}")
        db_enabled = False

if not db_enabled:
    log.warning("DB not configured — set USE_DB=true and DATABASE_URL for full functionality")

# Give scanner access to flask app for DB operations
if db_enabled:
    scanner_worker._flask_app = app

    # Wire persistent dedup for Telegram alerts so duplicates don't re-fire
    # after process restarts.  Callables run inside a Flask app context.
    from core.db_persistence import DBPersistence as _DBP
    _dedup_persist = _DBP()

    def _dedup_check(user_id, key):
        try:
            with app.app_context():
                return _dedup_persist.was_alert_sent(user_id, key)
        except Exception:
            return False

    def _dedup_record(user_id, key):
        try:
            with app.app_context():
                _dedup_persist.record_alert_sent(user_id, key)
        except Exception:
            pass

    email_notifier._dedup_check = _dedup_check
    email_notifier._dedup_record = _dedup_record

# ── Cuentas reales + ejecución en background (requieren DB) ────
# Sync de saldos/posiciones/funding real (Binance + wallet BSC) y runner de
# jobs de órdenes reales. Arrancan con el primer request (como el scanner).
account_syncer = job_runner = None
if db_enabled:
    from execution.account_sync import AccountSyncer
    from execution.jobs import JobRunner

    account_syncer = AccountSyncer(app, scanner_worker)
    job_runner = JobRunner(app, scanner_worker, syncer=account_syncer)

# ── API Routes ────────────────────────────────────────────────
yield_worker = None
if db_enabled:
    from yieldfarm.worker import YieldWorker
    yield_worker = YieldWorker(app)

from api.routes import init_routes
init_routes(app, state_manager, scanner_worker, Config,
            defi_manager=defi_manager, db_enabled=db_enabled,
            job_runner=job_runner, account_syncer=account_syncer, yield_worker=yield_worker)

log.info(
    f"Bot v10.0 [SaaS]: "
    f"Exchanges: {', '.join(Config.ENABLED_EXCHANGES)} | "
    f"Modes: {', '.join(Config.ARBITRAGE_MODES)} | DeFi: {'on' if defi_manager else 'off'} | "
    f"DB: {'connected' if db_enabled else 'not configured'}"
)

# País/IP de salida hacia exchanges (diagnóstico de 451/403 por geobloqueo).
import threading
from exchanges.net import log_egress
threading.Thread(target=log_egress, daemon=True, name="egress-check").start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
