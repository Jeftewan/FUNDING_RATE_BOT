#!/usr/bin/env python3
"""Forense de una posición spot_perp cerrada — LOCAL, solo lectura (no envía órdenes ni escribe la DB).

Preguntas: ¿el neto registrado es real?, ¿cuánto fue estrategia y cuánto un precio fuera de mercado?
Caso de origen: PIEVERSE #64 (2026-12-28, +286 USDT; la venta límite Kyber se llenó a 6.41 con el mercado en 4.52).

  neto = funding + precio − fees
  exceso = Σ tramos (spot_exit − referencia) · cantidad; referencia = precio medio spot al iniciar cada job de salida.
  En una venta de un golpe el exceso es precio fuera de mercado; en ventas por tramos incluye lo que se movió el precio.

Contrasta el registro con el recibo BSC, las velas 1m del perp y, con --railway, los fills y el funding de Binance.
Un dato ausente sale como «sin verificar»: nunca se supone. No imprime email, keys ni la wallet completa.

    python scripts/position_forensics.py --pos 64 [--railway] [--report]
"""
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from gap_study import classify  # noqa: E402

OK, DIFF, UNKNOWN = "cuadra", "NO CUADRA", "sin verificar"
RPCS = ("https://bsc-dataseed.bnbchain.org", "https://bsc-dataseed1.defibit.io", "https://bsc-dataseed2.bnbchain.org")
SWAP_TOPICS = ("0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83",   # Pancake V3
               "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67")   # Uniswap V3
OFF_MARKET_PCT = 2.0    # |venta spot / referencia − 1| que amerita mirar el pool
POOL_BLOCKS = 5         # bloques previos al llenado que se revisan


# ───────────────────────── cálculo (puro, con tests) ─────────────────────────
def exit_parts(hist: dict, jobs=()) -> list:
    """Tramos de salida [{exec, job}]: cierres parciales, rebalanceos y el cierre final.
    `user_history.exec_json` solo describe el último (BULLA #68 salió en tres)."""
    parts = [{"exec": j["result_json"]["exec"], "job": j} for j in jobs
             if j["kind"] != "open" and j["status"] == "done" and j["result_json"].get("exec")]
    last = hist.get("exec_json") or {}
    if last and not any(all(q["exec"].get(k) == last.get(k) for k in ("spot_exit", "perp_exit")) for q in parts):
        parts.append({"exec": last, "job": None})
    return parts


def _excess(ex: dict):
    """(USDT por encima de la referencia, USDT a la referencia) de la venta spot, o None sin referencia."""
    if not ex.get("spot_qty_out"):
        return 0.0, 0.0
    ref = (ex.get("exit_ref_mids") or {}).get("spot_mid")
    if not ref or ex.get("spot_exit") is None:
        return None
    return (ex["spot_exit"] - ref) * ex["spot_qty_out"], ref * ex["spot_qty_out"]


def decompose(hist: dict, parts=None) -> dict:
    """Desglose del neto de una fila de user_history. None = no se puede calcular."""
    parts = exit_parts(hist) if parts is None else parts
    funding, fees = float(hist.get("earned") or 0), float(hist.get("fees") or 0)
    price = hist.get("price_pnl")
    price = None if price is None else float(price)
    cap = float(hist.get("capital_used") or 0)
    ref = [_excess(q["exec"]) for q in parts]
    known = bool(ref) and None not in ref and sum(r[1] for r in ref) > 0
    excess = sum(r[0] for r in ref) if known else None
    price_pct = price / cap * 100 if price is not None and cap else None
    return {
        "funding": funding, "fees": fees, "price": price, "excess": excess,
        "price_market": price - excess if price is not None and excess is not None else None,
        "net": float(hist.get("net_earned") or 0),
        "net_calc": None if price is None else funding + price - fees,
        "off_pct": excess / sum(r[1] for r in ref) * 100 if known else None,
        "price_pct": price_pct,
        "kind": classify(price_pct, hist.get("reason") or "") if price_pct is not None else UNKNOWN,
    }


def legs_price_pnl(parts: list):
    """PnL de precio rehecho con entrada y salida de cada pierna de cada tramo, o None si falta alguna."""
    total = 0.0
    for ex in (q["exec"] for q in parts):
        for leg, sign in (("spot", 1), ("perp", -1)):
            if ex.get(f"{leg}_qty_out") == 0:
                continue
            v = [ex.get(f"{leg}_{k}") for k in ("exit", "entry", "qty_out")]
            if None in v:
                return None
            total += sign * (v[0] - v[1]) * v[2]
    return total if parts else None


def leg_total(parts: list, leg: str):
    """Σ salida × cantidad de una pierna en todos los tramos, o None si falta un precio."""
    v = [(q["exec"].get(f"{leg}_exit"), q["exec"].get(f"{leg}_qty_out")) for q in parts]
    v = [x for x in v if x[1] != 0]
    return sum(a * b for a, b in v) if v and not any(None in x for x in v) else None


def compare(name, recorded, measured, tol, unit="USDT", why="") -> tuple:
    if recorded is None or measured is None:
        return name, UNKNOWN, why or "falta el dato"
    st = OK if abs(recorded - measured) <= tol else DIFF
    return name, st, f"registrado {recorded:.4f} · medido {measured:.4f} {unit}"


def verdict(checks) -> str:
    bad = [c[0] for c in checks if c[1] == DIFF]
    if bad:
        return "NO CUADRA: " + ", ".join(bad)
    miss = [c[0] for c in checks if c[1] == UNKNOWN]
    return "REAL en lo verificado; sin verificar: " + ", ".join(miss) if miss else "REAL"


def swap_of(log: dict, token: str, token_dec: int = 18, quote_dec: int = 18):
    """Swap V3 token/USDT → {token, usdt, price} (+ entra al pool, − sale), o None si no es un swap."""
    from exchanges.onchain_bsc import USDT
    if not log.get("topics") or log["topics"][0].lower() not in SWAP_TOPICS:
        return None
    d = log["data"][2:]
    a0, a1 = (int.from_bytes(bytes.fromhex(d[i:i + 64]), "big", signed=True) for i in (0, 64))
    p = (int(d[128:192], 16) / 2 ** 96) ** 2          # token1 por token0, en unidades mínimas
    if int(token, 16) > int(USDT, 16):
        a0, a1, p = a1, a0, (1 / p if p else 0)
    return {"token": a0 / 10 ** token_dec, "usdt": a1 / 10 ** quote_dec, "price": p * 10 ** (token_dec - quote_dec)}


# ───────────────────────── lectura ─────────────────────────
def _j(v):
    return json.loads(v) if isinstance(v, str) and v else v


def load(pos_id: int) -> dict:
    from sqlalchemy import text
    from _scoring_data import get_engine
    with get_engine().connect() as c:
        c.execute(text("SET TRANSACTION READ ONLY"))
        c.execute(text("SET LOCAL statement_timeout='20s'"))

        def q(s, **k):
            return [dict(r) for r in c.execute(text(s), k).mappings()]
        pos = q("SELECT * FROM user_positions WHERE id=:i", i=pos_id)
        hist = q("SELECT * FROM user_history WHERE position_id=:i ORDER BY id DESC", i=pos_id)
        if not pos or not hist:
            sys.exit(f"posición {pos_id}: sin fila en {'user_history' if pos else 'user_positions'}")
        jobs = q("SELECT id, kind, status, params_json, result_json, created_at, updated_at FROM execution_jobs "
                 "WHERE position_id=:i ORDER BY id", i=pos_id)
        w = q("SELECT address FROM user_wallets WHERE user_id=:u AND chain='bsc'", u=pos[0]["user_id"])
    p, h = pos[0], hist[0]
    h["exec_json"] = _j(h.get("exec_json")) or {}
    p["protection_json"] = _j(p.get("protection_json")) or {}
    for j in jobs:
        j["params_json"], j["result_json"] = _j(j["params_json"]) or {}, _j(j["result_json"]) or {}
    return {"pos": p, "hist": h, "jobs": jobs, "parts": exit_parts(h, jobs), "wallet": w[0]["address"] if w else None}


def _rpc(method, params, i=0):
    import requests
    for k in range(len(RPCS)):
        try:
            r = requests.post(RPCS[(i + k) % len(RPCS)], timeout=12,
                              json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).json()
            if r.get("result") is not None:
                return r["result"]
        except (requests.RequestException, ValueError):
            pass
    return None


def check_spot(d: dict) -> tuple:
    """(contraste de la venta spot con sus recibos BSC, líneas de contexto)."""
    from exchanges import kyber_limit_order as klo
    from exchanges.onchain_bsc import USDT, transfer_deltas
    name, notes = "venta spot", []
    if d["pos"].get("spot_venue") != "bsc":
        return (name, UNKNOWN, "el spot no es on-chain BSC"), notes
    closes, rec = [q["job"] for q in d["parts"] if q["job"]], leg_total(d["parts"], "spot")
    token = next((j["params_json"]["token"] for j in reversed(closes) if j["params_json"].get("token")), None)
    if not (closes and token and d["wallet"] and rec):
        return (name, UNKNOWN, "sin job de cierre, token o precio de salida"), notes
    txs, fills = set(), []
    for j in closes:
        legs = [l for l in j["result_json"].get("legs") or [] if l.get("kind") == "spot"]
        txs |= set(re.findall(r"0x[0-9a-fA-F]{64}\b", json.dumps(legs)))
    lo = (d["pos"]["protection_json"].get("spot") or {}) if any(
        (j["result_json"].get("protection_filled") or {}).get("spot_cost") for j in closes) else {}
    if lo.get("venue") == "bsc" and lo.get("id"):
        try:
            o = klo.get_order(d["wallet"], lo["id"]) or {}
        except Exception as e:
            return (name, UNKNOWN, f"Kyber no respondió ({type(e).__name__})"), notes
        fills = [t["txHash"] for t in o.get("transactions") or [] if t.get("txHash")]
        txs |= set(fills)
        notes.append(f"orden límite Kyber {lo['id']}: {o.get('status', '?')}, {len(fills)} llenado(s)")
    if not txs:
        return (name, UNKNOWN, "sin hash de transacción"), notes
    with ThreadPoolExecutor(4) as pool:
        rcs = list(pool.map(lambda h: _rpc("eth_getTransactionReceipt", [h]), sorted(txs)))
    if not all(rcs):
        return (name, UNKNOWN, f"{rcs.count(None)} de {len(rcs)} recibos no disponibles en RPC públicos"), notes
    addr, dec, usdt = token["address"].lower(), int(token.get("decimals") or 18), 0.0
    for rc in rcs:
        usdt += transfer_deltas(rc, d["wallet"], (addr, USDT)).get(USDT.lower(), 0) / 1e18
    ck = compare(name, rec, usdt, max(0.05, rec * 0.001))
    off = decompose(d["hist"], d["parts"])["off_pct"]
    if off is not None and abs(off) >= OFF_MARKET_PCT:
        notes += pool_notes([rc for rc in rcs if rc["transactionHash"] in fills], addr, dec)
    return ck, notes


def pool_notes(rcs, token, dec) -> list:
    """Llenados de la límite Kyber (los hace un tercero): a cuánto revendió y el mayor swap previo del pool."""
    out = []
    for rc in rcs:
        fill = [(l["address"].lower(), swap_of(l, token, dec)) for l in rc["logs"]]
        fill = [(a, s) for a, s in fill if s and s["token"] > 0]
        if not fill:
            continue
        addr, s = fill[0]
        out.append(f"tx {rc['transactionHash'][:14]}…: quien la llenó revendió {s['token']:.4g} tokens en el pool "
                   f"{addr[:10]}… por {s['usdt'] * -1:,.2f} USDT ({-s['usdt'] / s['token']:.4g} c/u)")
        b = int(rc["blockNumber"], 16)
        with ThreadPoolExecutor(4) as pool:
            blocks = list(pool.map(lambda n: (n, _rpc("eth_getBlockReceipts", [hex(n)], n)),
                                   range(b - POOL_BLOCKS, b)))
        seen = [(n, r["transactionHash"], sw) for n, rs in blocks for r in rs or [] for l in r["logs"]
                if l["address"].lower() == addr and (sw := swap_of(l, token, dec))]
        if seen:
            n, h, sw = max(seen, key=lambda x: abs(x[2]["usdt"]))
            verb = "compra" if sw["usdt"] > 0 else "venta"
            out.append(f"antes, bloque {n - b:+d}: {verb} de {abs(sw['usdt']):,.0f} USDT (tx {h[:14]}…) "
                       f"dejó el pool en {sw['price']:.4g}")
    return out


def check_perp_market(d: dict) -> tuple:
    """Cada salida del perp cae dentro de las velas 1m entre el inicio y el fin de su job."""
    import requests
    name, msgs, st = "perp en rango de mercado", [], OK

    def ms(t):
        return int(t.replace(tzinfo=t.tzinfo or timezone.utc).timestamp() * 1000)
    todo = [q for q in d["parts"] if q["exec"].get("perp_exit") and q["exec"].get("perp_qty_out")]
    if not todo or not all(q["job"] for q in todo):
        return name, UNKNOWN, "sin precio de salida o job de cierre"
    for q in todo:
        px = q["exec"]["perp_exit"]
        try:
            k = requests.get("https://fapi.binance.com/fapi/v1/klines", timeout=12, params={
                "symbol": f"{d['pos']['symbol']}USDT", "interval": "1m", "limit": 1500,
                "startTime": ms(q["job"]["created_at"]) - 60_000, "endTime": ms(q["job"]["updated_at"])}).json()
            lo, hi = min(float(x[3]) for x in k), max(float(x[2]) for x in k)
        except (requests.RequestException, ValueError, TypeError, KeyError, IndexError):
            return name, UNKNOWN, "velas no disponibles"
        if not lo * 0.999 <= px <= hi * 1.001:
            st = DIFF
        msgs.append(f"salida {px:.6g} · velas 1m {lo:.6g}–{hi:.6g}")
    return name, st, "; ".join(msgs)


def check_binance(d: dict) -> list:
    """Recompra del short y funding contra la cuenta del usuario (GET)."""
    from core.db_persistence import DBPersistence
    from exchanges import trade_executor as te
    from exchanges.binance_account import BinanceAccount
    from settle_position import _app
    names = ("recompra del perp", "funding")
    p, h = d["pos"], d["hist"]
    with _app().app_context():
        creds = DBPersistence().load_user_exchange_keys(p["user_id"], p["exchange"])
    if not creds or str(creds.get("api_key", "")).startswith("gAAAA"):
        return [(n, UNKNOWN, "keys no descifradas") for n in names]
    t0 = int(p["entry_time"])
    t1 = int(h["closed_at"].replace(tzinfo=timezone.utc).timestamp() * 1000) + 60_000
    out, rec = [], leg_total(d["parts"], "perp")
    want = sum(q["exec"].get("perp_qty_out") or 0 for q in d["parts"])
    ids = [i for j in (q["job"] for q in d["parts"] if q["job"]) for leg in j["result_json"].get("legs") or []
           if leg.get("kind") == "perp" for i in leg.get("order_ids") or []]
    try:
        sym = te.to_ccxt_symbol(p["symbol"], "swap")
        cli = te._build_client(p["exchange"], creds, default_type="swap")
        cli.load_time_difference()
        te._ensure_markets(cli)
        tr = [t for i in ids for t in cli.fetch_my_trades(sym, params={"orderId": i})]
        qty = sum(float(t["amount"]) for t in tr)
        cost = sum(float(t["amount"]) * float(t["price"]) for t in tr)
        full = qty and abs(qty - want) <= qty * 0.001
        out.append(compare(names[0], rec if full else None, cost, max(0.02, cost * 0.0005),
                           why=f"las órdenes del job cubren {qty:g} de {want:g}"))
    except Exception as e:
        out.append((names[0], UNKNOWN, f"Binance: {type(e).__name__}"))
    try:
        f = [r["amount"] for r in BinanceAccount(creds).funding_income(p["symbol"], t0) if r["ts"] <= t1]
        rec = float(h["earned"] or 0)
        n, st, msg = compare(names[1], rec, sum(f), max(0.05, abs(rec) * 0.01))
        out.append((n, st, f"{msg} ({len(f)} pagos)"))
    except Exception as e:
        out.append((names[1], UNKNOWN, f"Binance: {type(e).__name__}"))
    return out


# ───────────────────────── salida ─────────────────────────
def render(d: dict, dec: dict, checks: list, notes: list) -> str:
    p, h = d["pos"], d["hist"]
    cap = float(h.get("capital_used") or 0)

    def n(v):
        return "sin dato" if v is None else f"{v:+.2f}"
    rows = [("Funding", dec["funding"]), ("Precio, con el spot a la referencia", dec["price_market"]),
            ("Venta spot frente a la referencia", dec["excess"]), ("Fees", -dec["fees"]),
            ("**Neto registrado**", dec["net"])]
    if dec["price_market"] is None:
        rows[1:3] = [("Precio (sin referencia al cerrar)", dec["price"])]
    L = [f"# Forense · {p['symbol']} #{p['id']} (user {p['user_id']})", "",
         f"- Cierre {h['closed_at']:%Y-%m-%d %H:%M} UTC, motivo `{h.get('reason')}`, {float(h.get('hours') or 0) / 24:.1f} d, "
         f"capital {cap:.2f} USDT",
         f"- **Veredicto: {verdict(checks)}** · tipo **{dec['kind']}**"
         + (f" (precio {dec['price_pct']:+.1f} % del capital)" if dec["price_pct"] is not None else "")]
    if dec["excess"] is not None and cap:
        L.append(f"- Neto con el spot vendido a la referencia: {dec['net'] - dec['excess']:+.2f} USDT "
                 f"({(dec['net'] - dec['excess']) / cap * 100:+.1f} %); se vendió {dec['off_pct']:+.1f} % frente a ella")
    L += ["", "| Componente | USDT |", "|---|---|"] + [f"| {a} | {n(b)} |" for a, b in rows]
    L += ["", "| Contraste | Estado | Detalle |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in checks]
    return "\n".join(L + ([""] + [f"- {x}" for x in notes] if notes else [])) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pos", type=int, required=True)
    ap.add_argument("--railway", action="store_true", help="contrasta con Binance (FERNET_KEY de Railway, no se imprime)")
    ap.add_argument("--report", action="store_true", help="además escribe reports/position_N_simbolo_fecha.md")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    from settle_position import _load_env, _railway_env
    _load_env()
    d = load(a.pos)
    dec = decompose(d["hist"], d["parts"])
    checks = [compare("neto = funding + precio − fees", dec["net"], dec["net_calc"], 0.01, why="sin PnL de precio"),
              compare(f"precio rehecho ({len(d['parts'])} tramo/s)", dec["price"], legs_price_pnl(d["parts"]), 0.01,
                      why="faltan precios de entrada o salida")]
    spot, notes = check_spot(d)
    checks += [spot, check_perp_market(d)]
    if a.railway:
        _railway_env()
        checks += check_binance(d)
    else:
        checks += [(n, UNKNOWN, "correr con --railway") for n in ("recompra del perp", "funding")]
    txt = render(d, dec, checks, notes)
    print(txt)
    if a.report:
        f = ROOT / "reports" / f"position_{a.pos}_{d['pos']['symbol'].lower()}_{datetime.now(timezone.utc):%Y%m%d}.md"
        f.write_text(txt, encoding="utf-8")
        print(f"→ {f.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
