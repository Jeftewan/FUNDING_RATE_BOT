"""Matemática común de liquidez concentrada, en unidades crudas de la cadena."""
import math
import struct
from dataclasses import dataclass, field
from decimal import Decimal, getcontext

getcontext().prec = 60
Q64 = Decimal(2 ** 64)
LN_TICK = math.log(1.0001)


def u128(b, o):
    return int.from_bytes(b[o:o + 16], "little")


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def i32(b, o):
    return struct.unpack_from("<i", b, o)[0]


@dataclass
class PoolState:
    id: str
    venue: str
    mint0: str
    mint1: str
    vault0: str
    vault1: str
    spacing: int
    liquidity: int
    sqrt: Decimal                     # √(token1/token0), crudo
    tick: int
    growth0: int                      # comisiones acumuladas por unidad de liquidez, Q64
    growth1: int
    rewards: list = field(default_factory=list)      # [(mint, vault)] de incentivos activos
    enabled: bool = True
    extra: dict = field(default_factory=dict)


def sqrt_at(tick: int) -> Decimal:
    return (Decimal("1.0001") ** tick).sqrt()


def amounts(L: int, s: Decimal, lo: int, hi: int):
    """Cantidades crudas (token0, token1) de una posición con precio √ `s`."""
    a, b = sqrt_at(lo), sqrt_at(hi)
    s = min(max(s, a), b)
    return float(L * (b - s) / (s * b)), float(L * (s - a))


def liquidity_for(amount0: float, amount1: float, s: Decimal, lo: int, hi: int) -> int:
    """Mayor liquidez que se puede poner sin pasar de ninguna de las dos cantidades."""
    a, b = sqrt_at(lo), sqrt_at(hi)
    c = []
    if s < b:
        m = max(s, a)
        c.append(Decimal(amount0) * m * b / (b - m))
    if s > a:
        c.append(Decimal(amount1) / (min(s, b) - a))
    return int(min(c)) if c else 0


def ticks(s: Decimal, w_low: float, w_high: float, spacing: int):
    """Rango de ticks múltiplos de `spacing` a distancias logarítmicas `w_low` y `w_high` del precio actual (en el sentido token1/token0)."""
    t = 2 * float(s.ln()) / LN_TICK
    lo, hi = round((t - w_low / LN_TICK) / spacing) * spacing, round((t + w_high / LN_TICK) / spacing) * spacing
    return (lo, hi) if hi > lo else (lo, lo + spacing)


def token_price(st: PoolState, meta: dict) -> float:
    """USD por token, sin multiplicador."""
    p = float(st.sqrt) ** 2 * 10 ** (meta["dec_a"] - meta["dec_b"])
    return p if meta["quote_b"] else 1 / p


def growth_usd(st: PoolState, meta: dict) -> tuple:
    """(comisiones acumuladas en token, en estable) por unidad de liquidez, en unidades enteras de cada moneda."""
    g0, g1 = st.growth0 / 2 ** 64 / 10 ** meta["dec_a"], st.growth1 / 2 ** 64 / 10 ** meta["dec_b"]
    return (g0, g1) if meta["quote_b"] else (g1, g0)
