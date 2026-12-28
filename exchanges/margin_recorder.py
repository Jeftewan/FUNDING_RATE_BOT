"""Registro horario del préstamo de margin en Binance (carry inverso: long perp + short spot). SIN órdenes.

El estudio histórico (reports/reverse_carry_hist_20261228.md) solo falta medirlo en vivo: ¿se podía pedir prestado el
activo cuando apareció la señal? Una vez por hora guarda, para cada activo con margin y funding ≤ RECORD_MAX_RATE, el
inventario prestable y la tasa VIP 0. Tres llamadas públicas, sin clave. Se enciende con MARGIN_RECORD=1.
"""
import logging
import os
import time

log = logging.getLogger("bot")

INVENTORY_URL = "https://www.binance.com/bapi/margin/v1/public/margin/marketStats/available-inventory"
RATES_URL = "https://www.binance.com/bapi/margin/v1/public/margin/vip/spec/list-all"
RECORD_MAX_RATE = 0.0            # por período; la señal del estudio es ≤ −0,0001 durante 3 pagos
RETENTION_DAYS = 180


def enabled() -> bool:
    return os.environ.get("MARGIN_RECORD", "0") == "1"


def _get(url):
    import requests
    from exchanges.net import requests_proxies
    r = requests.get(url, timeout=20, proxies=requests_proxies(), headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.json().get("data")


def build_rows(premium: list, inventory: dict, rates: list, now: float) -> list:
    """Filas por activo con margin y funding ≤ RECORD_MAX_RATE; inventario en USD al precio mark."""
    vip0 = {}
    for d in rates or []:
        v = next((s for s in d.get("specs") or [] if str(s.get("vipLevel")) == "0"), None)
        if v:
            vip0[d["assetName"]] = float(v["dailyInterestRate"])
    rows = []
    for p in premium or []:
        pid = p.get("symbol") or ""
        sym = pid[:-4]
        if not pid.endswith("USDT") or sym not in inventory:
            continue
        rate = float(p.get("lastFundingRate") or 0)
        if rate > RECORD_MAX_RATE:
            continue
        rows.append({"symbol": sym, "ts_hour": int(now // 3600) * 3600, "funding_rate_est": rate,
                     "borrowable_usd": float(inventory[sym] or 0) * float(p.get("markPrice") or 0),
                     "daily_interest": vip0.get(sym)})
    return rows


def record(db, exchange_manager, now: float = None, get=_get) -> int:
    """Guarda la foto de la hora (idempotente) y borra lo viejo. Devuelve las filas nuevas."""
    from core.db_models import MarginInventorySnapshot as M
    ex = exchange_manager.get_exchange("binance")
    if not ex:
        return 0
    now = now or time.time()
    hour = int(now // 3600) * 3600
    if M.query.filter_by(ts_hour=hour).first():
        return 0
    rows = build_rows(ex.fapiPublicGetPremiumIndex(), (get(INVENTORY_URL) or {}).get("assets") or {}, get(RATES_URL), now)
    db.session.add_all([M(**r) for r in rows])
    M.query.filter(M.ts_hour < hour - RETENTION_DAYS * 86400).delete()
    db.session.commit()
    return len(rows)
