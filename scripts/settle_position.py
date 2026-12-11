#!/usr/bin/env python3
"""Liquida en basyo una posición spot_perp que los SEGUROS ya cerraron en el exchange.

Caso ARIA #56 (2026-11-10): el SL recompró el short y la venta límite Kyber vendió el spot,
pero el cierre del vigilante falló (token Alpha offline) y la posición quedó `active`.
Este script lee los fills reales y la cierra por la misma ruta que un cierre normal
(`JobRunner._finalize_close`: user_history con price_pnl, exec_json y notas):
  * SL (algo order) → actualOrderId → `trade_executor.order_fills` (precio y comisión).
  * Venta límite: Kyber (`kyber_limit_order.get_order` + `_bsc_filled`) o Binance spot.
  * Funding real: FUNDING_FEE desde la entrada (`BinanceAccount.funding_income`).
  * price_pnl = (venta spot − spot_entry·qty) + (perp_entry·qty − costo recompra).
Aborta si el short sigue abierto o si las piernas no se llenaron completas.
Solo LEE el exchange (no envía órdenes). DRY-RUN por defecto; `--apply` escribe la DB.
FERNET_KEY (para descifrar las keys del usuario) se toma de Railway con --railway; nunca se imprime.

    python scripts/settle_position.py --pos 56 --railway [--apply]
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RAILWAY_PROJECT = "7dc7767e-983c-45a6-afc0-be5210dee632"
RAILWAY_VARS = ("FERNET_KEY", "EXCHANGE_PROXY_URL")


def _load_env():
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _railway_env():
    out = subprocess.run(["railway", "variables", "--json", "-p", RAILWAY_PROJECT, "-e", "production",
                          "-s", "FUNDING_RATE_BOT"], capture_output=True, text=True, shell=os.name == "nt")
    try:
        data = json.loads(out.stdout)
    except ValueError:
        sys.exit("No se pudieron leer las variables de Railway (¿railway login?)")
    for k in RAILWAY_VARS:
        if data.get(k):
            os.environ[k] = data[k]


def _app():
    from flask import Flask
    from core.database import db
    url = os.environ["DATABASE_URL"]
    for pre in ("postgres://", "postgresql://"):
        if url.startswith(pre):
            url = "postgresql+psycopg2://" + url[len(pre):]
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=url, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    return app


class _Worker:
    _notified_alerts = {}


def _ts(sec):
    return datetime.fromtimestamp(sec, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _open_qtys(pos):
    """Cantidades de la apertura (entrada `auto_open`): la fila ya las descontó en los parciales."""
    pj = pos.get("payments") or pos.get("payments_json") or []
    if any(p.get("kind") == "topup" for p in pj if isinstance(p, dict)):
        sys.exit("La posición tiene top-ups: --with-partials no los soporta")
    for p in pj:
        if isinstance(p, dict) and p.get("kind") == "auto_open":
            legs = {lg.get("kind"): float(lg.get("amount") or 0) for lg in p.get("legs") or []}
            if legs.get("spot") and legs.get("perp"):
                return legs["spot"], legs["perp"]
    sys.exit("Sin entrada auto_open con cantidades: no se pueden reconstruir las piernas")


def _partial_swaps(pos, token, address):
    """(base vendida, USDT, gas USD, txs) de los swaps de los cierres parciales ya registrados,
    medidos por los Transfer de cada recibo (no por el saldo: BULLA #61)."""
    from exchanges import onchain_bsc as ob
    sold = usdt = fee = 0.0
    txs = []
    for p in pos.get("payments") or pos.get("payments_json") or []:
        if not isinstance(p, dict) or p.get("kind") != "auto_close_partial":
            continue
        fee += sum(float(lg.get("fee_usd") or 0) for lg in p.get("legs") or [] if lg.get("kind") == "spot")
        for h in p.get("order_ids") or []:
            if not (isinstance(h, str) and h.startswith("0x") and len(h) == 66):
                continue
            rc = ob.wait_receipt(h)
            if int(rc.get("status", "0x0"), 16) != 1:
                continue
            d = ob.transfer_deltas(rc, address, (token["address"], ob.USDT))
            sold += ob.from_wei(-min(0, d.get(token["address"].lower(), 0)), int(token["decimals"]))
            usdt += ob.from_wei(max(0, d.get(ob.USDT.lower(), 0)), ob.USDT_DECIMALS)
            txs.append(h)
    return sold, usdt, fee, txs


def settle(app, pos_id, with_partials=False, allow_closed=False):
    """→ (pos, res, info) con los fills reales; aborta si no está liquidada en el exchange.
    allow_closed: la posición ya está cerrada en basyo (--hist): se re-miden sus fills."""
    from core.db_models import UserPosition, UserWallet
    from core.db_persistence import DBPersistence
    from exchanges import trade_executor as te
    from exchanges.binance_account import BinanceAccount
    from execution.jobs import position_token

    with app.app_context():
        row = UserPosition.query.get(pos_id)
        if not row or row.status != ("closed" if allow_closed else "active"):
            sys.exit(f"posición {pos_id} no existe o no está {'cerrada' if allow_closed else 'activa'}")
        dbp = DBPersistence()
        pos = dbp._pos_to_dict(row)
        uid = row.user_id
        creds = dbp.load_user_exchange_keys(uid, row.exchange)
        wallet = UserWallet.query.filter_by(user_id=uid, chain="bsc").first()
        address = wallet.address if wallet else None
        token = position_token(pos) if pos.get("spot_venue") == "bsc" else None
    if not creds or str(creds.get("api_key", "")).startswith("gAAAA"):
        sys.exit("No se pudieron descifrar las API keys (¿FERNET_KEY? usa --railway)")
    prot = pos.get("protection") or {}
    sym = pos["symbol"]
    perp_sym = te.to_ccxt_symbol(sym, "swap")
    perp = te._build_client(pos["exchange"], creds, default_type="swap")
    perp.load_time_difference()
    te._ensure_markets(perp)

    # Ya cerrada (--hist): un short vivo del símbolo sería otra posición de la cuenta.
    short = 0.0 if allow_closed else te._open_perp_size(perp, perp_sym, "short")
    if short is None or short > 0:
        sys.exit(f"El short sigue abierto o no se pudo leer (short={short}): no está liquidada")

    # Pierna perp: el SL.
    sl = prot.get("perp") or {}
    o = perp.fetch_order(sl["id"], perp_sym, {"trigger": True})
    if te._algo_state(o) != "filled" or not (o.get("info") or {}).get("actualOrderId"):
        sys.exit(f"El SL {sl.get('id')} no figura llenado (estado {te._algo_state(o)})")
    actual = o["info"]["actualOrderId"]
    pf = te.order_fills(perp, perp_sym, actual)
    trades = perp.fetch_my_trades(perp_sym, params={"orderId": actual})
    sl_ts = min(t["timestamp"] for t in trades) / 1000 if trades else None

    # Pierna spot: la venta límite del seguro.
    spot = prot.get("spot") or {}
    open_qty = _open_qtys(pos) if with_partials else None
    swap_sold = swap_usdt = swap_fee = 0.0
    swap_txs = []
    if spot.get("venue") == "bsc":
        from exchanges import kyber_limit_order as klo
        ko = klo.get_order(address, spot["id"])
        sold, usdt = te._bsc_filled(spot, ko)
        if with_partials:
            swap_sold, swap_usdt, swap_fee, swap_txs = _partial_swaps(pos, token, address)
        txs = (ko or {}).get("transactions") or []
        spot_ts = max(int(t.get("txTime") or 0) for t in txs) if txs else None
        spot_ids = [str(spot["id"])] + [t.get("txHash") for t in txs]
        spot_fee = 0.0
        from exchanges import onchain_bsc as ob
        left = ob.from_wei(ob.erc20_balance(token["address"], address), int(token["decimals"])) if token else None
    else:
        spot_cli = te._build_client(pos["exchange"], creds, default_type="spot")
        spot_cli.load_time_difference()
        te._ensure_markets(spot_cli)
        spot_sym = te.to_ccxt_symbol(sym, "spot")
        f = te.order_fills(spot_cli, spot_sym, spot["id"])
        sold, usdt, spot_fee = f["gross"], f["cost"], f["fee_usd"]
        spot_ts, spot_ids, left = None, [str(spot["id"])], None

    lo_sold, lo_usdt = sold, usdt
    sold, usdt, spot_fee = sold + swap_sold, usdt + swap_usdt, spot_fee + swap_fee
    spot_qty, perp_qty = open_qty or (float(pos["spot_qty"]), float(pos["perp_qty"]))
    if pf["gross"] < perp_qty * 0.99 or sold < spot_qty * 0.99:
        sys.exit(f"Llenados incompletos: perp {pf['gross']:g}/{perp_qty:g}, spot {sold:g}/{spot_qty:g}")
    if with_partials and left is not None and left * (usdt / sold) >= 1.0:
        sys.exit(f"Queda spot en la wallet ({left:g}): no está liquidada")

    # Funding real del exchange desde la entrada.
    entry_ms = int(pos.get("entry_time") or 0)
    income = BinanceAccount(creds).funding_income(sym, entry_ms)
    if sl_ts:      # sin short tras el SL: lo posterior es de otra posición del símbolo
        income = [r for r in income if r["ts"] <= sl_ts * 1000 + 60_000]
    funding = round(sum(r["amount"] for r in income), 8)

    spot_entry = float(pos.get("spot_entry_price") or 0)
    perp_entry = float(pos.get("entry_price") or 0)
    spot_leg = usdt - spot_entry * sold
    perp_leg = perp_entry * pf["gross"] - pf["cost"]
    spot_px, perp_px = usdt / sold, pf["cost"] / pf["gross"]
    res = {
        "price_pnl": round(spot_leg + perp_leg, 6),
        "exit_fees_usd": round(pf["fee_usd"] + spot_fee, 6),
        "protection_filled": {"perp_filled": pf["gross"], "perp_cost": pf["cost"],
                              "spot_filled": sold, "spot_cost": usdt},
        "order_ids": [str(actual)] + spot_ids[:1] + swap_txs,
        "spot_exit_price": spot_px, "perp_exit_price": perp_px,
        "exec": {"spot_exit_price": spot_px, "perp_exit_price": perp_px,
                 "exit_basis_pct": round((spot_px / perp_px - 1) * 100, 4),
                 "spot_leg_pnl": round(spot_leg, 6), "perp_leg_pnl": round(perp_leg, 6),
                 "sl_trigger": prot.get("sl_price"), "sl_fill_ts": sl_ts, "spot_fill_ts": spot_ts,
                 "spot_fills": len(spot_ids) - 1, "spot_dust_left": left,
                 "limit_sold": lo_sold, "limit_usdt": lo_usdt, "swap_sold": swap_sold,
                 "swap_usdt": swap_usdt, "swap_txs": swap_txs,
                 "settled_by": "scripts/settle_position.py" + (" --with-partials" if with_partials else "")},
    }
    info = {"uid": uid, "funding_exchange": funding, "funding_db": float(pos.get("earned_real") or 0),
            "n_funding": len(income), "sl_ts": sl_ts, "spot_ts": spot_ts, "pf": pf, "sold": sold,
            "usdt": usdt, "spot_leg": spot_leg, "perp_leg": perp_leg, "left": left,
            "lo_sold": lo_sold, "lo_usdt": lo_usdt, "swap_sold": swap_sold, "swap_usdt": swap_usdt}
    return pos, res, info


def _perp_buys(trades, qty):
    """Recompras del short (BUY) en orden, hasta `qty`: (gross, cost, fee_usd, ts último, ids).
    Incluye el ADL (Binance lo registra como fill BUY con comisión 0)."""
    gross = cost = fee = 0.0
    last, ids = None, []
    for t in sorted((t for t in trades if t.get("side") == "buy"), key=lambda t: t["timestamp"]):
        if gross >= qty * 0.999:
            break
        amt = min(float(t["amount"]), qty - gross)
        px = float(t["price"])
        gross += amt
        cost += amt * px
        f = t.get("fee") or {}
        if (f.get("currency") or "USDT") in ("USDT", "USDC") and f.get("cost"):
            fee += float(f["cost"]) * amt / float(t["amount"])
        last = t["timestamp"] / 1000
        ids.append(str(t.get("id")))
    return gross, cost, fee, last, ids


def settle_fills(app, pos_id, spot_txs=()):
    """Posición SIN SL llenado cuyas piernas se cerraron fuera del flujo normal (BULLA #67,
    2026-12-05: short cerrado por ADL y spot vendido a mano). Rehace desde `auto_open`:
    perp = recompras BUY reales desde la entrada (userTrades, incluye el ADL); spot = swaps de
    los parciales + `spot_txs` extra, medidos por los Transfer de cada recibo."""
    from core.db_models import UserPosition, UserWallet
    from core.db_persistence import DBPersistence
    from exchanges import onchain_bsc as ob
    from exchanges import trade_executor as te
    from exchanges.binance_account import BinanceAccount
    from execution.jobs import position_token

    with app.app_context():
        row = UserPosition.query.get(pos_id)
        if not row or row.status != "active":
            sys.exit(f"posición {pos_id} no existe o no está activa")
        dbp = DBPersistence()
        pos = dbp._pos_to_dict(row)
        uid = row.user_id
        creds = dbp.load_user_exchange_keys(uid, row.exchange)
        wallet = UserWallet.query.filter_by(user_id=uid, chain="bsc").first()
        address = wallet.address if wallet else None
        token = position_token(pos) if pos.get("spot_venue") == "bsc" else None
    if not creds or str(creds.get("api_key", "")).startswith("gAAAA"):
        sys.exit("No se pudieron descifrar las API keys (¿FERNET_KEY? usa --railway)")
    if not token or not address:
        sys.exit("--fills solo soporta spot on-chain BSC")
    sym = pos["symbol"]
    perp_sym = te.to_ccxt_symbol(sym, "swap")
    perp = te._build_client(pos["exchange"], creds, default_type="swap")
    perp.load_time_difference()
    te._ensure_markets(perp)
    short = te._open_perp_size(perp, perp_sym, "short")
    if short is None or short > 0:
        sys.exit(f"El short sigue abierto o no se pudo leer (short={short}): no está liquidada")

    spot_qty, perp_qty = _open_qtys(pos)
    entry_ms = int(pos.get("entry_time") or 0)
    trades, t, now = [], entry_ms, int(time.time() * 1000)
    while t < now:
        e = min(t + 7 * 86400_000 - 1, now)
        trades += perp.fetch_my_trades(perp_sym, since=t, params={"endTime": e})
        t = e + 1
    pg, pc, pfee, perp_ts, perp_ids = _perp_buys(trades, perp_qty)
    if pg < perp_qty * 0.99:
        sys.exit(f"Recompras del short incompletas: {pg:g}/{perp_qty:g}")

    sold, usdt, spot_fee, txs = _partial_swaps(pos, token, address)
    for h in spot_txs:
        rc = ob.wait_receipt(h)
        if int(rc.get("status", "0x0"), 16) != 1:
            sys.exit(f"tx {h} revertida")
        d = ob.transfer_deltas(rc, address, (token["address"], ob.USDT))
        sold += ob.from_wei(-min(0, d.get(token["address"].lower(), 0)), int(token["decimals"]))
        usdt += ob.from_wei(max(0, d.get(ob.USDT.lower(), 0)), ob.USDT_DECIMALS)
        txs.append(h)
    left = ob.from_wei(ob.erc20_balance(token["address"], address), int(token["decimals"]))
    if sold < spot_qty * 0.99 or (left > spot_qty * 0.01 and left * (usdt / max(sold, 1e-12)) >= 1.0):
        sys.exit(f"Spot sin vender: medido {sold:g}/{spot_qty:g}, en la wallet {left:g} "
                 f"(¿falta --spot-tx?)")

    income = BinanceAccount(creds).funding_income(sym, entry_ms)
    income = [r for r in income if r["ts"] <= perp_ts * 1000 + 60_000]
    funding = round(sum(r["amount"] for r in income), 8)
    spot_entry = float(pos.get("spot_entry_price") or 0)
    perp_entry = float(pos.get("entry_price") or 0)
    spot_leg = usdt - spot_entry * sold
    perp_leg = perp_entry * pg - pc
    spot_px, perp_px = usdt / sold, pc / pg
    pf = {"gross": pg, "cost": pc, "fee_usd": pfee}
    res = {
        "price_pnl": round(spot_leg + perp_leg, 6),
        "exit_fees_usd": round(pfee + spot_fee, 6),
        "protection_filled": {"perp_filled": 0.0, "perp_cost": 0.0, "spot_filled": 0.0, "spot_cost": 0.0},
        "order_ids": perp_ids + txs,
        "spot_exit_price": spot_px, "perp_exit_price": perp_px,
        "exec": {"spot_exit_price": spot_px, "perp_exit_price": perp_px,
                 "exit_basis_pct": round((spot_px / perp_px - 1) * 100, 4),
                 "spot_leg_pnl": round(spot_leg, 6), "perp_leg_pnl": round(perp_leg, 6),
                 "sl_trigger": None, "sl_fill_ts": None, "perp_last_fill_ts": perp_ts,
                 "spot_fills": len(txs), "spot_dust_left": left, "swap_sold": sold, "swap_usdt": usdt,
                 "swap_txs": txs, "perp_trades": perp_ids,
                 "settled_by": "scripts/settle_position.py --fills"},
    }
    info = {"uid": uid, "funding_exchange": funding, "funding_db": float(pos.get("earned_real") or 0),
            "n_funding": len(income), "sl_ts": perp_ts, "spot_ts": None, "pf": pf, "sold": sold,
            "usdt": usdt, "spot_leg": spot_leg, "perp_leg": perp_leg, "left": left,
            "lo_sold": 0.0, "lo_usdt": 0.0, "swap_sold": sold, "swap_usdt": usdt}
    return pos, res, info


def _hist_row(app, hist_id):
    from core.db_models import UserHistory
    with app.app_context():
        h = UserHistory.query.get(hist_id)
        if not h or not h.position_id:
            sys.exit(f"user_history #{hist_id} no existe o no tiene position_id")
        return {"position_id": h.position_id, "earned": float(h.earned or 0), "fees": float(h.fees or 0),
                "net_earned": float(h.net_earned or 0), "price_pnl": h.price_pnl}


def _apply_hist(app, hist_id, pos_id, funding, fees, net, res):
    """Reemplaza en la fila cerrada el PnL de precio, las fees y el neto por los re-medidos."""
    from core.database import db
    from core.db_models import UserHistory, UserPosition
    with app.app_context():
        h, p = UserHistory.query.get(hist_id), UserPosition.query.get(pos_id)
        old = (h.earned, h.price_pnl, h.fees, h.net_earned)
        ej = {**(h.exec_json or {}), **res["exec"], "protection_filled": res["protection_filled"]}
        h.earned, h.price_pnl, h.fees, h.net_earned = funding, res["price_pnl"], fees, net
        h.exec_json = ej
        p.earned_real, p.realized_price_pnl, p.exit_fees_real = funding, res["price_pnl"], res["exit_fees_usd"]
        h.notes = (h.notes or "") + (f"Corregida con scripts/settle_position.py --hist {hist_id} @ "
                                     f"{datetime.now().isoformat()}: earned/price_pnl/fees/net {old} → "
                                     f"{(round(funding, 6), res['price_pnl'], round(fees, 6), round(net, 6))} "
                                     f"(venta límite Kyber llenada antes del cierre y no registrada)\n")
        db.session.commit()
        print(f"Escrito: user_history #{h.id} net {h.net_earned:+.4f} price_pnl {h.price_pnl:+.4f} fees {h.fees:.4f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pos", type=int)
    ap.add_argument("--hist", type=int, help="corrige una fila de user_history YA cerrada con solo una pierna "
                                             "(BULLA #60: la límite Kyber llenó antes de que su API lo reportara)")
    ap.add_argument("--apply", action="store_true", help="escribe en la DB (por defecto dry-run)")
    ap.add_argument("--railway", action="store_true", help="toma FERNET_KEY de Railway (no se imprime)")
    ap.add_argument("--with-partials", action="store_true",
                    help="la posición ya tiene cierres parciales registrados (BULLA #61): rehace las "
                         "piernas desde la apertura (límite Kyber + swaps medidos por recibo) y "
                         "reemplaza el PnL de precio y las fees de salida ya registrados")
    ap.add_argument("--fills", action="store_true",
                    help="sin SL llenado: short cerrado por ADL/fuera de basyo y spot vendido aparte "
                         "(BULLA #67). Rehace las piernas con las recompras reales y los recibos")
    ap.add_argument("--spot-tx", action="append", default=[],
                    help="con --fills: tx BSC extra que vendió el spot (p. ej. venta manual); repetible")
    args = ap.parse_args()
    _load_env()
    if args.railway:
        _railway_env()
    if (args.pos is None) == (args.hist is None):
        ap.error("usa --pos N (posición activa) o --hist N (fila ya cerrada)")
    app = _app()
    hist = _hist_row(app, args.hist) if args.hist else None
    if hist:
        args.pos = hist["position_id"]
    if args.fills and hist:
        ap.error("--fills solo con --pos (posición activa)")
    if args.fills:
        pos, res, info = settle_fills(app, args.pos, args.spot_tx)
        args.with_partials = True      # reemplaza lo registrado por los parciales
    else:
        pos, res, info = settle(app, args.pos, with_partials=args.with_partials, allow_closed=bool(hist))

    entry_fees = float(pos.get("entry_fees_real") if pos.get("entry_fees_real") is not None
                       else pos.get("entry_fees") or 0)
    fees = entry_fees + res["exit_fees_usd"]
    funding = info["funding_exchange"]
    net = funding + res["price_pnl"] - fees
    end = info["sl_ts"] or time.time()
    hours = (end - float(pos.get("entry_time") or 0) / 1000) / 3600
    pf = info["pf"]
    print(f"Posición #{args.pos} {pos['symbol']} (user {info['uid']}), {hours:.1f} h")
    print(f"  {'Recompra del short (ADL/externa)' if args.fills else 'SL llenado'} "
          f"{_ts(info['sl_ts']) if info['sl_ts'] else '?'}: {pf['gross']:g} @ "
          f"{res['perp_exit_price']:.6g} (trigger {res['exec']['sl_trigger']}), comisión {pf['fee_usd']:.4f}")
    print(f"  Venta spot {_ts(info['spot_ts']) if info['spot_ts'] else '?'}: {info['sold']:g} → "
          f"{info['usdt']:.4f} USDT @ {res['spot_exit_price']:.6g} ({res['exec']['spot_fills']} llenados), "
          f"polvo {info['left']}")
    if args.with_partials:
        print(f"    límite Kyber {info['lo_sold']:g} → {info['lo_usdt']:.4f} | swaps del bot "
              f"{info['swap_sold']:g} → {info['swap_usdt']:.4f} (por recibo)")
        print(f"    registrado antes: realized_price_pnl {pos.get('realized_price_pnl')} "
              f"exit_fees_real {pos.get('exit_fees_real')} (se reemplazan)")
    print(f"  Funding: exchange {funding:+.4f} ({info['n_funding']} pagos) | DB {info['funding_db']:+.4f}")
    print(f"  Precio: spot {info['spot_leg']:+.4f} perp {info['perp_leg']:+.4f} → {res['price_pnl']:+.4f} "
          f"(basis de salida {res['exec']['exit_basis_pct']:+.3f} %)")
    print(f"  Fees: entrada {entry_fees:.4f} + salida {res['exit_fees_usd']:.4f} = {fees:.4f}")
    print(f"  NETO: {net:+.4f} USD")
    if hist:
        print(f"  user_history #{args.hist} registrado: earned {hist['earned']:+.4f} price_pnl {hist['price_pnl']} "
              f"fees {hist['fees']:.4f} net {hist['net_earned']:+.4f}")
    if not args.apply:
        print("DRY-RUN: nada escrito (usa --apply)")
        return

    if hist:
        _apply_hist(app, args.hist, args.pos, funding, fees, net, res)
        return

    from core.database import db
    from core.db_models import UserHistory, UserPosition
    from execution.jobs import JobRunner
    with app.app_context():
        row = UserPosition.query.get(args.pos)
        if abs(funding - (row.earned_real or 0)) > 1e-6:
            row.earned_real = funding
        old = None
        if args.with_partials:
            # res trae el PnL de precio y las fees de salida COMPLETOS: lo de los parciales
            # (mal medido) no se suma encima.
            old = (row.realized_price_pnl, row.exit_fees_real)
            row.realized_price_pnl = 0.0
            row.exit_fees_real = 0.0
        db.session.commit()
    JobRunner(app, _Worker())._finalize_close(info["uid"], pos, res["exit_fees_usd"], res, "settle")
    with app.app_context():
        h = (UserHistory.query.filter_by(user_id=info["uid"], symbol=pos["symbol"])
             .order_by(UserHistory.id.desc()).first())
        p = UserPosition.query.get(args.pos)
        h.reason = p.close_reason = "external" if args.fills else "protection_sl"
        h.hours = round(hours, 4)
        if info["sl_ts"]:
            h.closed_at = p.closed_at = datetime.fromtimestamp(info["sl_ts"], timezone.utc)
        h.notes = (h.notes or "") + (
            f"Liquidada con scripts/settle_position.py --fills: short recomprado fuera de basyo (ADL) y "
            f"spot vendido aparte ({', '.join(args.spot_tx) or 'parciales'}) @ {datetime.now().isoformat()}\n"
            if args.fills else
            f"Liquidada con scripts/settle_position.py: SL y venta límite del seguro "
            f"ya ejecutados en el exchange @ {datetime.now().isoformat()}\n")
        if old:
            h.notes += (f"--with-partials: reemplaza realized_price_pnl {old[0]} y exit_fees_real {old[1]} "
                        f"registrados por el cierre parcial (fills tardíos de la límite Kyber)\n")
        db.session.commit()
        print(f"Escrito: user_history #{h.id} net {h.net_earned:+.4f} price_pnl {h.price_pnl:+.4f} "
              f"fees {h.fees:.4f}; posición {p.status}")


if __name__ == "__main__":
    main()
