"""SQLAlchemy models for multi-user SaaS mode."""
from datetime import datetime, timezone
from core.database import db


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=True)
    magic_link_token = db.Column(db.String(512), nullable=True)
    token_expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    is_admin = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    terms_accepted_at = db.Column(db.DateTime, nullable=True)

    # Relationships
    config = db.relationship("UserConfig", uselist=False, back_populates="user",
                             cascade="all, delete-orphan")
    positions = db.relationship("UserPosition", back_populates="user",
                                cascade="all, delete-orphan")
    history = db.relationship("UserHistory", back_populates="user",
                              cascade="all, delete-orphan")
    exchange_keys = db.relationship("UserExchangeKey", back_populates="user",
                                    cascade="all, delete-orphan")

    # Flask-Login interface
    @property
    def is_authenticated(self):
        return True

    def get_id(self):
        return str(self.id)


class UserConfig(db.Model):
    __tablename__ = "user_configs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    total_capital = db.Column(db.Float, default=1000)
    scan_interval = db.Column(db.Integer, default=300)  # seconds
    min_volume = db.Column(db.Float, default=1000000)
    min_apr = db.Column(db.Float, default=10)
    min_score = db.Column(db.Integer, default=40)
    min_stability_days = db.Column(db.Integer, default=3)
    max_positions = db.Column(db.Integer, default=5)
    alert_minutes_before = db.Column(db.Integer, default=10)
    email_enabled = db.Column(db.Boolean, default=False)
    tg_chat_id = db.Column(db.String(64), default="")
    tg_bot_token_encrypted = db.Column(db.String(512), default="")
    # CSV of exchange names to show in the opportunities list ("" = all).
    allowed_exchanges = db.Column(db.String(256), default="")
    # Filtros por APR NETO esperado (model_prediction) y ocultar predicciones ≤ 0.
    min_net_apr = db.Column(db.Float, default=10)
    hide_negative = db.Column(db.Boolean, default=True)
    # Filtro por confianza mínima (0–100 %, 0 = sin filtro).
    min_confidence = db.Column(db.Float, default=0)
    # Auto-transfer USDT spot↔futuros (Binance) antes de abrir, si la key lo permite.
    auto_transfer = db.Column(db.Boolean, default=False)
    # Botones de acción en Telegram (webhook del bot del usuario); hash sha256 del secret_token.
    tg_actions_enabled = db.Column(db.Boolean, default=False)
    tg_webhook_secret_hash = db.Column(db.String(64), default="")
    # Rebalanceo spot→margen automático pausado por el usuario (botón de Telegram / Config).
    rebalance_paused = db.Column(db.Boolean, default=False)
    # Legacy WhatsApp columns kept for migration; unused by new code.
    wa_phone = db.Column(db.String(20), default="")
    wa_apikey_encrypted = db.Column(db.String(512), default="")

    user = db.relationship("User", back_populates="config")


class UserExchangeKey(db.Model):
    __tablename__ = "user_exchange_keys"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    exchange_name = db.Column(db.String(50), nullable=False)
    api_key_encrypted = db.Column(db.String(512), default="")
    api_secret_encrypted = db.Column(db.String(512), default="")
    passphrase_encrypted = db.Column(db.String(512), default="")

    user = db.relationship("User", back_populates="exchange_keys")

    __table_args__ = (
        db.UniqueConstraint("user_id", "exchange_name", name="uq_user_exchange"),
    )


class UserPosition(db.Model):
    __tablename__ = "user_positions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    symbol = db.Column(db.String(20), nullable=False)
    exchange = db.Column(db.String(50), default="")
    mode = db.Column(db.String(20), default="spot_perp")
    entry_fr = db.Column(db.Float, default=0)
    entry_price = db.Column(db.Float, default=0)
    entry_time = db.Column(db.Float, default=0)  # unix timestamp
    capital_used = db.Column(db.Float, default=0)
    leverage = db.Column(db.Integer, default=1)
    exposure = db.Column(db.Float, default=0)  # notional exposure per side
    ih = db.Column(db.Float, default=8)  # interval hours
    earned_real = db.Column(db.Float, default=0)
    last_earn_update = db.Column(db.Float, default=0)
    last_fr_used = db.Column(db.Float, default=0)
    long_exchange = db.Column(db.String(50), default="")
    short_exchange = db.Column(db.String(50), default="")
    payment_count = db.Column(db.Integer, default=0)
    avg_rate = db.Column(db.Float, default=0)
    status = db.Column(db.String(10), default="active", index=True)  # active / closed
    # Fee accounting: `entry_fees` now stores the ENTRY-only estimate
    # (half of the old round-trip value).  `exit_fees_est` is the symmetric
    # exit estimate. `entry_fees_real` / `exit_fees_real` are user-entered
    # actuals that, when present, override the estimates in every PnL calc.
    entry_fees = db.Column(db.Float, default=0)
    exit_fees_est = db.Column(db.Float, default=0)
    entry_fees_real = db.Column(db.Float, nullable=True)
    exit_fees_real = db.Column(db.Float, nullable=True)
    payments_json = db.Column(db.JSON, default=list)  # [{ts, rate, earned, cumulative}]
    # True when the position was opened by placing REAL orders via the user's
    # API keys (trade_executor), vs manual bookkeeping. Drives the AUTO badge.
    auto_executed = db.Column(db.Boolean, default=False)
    # Cantidades reales por pierna (base). El cierre auto usa SOLO estas
    # cantidades — nunca exposure/precio — para no tocar saldo ajeno.
    spot_qty = db.Column(db.Float, nullable=True)
    perp_qty = db.Column(db.Float, nullable=True)
    spot_venue = db.Column(db.String(20), default="")  # "binance" | "bsc" | ""
    entry_basis_pct = db.Column(db.Float, nullable=True)
    entry_mode = db.Column(db.String(30), default="")
    source = db.Column(db.String(20), default="manual")  # manual | auto | imported
    job_id = db.Column(db.Integer, nullable=True)
    # Seguros (SL del short + venta límite spot): ver trade_executor.place_protection.
    protection_json = db.Column(db.JSON, nullable=True)
    # PnL real de ejecución (auto): precio medio BRUTO del spot (sin la comisión
    # en base, que va en fees), PnL de precio ya realizado por cierres parciales y
    # slippage de entrada vs mid al iniciar (diagnóstico: ya está dentro del precio).
    spot_entry_price = db.Column(db.Float, nullable=True)
    realized_price_pnl = db.Column(db.Float, nullable=True)
    entry_slippage_usd = db.Column(db.Float, nullable=True)
    # "real" = earnings desde el income FUNDING_FEE del exchange (sync);
    # "estimated" = exposure × tasa pública (scanner).
    earnings_source = db.Column(db.String(20), default="estimated")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    closed_at = db.Column(db.DateTime, nullable=True)
    close_reason = db.Column(db.String(50), default="")


    user = db.relationship("User", back_populates="positions")


class UserAccountSnapshot(db.Model):
    """Último estado real sincronizado de la cuenta de un exchange (o wallet).

    Una fila por (user, exchange). data_json guarda saldos, posiciones,
    permisos, modo de cuenta, importables y drift. Lo escribe el sync.
    """
    __tablename__ = "user_account_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    exchange = db.Column(db.String(50), nullable=False)
    data_json = db.Column(db.JSON, default=dict)
    ok = db.Column(db.Boolean, default=True)
    error = db.Column(db.Text, nullable=True)
    synced_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.UniqueConstraint("user_id", "exchange", name="uq_snapshot_user_exchange"),
    )


class ExecutionJob(db.Model):
    """Ejecución de órdenes reales en background (open/close, TWAP pareado).

    Corre fuera del request (gunicorn --timeout 120) y es reconciliable tras
    un reinicio vía clientOrderId = bsy{id}-...
    """
    __tablename__ = "execution_jobs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)  # open | close
    status = db.Column(db.String(20), default="queued", index=True)
    # queued | running | done | failed | canceled | interrupted
    params_json = db.Column(db.JSON, default=dict)
    progress_json = db.Column(db.JSON, default=dict)
    result_json = db.Column(db.JSON, default=dict)
    error = db.Column(db.Text, nullable=True)
    position_id = db.Column(db.Integer, nullable=True)
    cancel_requested = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class UserSignal(db.Model):
    """Señal accionable enviada por Telegram con botones (salir/entrar ya, cierre sugerido).

    También es el log para medir las reglas de analysis/signals.py contra el backtest.
    status: pending | accepted | ignored | failed (pending con expires_at vencido = vencida).
    """
    __tablename__ = "user_signals"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)  # EXIT_NOW | ENTER_NOW | CLOSE_SUGGESTED
    symbol = db.Column(db.String(32), default="")
    position_id = db.Column(db.Integer, nullable=True)
    payload_json = db.Column(db.JSON, default=dict)
    status = db.Column(db.String(12), default="pending", index=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    tg_message_id = db.Column(db.BigInteger, nullable=True)
    job_id = db.Column(db.Integer, nullable=True)
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    decided_at = db.Column(db.DateTime, nullable=True)


class UserWallet(db.Model):
    """Wallet on-chain DEDICADA del usuario (BSC) para la pierna spot Alpha.

    La private key se guarda cifrada (Fernet, fail-closed) y nunca vuelve al
    frontend. Riesgo acotado al saldo de esa wallet.
    """
    __tablename__ = "user_wallets"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    chain = db.Column(db.String(20), nullable=False, default="bsc")
    address = db.Column(db.String(64), nullable=False)
    pk_encrypted = db.Column(db.String(512), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.UniqueConstraint("user_id", "chain", name="uq_user_wallet_chain"),
    )


class UserHistory(db.Model):
    __tablename__ = "user_history"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    symbol = db.Column(db.String(20), nullable=False)
    exchange = db.Column(db.String(50), default="")
    mode = db.Column(db.String(20), default="spot_perp")
    capital_used = db.Column(db.Float, default=0)
    exposure = db.Column(db.Float, default=0)
    leverage = db.Column(db.Integer, default=1)
    hours = db.Column(db.Float, default=0)
    payment_count = db.Column(db.Integer, default=0)
    earned = db.Column(db.Float, default=0)
    fees = db.Column(db.Float, default=0)
    net_earned = db.Column(db.Float, default=0)
    avg_rate = db.Column(db.Float, default=0)
    reason = db.Column(db.String(50), default="")
    closed_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    # Free-form audit trail (e.g. "manual earnings edit at <ts>"). NULL = no edits.
    notes = db.Column(db.Text, nullable=True)
    # PnL de precio de ambas piernas con fills reales (spot + perp). net_earned =
    # earned (funding) + price_pnl − fees. NULL = sin datos de ejecución (manual).
    price_pnl = db.Column(db.Float, nullable=True)
    slippage_usd = db.Column(db.Float, nullable=True)   # entrada + salida, vs mid (diagnóstico)
    exec_json = db.Column(db.JSON, nullable=True)       # precios entrada/salida, basis, slippage por pierna
    # user_positions.id de origen (la fila cerrada conserva payments_json). NULL en filas
    # anteriores al 2026-11-17: se emparejan por símbolo + closed_at (portfolio/reports.py).
    position_id = db.Column(db.Integer, nullable=True)

    user = db.relationship("User", back_populates="history")


class UserCapitalDaily(db.Model):
    """Capital del usuario (inversor) por día UTC, para los informes mensuales.

    Lo escribe execution/account_sync.py una vez al día (último valor del día gana):
    total = capital real (USDT libre + capital en posiciones) si hay cuenta conectada,
    si no el capital manual de user_configs.
    """
    __tablename__ = "user_capital_daily"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    date = db.Column(db.String(10), nullable=False)          # YYYY-MM-DD (UTC)
    total_capital = db.Column(db.Float, nullable=False)
    deployed_capital = db.Column(db.Float, default=0)
    source = db.Column(db.String(10), default="config")      # real | config
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.UniqueConstraint("user_id", "date", name="uq_capital_daily_user_date"),
    )


class ScanCache(db.Model):
    __tablename__ = "scan_cache"

    id = db.Column(db.Integer, primary_key=True)
    scan_time = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    opportunities_json = db.Column(db.JSON, default=list)
    defi_json = db.Column(db.JSON, default=list)
    all_data_json = db.Column(db.JSON, default=dict)
    scan_count = db.Column(db.Integer, default=0)


class FundingRateSnapshot(db.Model):
    """Historical funding rate snapshots for data accumulation.

    Stores rate data from each scan for future analysis and ML training.
    Retention: 90 days (~180K rows, ~18MB).
    """
    __tablename__ = "funding_rate_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(20), nullable=False)
    exchange = db.Column(db.String(50), nullable=False)
    rate = db.Column(db.Float, nullable=False)
    volume_24h = db.Column(db.Float, default=0)
    open_interest = db.Column(db.Float, nullable=True)
    mark_price = db.Column(db.Float, default=0)
    interval_hours = db.Column(db.Integer, default=8)
    funding_ts = db.Column(db.BigInteger, default=0)  # funding payment timestamp
    captured_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                            nullable=False, index=True)

    __table_args__ = (
        db.UniqueConstraint("symbol", "exchange", "funding_ts",
                            name="uq_snapshot_symbol_exchange_ts"),
        db.Index("idx_frs_symbol_exchange", "symbol", "exchange", "captured_at"),
    )


class MarketFeatureSnapshot(db.Model):
    """Señales de mercado horarias por par Binance spot_perp (features del modelo).

    Binance guarda solo ~30 d de OI y ratios: se recolectan cada hora para los
    candidatos del scan (exchanges/market_features.py). Retención: 120 días.
    """
    __tablename__ = "market_feature_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(20), nullable=False)
    exchange = db.Column(db.String(50), nullable=False)
    ts_hour = db.Column(db.BigInteger, nullable=False)  # inicio de la hora UTC (epoch s)
    funding_rate_est = db.Column(db.Float)       # premiumIndex.lastFundingRate (próximo pago)
    mark_price = db.Column(db.Float)
    index_price = db.Column(db.Float)
    next_funding_ts = db.Column(db.BigInteger)   # ms
    spot_mid = db.Column(db.Float)
    perp_mid = db.Column(db.Float)
    basis_pct = db.Column(db.Float)              # (perp_mid − spot_mid)/spot_mid × 100
    open_interest = db.Column(db.Float)          # contratos (base)
    open_interest_usd = db.Column(db.Float)
    oi_change_1h_pct = db.Column(db.Float)
    taker_buy_sell_ratio = db.Column(db.Float)   # última hora cerrada
    top_long_short_pos_ratio = db.Column(db.Float)
    funding_interval_hours = db.Column(db.Integer)
    funding_cap = db.Column(db.Float)
    funding_floor = db.Column(db.Float)
    volatility_7d = db.Column(db.Float)          # std de 7 log-retornos diarios del perp
    spot_source = db.Column(db.String(8))        # "cex" (book Binance) | "alpha" (VWAP 5 velas 1m on-chain)
    alpha_liquidity_usd = db.Column(db.Float)    # liquidez del pool según la lista Alpha (solo online)
    # Lo que la UI mostró esa hora (validación en vivo del consenso, scripts/consensus_live.py).
    model_prediction = db.Column(db.Float)
    rel_width = db.Column(db.Float)
    consensus = db.Column(db.Float)              # 1–10
    consensus_p = db.Column(db.Float)            # P(APR realizado ≥ predicho), tabla v2
    consensus_version = db.Column(db.String(20))
    captured_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                            nullable=False)

    __table_args__ = (
        db.UniqueConstraint("symbol", "exchange", "ts_hour", name="uq_mfs_symbol_exchange_hour"),
        db.Index("idx_mfs_ts_hour", "ts_hour"),
    )


class MarginInventorySnapshot(db.Model):
    """Préstamo de margin disponible por hora en activos con funding ≤ 0 (exchanges/margin_recorder.py)."""
    __tablename__ = "margin_inventory_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(20), nullable=False)
    ts_hour = db.Column(db.BigInteger, nullable=False)   # inicio de la hora UTC (epoch s)
    funding_rate_est = db.Column(db.Float)
    borrowable_usd = db.Column(db.Float)
    daily_interest = db.Column(db.Float)                 # fracción por día, VIP 0

    __table_args__ = (
        db.UniqueConstraint("symbol", "ts_hour", name="uq_mis_symbol_hour"),
        db.Index("idx_mis_ts_hour", "ts_hour"),
    )


class ScoreSnapshot(db.Model):
    """Rolling score history per opportunity.

    Tracks how each opportunity's score evolves across scans.
    Rolling window: max 30 entries per symbol+exchange pair (~10 days).
    Older entries are overwritten to keep DB lean.
    Estimated size: ~50 symbols × 30 rows × ~200 bytes = ~300KB total.
    """
    __tablename__ = "score_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(20), nullable=False)
    exchange = db.Column(db.String(50), nullable=False)
    mode = db.Column(db.String(20), default="spot_perp")
    score = db.Column(db.Integer, nullable=False)
    funding_rate = db.Column(db.Float, default=0)
    apr = db.Column(db.Float, default=0)
    volume_24h = db.Column(db.Float, default=0)
    z_score = db.Column(db.Float, default=0)
    momentum_signal = db.Column(db.String(20), default="flat")
    # ML model audit: predicción cruda (net_apr) + versión del modelo que la
    # generó. Null cuando el scan corrió con el heurístico (sin modelo). Alimenta
    # la validación de predicciones previas en scripts/ml_train.py.
    model_prediction = db.Column(db.Float)
    model_version = db.Column(db.String(50))
    # Confianza calibrada P(APR neto ≥ 5 %) (analysis/ml_confidence) → validación en vivo.
    confidence = db.Column(db.Float)
    scan_number = db.Column(db.Integer, default=0)
    captured_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                            nullable=False, index=True)

    __table_args__ = (
        db.Index("idx_ss_symbol_exchange", "symbol", "exchange", "captured_at"),
    )


# ── Módulo Yield (docs/arquitectura/yield.md) ─────────────────────────────────
class YieldPool(db.Model):
    """Pool que se vigila. `signal`: señal del día y variables; `live`: último estado leído de la cadena."""
    __tablename__ = "yield_pools"

    id = db.Column(db.String(64), primary_key=True)
    venue = db.Column(db.String(20), nullable=False)
    sym = db.Column(db.String(32), nullable=False)
    mint = db.Column(db.String(64), nullable=False)
    perp = db.Column(db.String(32), nullable=False)
    meta = db.Column(db.JSON, default=dict)
    active = db.Column(db.Boolean, default=True, index=True)
    swap_cost = db.Column(db.Float)
    signal_day = db.Column(db.Integer)                  # época del día UTC de `signal`
    signal = db.Column(db.JSON, default=dict)
    live = db.Column(db.JSON, default=dict)
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class YieldSnapshot(db.Model):
    """Estado horario de cada pool y su perp. `growth_*` = comisiones por unidad de liquidez según el contador del pool (exactas)."""
    __tablename__ = "yield_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    pool_id = db.Column(db.String(64), nullable=False)
    ts = db.Column(db.Integer, nullable=False)          # época, hora cerrada
    px = db.Column(db.Float)
    density = db.Column(db.Float)
    growth_tok = db.Column(db.Float)
    growth_usd = db.Column(db.Float)
    perp_px = db.Column(db.Float)
    perp_funding = db.Column(db.Float)
    open_interest = db.Column(db.Float)
    perp_vol = db.Column(db.Float)

    __table_args__ = (db.UniqueConstraint("pool_id", "ts", name="uq_yield_snapshot"),)


class YieldDepth(db.Model):
    """Lectura diaria de liquidez (21:00 UTC), la que usa la señal."""
    __tablename__ = "yield_depth"

    pool_id = db.Column(db.String(64), primary_key=True)
    day = db.Column(db.Integer, primary_key=True)
    density = db.Column(db.Float)                       # None = ese día no hubo operaciones
    fee = db.Column(db.Float)
    source = db.Column(db.String(10), default="live")   # live | backfill


class YieldAccount(db.Model):
    """Una cartera: la real de un usuario o una de papel del sistema (user_id nulo)."""
    __tablename__ = "yield_accounts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    kind = db.Column(db.String(10), nullable=False, default="paper")     # paper | real
    rule = db.Column(db.String(10), nullable=False, default="C1")
    status = db.Column(db.String(12), nullable=False, default="off")     # off | on | paused
    config = db.Column(db.JSON, default=dict)
    state = db.Column(db.JSON, default=dict)
    cash = db.Column(db.Float, default=0)                                # solo papel
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (db.UniqueConstraint("user_id", "kind", "rule", name="uq_yield_account"),)


class YieldPosition(db.Model):
    """LP + short. `steps` guarda cada paso con su firma u orden ANTES de enviarlo: con eso se retoma tras un corte."""
    __tablename__ = "yield_positions"

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, db.ForeignKey("yield_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    pool_id = db.Column(db.String(64), nullable=False)
    sym = db.Column(db.String(32), nullable=False)
    perp = db.Column(db.String(32), nullable=False)
    venue = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(12), nullable=False, default="opening", index=True)   # opening | open | closing | closed | failed
    opened_at = db.Column(db.Integer)
    closed_at = db.Column(db.Integer)
    size_usd = db.Column(db.Float)                      # LP
    capital_usd = db.Column(db.Float)                   # LP + garantía
    leverage = db.Column(db.Integer, default=1)
    width = db.Column(db.Float)
    px0 = db.Column(db.Float)
    perp0 = db.Column(db.Float)
    tick_lo = db.Column(db.Integer)
    tick_hi = db.Column(db.Integer)
    liquidity = db.Column(db.String(48))                # u128 como texto
    nft = db.Column(db.String(64))
    short_qty = db.Column(db.Float, default=0)
    ratio = db.Column(db.Float, default=1)              # unidades de perp por token
    exit_reason = db.Column(db.String(24))
    steps = db.Column(db.JSON, default=list)
    entry = db.Column(db.JSON, default=dict)            # señal y estimación con las que se entró
    live = db.Column(db.JSON, default=dict)             # última valoración, para la interfaz
    pnl = db.Column(db.Float)                           # neto al cerrar, suma del libro


class YieldLedger(db.Model):
    """Libro: cada movimiento de dinero con su comprobante. El PnL sale siempre de aquí."""
    __tablename__ = "yield_ledger"

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, db.ForeignKey("yield_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    position_id = db.Column(db.Integer, db.ForeignKey("yield_positions.id", ondelete="CASCADE"), index=True)
    ts = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(16), nullable=False)     # swap | lp | fee | perp | perp_fee | funding | gas | lend
    usd = db.Column(db.Float, nullable=False)           # + entra, − sale
    qty = db.Column(db.Float)
    ref = db.Column(db.String(100))                     # firma u orden
    note = db.Column(db.String(200))


class YieldEquity(db.Model):
    """Resultado acumulado por cartera y hora."""
    __tablename__ = "yield_equity"

    account_id = db.Column(db.Integer, db.ForeignKey("yield_accounts.id", ondelete="CASCADE"), primary_key=True)
    ts = db.Column(db.Integer, primary_key=True)
    pnl = db.Column(db.Float, default=0)                # acumulado, realizado + abierto
    equity = db.Column(db.Float)
    used = db.Column(db.Float, default=0)               # capital en posiciones


class YieldPrediction(db.Model):
    """Lo que el modelo en sombra habría dicho, para compararlo con lo que pasó."""
    __tablename__ = "yield_predictions"

    pool_id = db.Column(db.String(64), primary_key=True)
    day = db.Column(db.Integer, primary_key=True)
    model = db.Column(db.String(40), primary_key=True)
    predicted = db.Column(db.Float)
    rule = db.Column(db.Float)
    features = db.Column(db.JSON)
    actual = db.Column(db.Float)                        # margen de los 7 días siguientes, cuando se conoce
