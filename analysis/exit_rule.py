"""Salida según la entrada: resultado de precio de cerrar ahora y objetivo mínimo. Funciones puras.

Con la misma cantidad en ambas piernas el precio deja `b0 − b1·r` (b = perp/spot − 1 al entrar y al salir;
r = precio de salida / entrada): la entrada fija la vara y la salida pesa según cuánto se movió el precio.
La app solo usa `close_now` (aviso del diálogo de cierre). El objetivo y el freno son del estudio
(scripts/exit_target_study.py) y no pasaron el criterio: no usarlos en producción. Todo en % del nocional de entrada.
"""
import numpy as np

PERP_FEE = 0.05        # taker del perp, % por lado
IDLE_DAILY = 0.04      # % por día de cupo ocupado sin cobrar
REACH_Q, REACH_HOURS, REACH_MIN = 0.90, 72, 12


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


def close_now(pos, spot_px, perp_px, fee=PERP_FEE):
    """Aviso del diálogo de cierre: USD que deja el precio al cerrar ya (incluye parciales y rebalanceos) y el basis de
    venta (%) desde el que no se pierde en precio. None si faltan precios o cantidades de entrada."""
    se, pe, sq, pq = (float(pos.get(k) or 0) for k in ("spot_entry_price", "entry_price", "spot_qty", "perp_qty"))
    if min(se, pe, sq, pq) <= 0 or not spot_px or not perp_px:
        return None
    done = float(pos.get("realized_price_pnl") or 0)
    perp_leg = pq * (pe - perp_px * (1 + fee / 100))
    need = (se * sq - perp_leg - done) / sq                       # precio de venta del spot que deja el total en 0
    return {"price_usd": round(sq * (spot_px - se) + perp_leg + done, 4), "spot_usd": round(sq * (spot_px - se), 4),
            "perp_usd": round(perp_leg, 4), "realized_usd": round(done, 4), "basis_now": round((spot_px / perp_px - 1) * 100, 4),
            "basis_even": round((need / perp_px - 1) * 100, 4)}
