"""Data models for the funding rate arbitrage bot."""
from dataclasses import dataclass, field
import time
import uuid


@dataclass
class FundingRate:
    symbol: str           # "BTC"
    pair: str             # "BTCUSDT"
    exchange: str         # "Binance"
    rate: float           # Current funding rate (e.g., 0.0003)
    price: float          # Mark price
    volume_24h: float     # Quote volume 24h
    interval_hours: int   # 1, 4, 8
    payments_per_day: float  # 24, 6, 3
    next_funding_ts: int = 0
    mins_to_next: float = -1

    @property
    def annualized_rate(self) -> float:
        return abs(self.rate) * self.payments_per_day * 365

    @property
    def daily_rate(self) -> float:
        return abs(self.rate) * self.payments_per_day

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol, "pair": self.pair, "exchange": self.exchange,
            "fr": self.rate, "price": self.price, "vol24h": self.volume_24h,
            "ih": self.interval_hours, "ipd": self.payments_per_day,
            "next_funding_ts": self.next_funding_ts,
            "mins_next": self.mins_to_next,
        }


@dataclass
class FundingHistory:
    symbol: str
    exchange: str
    rates: list = field(default_factory=list)
    timestamps: list = field(default_factory=list)
    avg: float = 0
    stddev: float = 999
    consistency_pct: float = 0
    streak: int = 0
    favorable_pct: float = 0

    def to_dict(self) -> dict:
        return {
            "avg": self.avg, "pct": self.favorable_pct, "streak": self.streak,
            "ok": self.favorable_pct >= 70 and self.streak >= 3,
            "stddev": self.stddev, "_rates": self.rates,
        }


@dataclass
class SpotPerpOpportunity:
    """Mode 1: Same-exchange spot+perp hedge."""
    symbol: str
    exchange: str
    funding_rate: float
    interval_hours: int
    payments_per_day: float
    price: float
    volume_24h: float
    accumulated_3d_pct: float    # 3-day accumulated funding (%)
    apr: float
    daily_income_per_1000: float
    net_3d_revenue_per_1000: float
    fees_total: float
    spread_cost: float = 0
    break_even_hours: float = 0
    score: int = 0
    score_heuristic: int = 0      # score v11.0 (fallback / comparación vs modelo)
    model_prediction: float = None  # net_apr crudo predicho por el modelo ML (o None)
    # Confianza (analysis/ml_confidence): P(APR neto ≥ 5 %) del tier, rango p10–p90
    # del APR neto, tier "alta"/"baja", multiplicador de capital sugerido y ancho
    # relativo de la banda (menor = más certeza). None sin modelo.
    confidence: float = None
    apr_p10: float = None
    apr_p90: float = None
    confidence_tier: str = None
    size_mult: float = None
    rel_width: float = None
    # Riesgo de desplome (analysis/tail_risk, solo Alpha): P a 7 d y APR neto ya descontado (el que da el score).
    # Los dos None = apagado o no aplica; risk_missing = aplicaba pero no hubo velas.
    crash_prob: float = None
    net_apr_risk: float = None
    risk_missing: bool = False
    has_spot: bool = True
    spot_venue: str = ""            # "binance" (spot CEX) | "bsc" (solo on-chain Alpha)
    spot_volume: float = 0
    mins_to_next: float = -1
    next_funding_ts: int = 0
    history: dict = field(default_factory=dict)
    rsi: float = -1
    stability_grade: str = "D"
    estimated_hold_days: int = 0
    indicators: dict = field(default_factory=dict)
    is_exceptional: bool = False
    exceptional_reasons: list = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {
            "mode": "spot_perp",
            "spot_venue": self.spot_venue,
            "symbol": self.symbol, "exchange": self.exchange,
            "funding_rate": self.funding_rate,
            "interval_hours": self.interval_hours,
            "payments_per_day": self.payments_per_day,
            "price": self.price, "volume_24h": self.volume_24h,
            "accumulated_3d_pct": self.accumulated_3d_pct,
            "apr": self.apr,
            "daily_income_per_1000": self.daily_income_per_1000,
            "net_3d_revenue_per_1000": self.net_3d_revenue_per_1000,
            "fees_total": self.fees_total,
            "break_even_hours": self.break_even_hours,
            "score": self.score, "has_spot": self.has_spot,
            "score_heuristic": self.score_heuristic,
            "model_prediction": self.model_prediction,
            "confidence": self.confidence,
            "apr_p10": self.apr_p10,
            "apr_p90": self.apr_p90,
            "confidence_tier": self.confidence_tier,
            "size_mult": self.size_mult,
            "rel_width": self.rel_width,
            "crash_prob": self.crash_prob,
            "net_apr_risk": self.net_apr_risk,
            "risk_missing": self.risk_missing,
            "mins_to_next": self.mins_to_next,
            "next_funding_ts": self.next_funding_ts,
            "rsi": self.rsi,
            "stability_grade": self.stability_grade,
            "estimated_hold_days": self.estimated_hold_days,
            "is_exceptional": self.is_exceptional,
            "exceptional_reasons": self.exceptional_reasons,
        }
        if self.history:
            d["history"] = {
                "pct": self.history.get("pct", 0),
                "streak": self.history.get("streak", 0),
                "fee_drag": self.history.get("fee_drag", 0),
            }
            # Tasa media liquidada de la ventana (switch_analyzer la usa en vez
            # de la tasa vigente, que suele ser un pico).
            if self.history.get("settlement_avg") is not None:
                d["settlement_avg"] = self.history["settlement_avg"]
        if self.indicators:
            d["indicators"] = {
                "momentum_signal": self.indicators.get("momentum", {}).get("signal", ""),
                "momentum_roc": self.indicators.get("momentum", {}).get("roc", 0),
                "z_score": self.indicators.get("z_score", {}).get("z", 0),
                "z_risk": self.indicators.get("z_score", {}).get("risk", ""),
                "percentile": self.indicators.get("percentile", {}).get("percentile", 0),
                "regime": self.indicators.get("regime", {}).get("regime", ""),
                "is_spike_incoming": self.indicators.get("is_spike_incoming", False),
                "is_spike_ending": self.indicators.get("is_spike_ending", False),
                "is_bonanza": self.indicators.get("is_bonanza", False),
            }
        return d


@dataclass
class CrossExchangeOpportunity:
    """Mode 2: Long Exchange A + Short Exchange B."""
    symbol: str
    long_exchange: str
    short_exchange: str
    long_rate: float
    short_rate: float
    rate_differential: float
    long_price: float
    short_price: float
    accumulated_3d_pct: float
    apr: float
    daily_income_per_1000: float
    net_3d_revenue_per_1000: float
    total_fees: float
    long_interval_hours: int = 8
    short_interval_hours: int = 8
    long_ppd: float = 3
    short_ppd: float = 3
    break_even_hours: float = 0
    score: int = 0
    score_heuristic: int = 0      # score v11.0 (fallback / comparación vs modelo)
    model_prediction: float = None  # net_apr crudo predicho por el modelo ML (o None)
    margin_required_per_1000: float = 2000  # Need margin on both sides
    liquidation_risk: str = "MEDIUM"
    mins_to_next: float = -1
    next_funding_ts: int = 0
    stability_grade: str = "D"
    estimated_hold_days: int = 0
    volume_24h: float = 0
    history: dict = field(default_factory=dict)
    indicators: dict = field(default_factory=dict)
    is_exceptional: bool = False
    exceptional_reasons: list = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {
            "mode": "cross_exchange",
            "symbol": self.symbol,
            "long_exchange": self.long_exchange,
            "short_exchange": self.short_exchange,
            "long_rate": self.long_rate, "short_rate": self.short_rate,
            "rate_differential": self.rate_differential,
            "long_price": self.long_price,
            "short_price": self.short_price,
            "price": (self.long_price + self.short_price) / 2,
            "long_interval_hours": self.long_interval_hours,
            "short_interval_hours": self.short_interval_hours,
            "long_ppd": self.long_ppd,
            "short_ppd": self.short_ppd,
            "accumulated_3d_pct": self.accumulated_3d_pct,
            "apr": self.apr,
            "daily_income_per_1000": self.daily_income_per_1000,
            "net_3d_revenue_per_1000": self.net_3d_revenue_per_1000,
            "total_fees": self.total_fees,
            "break_even_hours": self.break_even_hours,
            "score": self.score,
            "score_heuristic": self.score_heuristic,
            "model_prediction": self.model_prediction,
            "margin_required_per_1000": self.margin_required_per_1000,
            "liquidation_risk": self.liquidation_risk,
            "mins_to_next": self.mins_to_next,
            "next_funding_ts": self.next_funding_ts,
            "stability_grade": self.stability_grade,
            "estimated_hold_days": self.estimated_hold_days,
            "volume_24h": self.volume_24h,
            "is_exceptional": self.is_exceptional,
            "exceptional_reasons": self.exceptional_reasons,
        }
        if self.history:
            d["history"] = {
                "pct": self.history.get("consistency_pct", self.history.get("pct", 0)),
                "streak": self.history.get("streak", 0),
                "fee_drag": self.history.get("fee_drag", 0),
            }
        if self.indicators:
            d["indicators"] = {
                "momentum_signal": self.indicators.get("momentum", {}).get("signal", ""),
                "momentum_roc": self.indicators.get("momentum", {}).get("roc", 0),
                "z_score": self.indicators.get("z_score", {}).get("z", 0),
                "z_risk": self.indicators.get("z_score", {}).get("risk", ""),
                "percentile": self.indicators.get("percentile", {}).get("percentile", 0),
                "regime": self.indicators.get("regime", {}).get("regime", ""),
                "is_spike_incoming": self.indicators.get("is_spike_incoming", False),
                "is_spike_ending": self.indicators.get("is_spike_ending", False),
                "is_bonanza": self.indicators.get("is_bonanza", False),
            }
        return d


@dataclass
class Position:
    symbol: str
    exchange: str
    entry_fr: float
    entry_price: float
    entry_time: int  # ms timestamp
    carry: str       # "Positive" or "Reverse"
    capital_used: float
    ih: int = 8
    sl_pct: float = 0
    earned_real: float = 0
    last_earn_update: float = 0
    last_fr_used: float = 0
    mode: str = "spot_perp"
    long_exchange: str = ""
    short_exchange: str = ""
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])

    def to_dict(self) -> dict:
        return {
            "id": self.id, "symbol": self.symbol, "exchange": self.exchange,
            "entry_fr": self.entry_fr, "entry_price": self.entry_price,
            "entry_time": self.entry_time, "carry": self.carry,
            "capital_used": self.capital_used, "ih": self.ih,
            "sl_pct": self.sl_pct, "earned_real": self.earned_real,
            "last_earn_update": self.last_earn_update,
            "last_fr_used": self.last_fr_used,
            "mode": self.mode,
            "long_exchange": self.long_exchange,
            "short_exchange": self.short_exchange,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Position":
        return cls(
            symbol=d["symbol"], exchange=d["exchange"],
            entry_fr=d["entry_fr"], entry_price=d["entry_price"],
            entry_time=d["entry_time"], carry=d["carry"],
            capital_used=d["capital_used"], ih=d.get("ih", 8),
            sl_pct=d.get("sl_pct", 0), earned_real=d.get("earned_real", 0),
            last_earn_update=d.get("last_earn_update", 0),
            last_fr_used=d.get("last_fr_used", 0),
            mode=d.get("mode", "spot_perp"),
            long_exchange=d.get("long_exchange", ""),
            short_exchange=d.get("short_exchange", ""),
            id=d.get("id", str(uuid.uuid4())[:8]),
        )
