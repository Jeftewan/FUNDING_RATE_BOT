"""Zona favorable: cuánto deja el precio al cerrar, según cómo se entró. Funciones puras.

Con la misma cantidad en ambas piernas el precio deja `b0 − b1·r` (b = perp/spot − 1 al entrar y al salir;
r = precio de salida / entrada): la entrada fija la vara y la salida pesa según cuánto se movió el precio.
Entrada, salida normal, venta del spot en el SL y vigilante usan esta cuenta (reports/prereg_zona_20261229.md).
`reachable`, `brake` y `exit_target` son del estudio scripts/exit_target_study.py y no pasaron el criterio: no usarlos
en producción. Todo en % del nocional de entrada, salvo lo que diga USD.
"""
import os

import numpy as np

PERP_FEE = 0.05        # taker del perp, % por lado
IDLE_DAILY = 0.04      # % por día de cupo ocupado sin cobrar
REACH_Q, REACH_HOURS, REACH_MIN = 0.90, 72, 12
ENTRY_FLOOR = 0.10     # basis mínima de cada tramo de compra, %: cubre las dos comisiones del perp
SL_SLIP = 0.5          # % que se supone que el SL llena por encima de su precio
SL_SPOT_RANGE = (-0.5, 1.0)   # la venta del spot nunca se aleja más que esto del SL, %


def enabled() -> bool:
    """ZONE_RULES=0 devuelve entrada, salida y SL a las reglas anteriores."""
    return os.environ.get("ZONE_RULES", "1") == "1"


def price_result(spot_entry, perp_entry, spot_px, perp_px, fee=PERP_FEE):
    """Resultado de precio de cerrar a `spot_px` (venta ejecutable) y `perp_px` (ask), con la comisión de recompra.
    Misma cantidad en ambas piernas, como opera producción."""
    return (spot_px - spot_entry + perp_entry - perp_px * (1 + fee / 100)) / spot_entry * 100


def result_at_basis(spot_entry, perp_entry, perp_px, sell_basis, fee=PERP_FEE):
    """Igual, si el spot se vendiera con basis de venta `sell_basis` (% sobre el perp)."""
    return price_result(spot_entry, perp_entry, perp_px * (1 + sell_basis / 100), perp_px, fee)


def reachable(hourly):
    """Basis de venta alcanzable: p90 de las últimas 72 lecturas horarias. None con menos de 12."""
    v = [x for x in list(hourly)[-REACH_HOURS:] if x is not None and np.isfinite(x)]
    return float(np.quantile(v, REACH_Q)) if len(v) >= REACH_MIN else None


def brake(payments, signal_ts, now):
    """Cuánto cede el objetivo desde la señal: funding pagado + cupo ocioso. `payments` = [(ts s, tasa %)] en orden."""
    paid = idle = 0.0
    past = [(ts, r) for ts, r in payments if ts <= now]
    for i, (ts, r) in enumerate(past):
        if ts > signal_ts and r < 0:
            paid -= r
        end = past[i + 1][0] if i + 1 < len(past) else now
        if r <= 0 and end > signal_ts:
            idle += (end - max(ts, signal_ts)) / 86_400 * IDLE_DAILY
    return paid + idle


def exit_target(gas, reach, given):
    """Mínimo aceptable: cubrir el gas, sin exigir más de lo que el token ofrece, menos lo cedido."""
    return (np.fmin(gas, reach) if reach is not None else gas) - given


def _legs(pos):
    return tuple(float(pos.get(k) or 0) for k in ("spot_entry_price", "entry_price", "spot_qty", "perp_qty"))


def applies(pos) -> bool:
    """¿La salida se rige por la zona? Solo si se entró con el perp encima: con la entrada en negativo casi nunca se
    llega (0,01 % del tiempo en 9 posiciones reales) y manda la regla de basis ≥ 0."""
    se, pe, sq, pq = _legs(pos)
    return enabled() and min(se, pe, sq, pq) > 0 and pe > se


def max_buy_price(perp_bid, floor=ENTRY_FLOOR):
    """Precio máximo del spot para que un tramo de compra quede con basis ≥ `floor`."""
    return perp_bid / (1 + floor / 100)


def min_sell_price(pos, perp_px, fee=PERP_FEE):
    """Precio de venta del spot que deja en 0 el resultado de precio de TODA la posición, con parciales y rebalanceos
    (`realized_price_pnl`), recomprando el short a `perp_px`. None si faltan precios o cantidades."""
    se, pe, sq, pq = _legs(pos)
    if min(se, pe, sq, pq) <= 0 or not perp_px:
        return None
    return se - (pq * (pe - perp_px * (1 + fee / 100)) + float(pos.get("realized_price_pnl") or 0)) / sq


def sl_spot(spot_entry, perp_entry, sl, slip=SL_SLIP, fee=PERP_FEE):
    """Venta del spot que acompaña al SL: el precio con que la operación sale en 0 si el SL llena `slip` % peor."""
    lo, hi = (sl * (1 + x / 100) for x in SL_SPOT_RANGE)
    return min(max(spot_entry - perp_entry + sl * (1 + slip / 100) * (1 + fee / 100), lo), hi)


def close_now(pos, spot_px, perp_px, fee=PERP_FEE):
    """Resultado de precio en USD de cerrar ya (incluye parciales y rebalanceos), por pierna y en % del nocional, y el
    basis de venta (%) desde el que no se pierde en precio. None si faltan precios o cantidades de entrada."""
    need = min_sell_price(pos, perp_px, fee)
    if need is None or not spot_px:
        return None
    se, pe, sq, pq = _legs(pos)
    done = float(pos.get("realized_price_pnl") or 0)
    perp_leg = pq * (pe - perp_px * (1 + fee / 100))
    usd = sq * (spot_px - se) + perp_leg + done
    return {"price_usd": round(usd, 4), "price_pct": round(usd / (se * sq) * 100, 4), "spot_usd": round(sq * (spot_px - se), 4),
            "perp_usd": round(perp_leg, 4), "realized_usd": round(done, 4), "basis_now": round((spot_px / perp_px - 1) * 100, 4),
            "basis_even": round((need / perp_px - 1) * 100, 4)}
