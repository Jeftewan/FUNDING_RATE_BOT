"""Decisiones del módulo Yield: funciones puras, las mismas en estudio, papel y real.

Valores fijados en `reports/prereg_yield_20261231.md`; cambiarlos exige otro pre-registro.
"""
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    enter_margin: float = 1.3
    exit_margin: float = 1.1
    shrink: float = 0.6            # el margen de 14 d se encoge hacia 1
    width_k: float = 1.0           # medio rango = k · σ diaria · √7
    width_min: float = 0.015
    width_max: float = 0.35
    hedge: str = "delta"           # delta | half | static | none
    hedge_band: float = 0.10       # desvío que dispara el ajuste, sobre el valor del LP
    shape: str = "spot"
    max_lev: float = 5.0
    mmr: float = 0.025             # margen de mantenimiento de los perps TradFi
    floor: float = 0.045           # préstamo de USDC, anual
    premium: float = 0.05          # exigido sobre el piso
    slots: int = 3
    slot_frac: float = 0.34
    min_density: float = 300_000
    max_gap: float = 0.01          # separación pool–perp
    cooldown_h: int = 24           # tras salir por abajo
    guard: float = 1.0             # fracción del borde inferior que dispara la salida
    weekend_flat: bool = False
    perp_cost: float = 0.0007      # por lado
    gas: float = 0.02              # USD por transacción
    tx_cycle: int = 6
    # v2 (`reports/prereg_yield_v2_20261231.md`); los valores por defecto las dejan apagadas
    robust: bool = False           # R1: margen sin picos de comisión
    max_swap: float = 1.0          # R2: costo máximo por lado
    max_premium: float = 1.0       # R3: sobreprecio del pool frente al perp al entrar
    fast_exit: float = 0.0         # R4: sale si el margen de 3 días baja de aquí
    rotate: float = 0.0            # R5: veces que la ventaja de 7 días debe cubrir el costo del cambio
    market_floor: float = 0.0      # R7: mediana mínima del margen de 7 días de los elegibles


# Reglas que se operan (`reports/yield_rules_20261231.md`): C1 por su riesgo; R6 la que eligió el pre-registro
RULES = {"C1": Policy(robust=True, max_swap=.002, max_premium=.001, width_k=1.5), "R6": Policy(width_k=1.5)}


def expected_margin(m14: float, p: Policy) -> float:
    return 1 + p.shrink * (m14 - 1)


def width(sigma_d: float, p: Policy) -> float:
    return min(p.width_max, max(p.width_min, p.width_k * sigma_d * math.sqrt(7)))


def leverage(w: float, up24: float, p: Policy) -> float:
    """El short se liquida si el precio SUBE: debe aguantar el borde superior más el peor salto de 24 h visto."""
    return max(1.0, min(p.max_lev, 1 / (w + max(0.0, up24) + p.mmr)))


def capital_ratio(lev: float, p: Policy) -> float:
    """Capital por USD de LP: el LP más la garantía del short inicial (~medio LP)."""
    return 1.0 if p.hedge == "none" else 1 + 0.5 / lev


def hedge_target(token: float, token0: float, p: Policy) -> float:
    """Unidades de token en corto para una posición con `token` unidades (inicial `token0`)."""
    return {"delta": token, "half": token / 2, "static": token0, "none": 0.0}[p.hedge]


def needs_rehedge(target: float, short: float, price: float, value: float, p: Policy) -> bool:
    return p.hedge in ("delta", "half") and abs(target - short) * price > p.hedge_band * value


def net_apr(m_exp: float, density: float, sigma_d: float, funding_apr: float, swap_cost: float, size: float, up24: float, p: Policy, w: float = None) -> dict:
    """Neto anual esperado sobre el capital, con dilución y costos. `funding_apr` > 0 lo cobra el short. `w`: medio rango, si no es el de la regla."""
    w = width(sigma_d, p) if w is None else w
    own = 1 / (2 * w)                                # densidad por USD de LP
    m = m_exp * density / (density + size * own)
    lvr = own * sigma_d ** 2 / 2 * 365
    cycles = 365 * (sigma_d / w) ** 2                # salidas esperadas de un paseo sin deriva
    hedged = p.hedge != "none"
    cost = cycles * (swap_cost + (p.perp_cost if hedged else 0) + p.gas * p.tx_cycle / size)
    lev = leverage(w, up24, p)
    gross = m * lvr - lvr + (0.5 * funding_apr if hedged else 0) - cost
    return {"net": gross / capital_ratio(lev, p), "margin": m, "width": w, "lev": lev, "cost": cost}


def eligible(density: float, gap: float, p: Policy) -> bool:
    return density >= p.min_density and abs(gap) <= p.max_gap


def should_enter(est: dict, p: Policy) -> bool:
    return est["margin"] > p.enter_margin and est["net"] > p.floor + p.premium


def switch_cost(swap_cost: float, p: Policy) -> float:
    """Costo de deshacer una posición (medio LP en token), sobre el LP."""
    return 0.5 * (swap_cost + p.perp_cost)


def should_rotate(net_held: float, net_new: float, swap_held: float, swap_new: float, p: Policy) -> bool:
    """La ventaja neta anual, acumulada en 7 días, debe cubrir `rotate` veces salir de una y entrar en otra."""
    return p.rotate > 0 and (net_new - net_held) * 7 / 365 > p.rotate * (switch_cost(swap_held, p) + switch_cost(swap_new, p))


def exit_reason(x: float, w: float, margin_now: float, p: Policy):
    """`x` = ln(precio/entrada). → 'lower' | 'upper' | 'margin' | None."""
    if x <= -w * p.guard:
        return "lower"
    if x >= w:
        return "upper"
    if margin_now < p.exit_margin:
        return "margin"
    return None
