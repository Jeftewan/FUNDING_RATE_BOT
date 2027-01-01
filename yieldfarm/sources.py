"""Fuentes de datos del módulo Yield: RPC de Solana, GeckoTerminal, Raydium, Orca y Binance. Las comparten el estudio y la operación."""
import base64
import collections
import hashlib
import json
import logging
import os
import ssl
import struct
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("bot")
try:
    import certifi
    _SSL = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL = ssl.create_default_context()

PUBLIC_RPC = "https://api.mainnet-beta.solana.com"
RPC = os.environ.get("SOLANA_RPC_URL") or PUBLIC_RPC
FAPI = "https://fapi.binance.com"
GECKO = "https://api.geckoterminal.com/api/v2/networks/solana/pools"
RAY = "https://api-v3.raydium.io"
ORCA = "https://api.orca.so/v2/solana"
HOUR, DAY = 3600, 86400
GECKO_RATE = 0.16               # medido: unas 10 llamadas por minuto
ANCHOR_HOUR = 21                 # UTC: cierre de la sesión de EE. UU.; hora de la lectura diaria de liquidez
STABLE = {"USDC", "USDT", "USDG", "USD1", "PYUSD"}
CRYPTO = {"SOL": "SOLUSDT", "WSOL": "SOLUSDT", "CBBTC": "BTCUSDT", "WBTC": "BTCUSDT", "WETH": "ETHUSDT",
          "ETH": "ETHUSDT", "ZEC": "ZECUSDT", "HYPE": "HYPEUSDT"}
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SWAP_RAY = hashlib.sha256(b"event:SwapEvent").digest()[:8]
SWAP_ORCA = hashlib.sha256(b"event:Traded").digest()[:8]


class Limiter:
    """Llamadas por segundo por clave (método RPC o dominio)."""

    def __init__(self):
        self.next, self.lock = collections.defaultdict(float), threading.Lock()

    def wait(self, key, per_s):
        with self.lock:
            t = max(time.time(), self.next[key])
            self.next[key] = t + 1 / per_s
        time.sleep(max(0, t - time.time()))

    def pause(self, key, s):
        """Un 429 frena todo el método, no solo el hilo que lo recibió."""
        with self.lock:
            self.next[key] = max(self.next[key], time.time() + s)


RPC_RATE = {"getBlock": 0.45}    # por segundo; el RPC declara 6 por ventana de 10 s (10 en los demás métodos usados)
RPC_RPS = float(os.environ.get("SOLANA_RPC_RPS", "0.85"))     # RPC público; con uno propio se sube
LIM = Limiter()


def http(url, body=None, key=None, per_s=5.0, tries=5, timeout=40):
    err = None
    for i in range(tries):
        LIM.wait(key or url.split("/")[2], per_s)
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                         headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=timeout, context=_SSL).read())
        except urllib.error.HTTPError as e:
            err = e
            if e.code in (400, 404):
                return None
            if e.code == 429:
                LIM.pause(key or url.split("/")[2], 11)
                continue
        except Exception as e:
            err = e
        time.sleep(min(30, 2 ** i))
    log.warning("sin respuesta de %s: %s", url.split("/")[2], type(err).__name__)      # nunca la URL: el RPC puede llevar llave
    return None


def rpc(method, params, tries=5):
    for i in range(tries):
        r = http(RPC, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, key=method, per_s=RPC_RATE.get(method, RPC_RPS) if RPC == PUBLIC_RPC else RPC_RPS)
        if r and "result" in r:
            return r["result"]
        if r and (r.get("error") or {}).get("code") in (-32007, -32009, -32004):   # slot sin bloque
            return None
        time.sleep(1.5 * (i + 1))
    return None


def b58d(s):
    n = 0
    for c in s:
        n = n * 58 + B58.index(c)
    return n.to_bytes(32, "big")


# ── Decodificación ────────────────────────────────────────────────
def density(L, rp, pool):
    """USD por unidad de log-precio que cruza el precio: `L·√P/2` en la moneda estable."""
    return (L * rp / 2 if pool["quote_b"] else L / rp / 2) / 10 ** (pool["dec_b"] if pool["quote_b"] else pool["dec_a"])


def parse_event(data: bytes, pool: dict):
    """→ dict(D, px, fee_rate) o None. `px` = USD por token (unidades crudas, sin multiplicador)."""
    raw = b58d(pool["id"])
    if data[:8] == SWAP_RAY and data[8:40] == raw and len(data) >= 205:
        a0, a1 = struct.unpack("<Q", data[136:144])[0], struct.unpack("<Q", data[152:160])[0]
        zero_for_one = data[168] == 1
        rp = int.from_bytes(data[169:185], "little") / 2 ** 64
        L = int.from_bytes(data[185:201], "little")
        fee = None
        if len(data) >= 221:
            f0, f1 = struct.unpack("<2Q", data[205:221])
            fee = (f0 / a0 if zero_for_one and a0 else f1 / a1 if not zero_for_one and a1 else None)
    elif data[:8] == SWAP_ORCA and data[8:40] == raw and len(data) >= 121:
        a_to_b = data[40] == 1
        p0, p1 = (int.from_bytes(data[i:i + 16], "little") / 2 ** 64 for i in (41, 57))
        inp, out, _, _, lp, proto = struct.unpack("<6Q", data[73:121])
        dq = abs(p1 - p0) if a_to_b else abs(1 / p0 - 1 / p1) if p0 and p1 else 0
        if not dq or not out:
            return None
        L, rp, fee = out / dq, p1, (lp + proto) / inp if inp else None
    else:
        return None
    if not L or not rp:
        return None
    p = rp * rp * 10 ** (pool["dec_a"] - pool["dec_b"])
    return {"D": density(L, rp, pool), "px": p if pool["quote_b"] else 1 / p, "fee": fee}


def perps():
    info = http(FAPI + "/fapi/v1/exchangeInfo")
    px = {x["symbol"]: float(x["markPrice"]) for x in http(FAPI + "/fapi/v1/premiumIndex")}
    return {s["symbol"]: px.get(s["symbol"], 0) for s in info["symbols"] if s.get("contractType") == "TRADIFI_PERPETUAL"}


def match_perp(sym, price, tradfi):
    s = (sym or "").upper()
    for c in (s, s[:-1] if s.endswith("X") else s, {"XAUT": "XAU", "XAUT0": "XAU", "PAXG": "XAU"}.get(s, s)):
        q = tradfi.get(c + "USDT")
        if q and price and abs(price / q - 1) < 0.05:
            return c + "USDT"
    return None


def list_pools():
    """Pools concentrados de Raydium y Orca contra un estable, con perp en Binance. None si alguna fuente no respondió."""
    tradfi, mints, cand = perps(), {}, {}

    def add(venue, x, a, b, dec_a, dec_b, price, fee, lp, tvl, dyn):
        qa, qb = a["symbol"].upper() in STABLE, b["symbol"].upper() in STABLE
        if qa == qb or not price:
            return
        tok, px = (a, price) if qb else (b, 1 / price)
        perp = CRYPTO.get(tok["symbol"].upper()) or mints.get(tok["address"]) or match_perp(tok["symbol"], px, tradfi)
        if not perp:
            return
        kind = "crypto" if tok["symbol"].upper() in CRYPTO else "tradfi"
        if kind == "tradfi":
            mints[tok["address"]] = perp
        cand[x] = dict(id=x, venue=venue, sym=tok["symbol"], mint=tok["address"], name=tok.get("name"), perp=perp, kind=kind,
                       quote_b=qb, dec_a=dec_a, dec_b=dec_b, fee=fee, lp=lp, tvl=tvl, dyn=bool(dyn))

    def add_ray(x):
        c = x["config"]
        add("raydium", x["id"], x["mintA"], x["mintB"], x["mintA"]["decimals"], x["mintB"]["decimals"], x["price"], x["feeRate"],
            1 - (c["protocolFeeRate"] + c["fundFeeRate"]) / 1e6, x["tvl"], x.get("hasDynamicFee"))

    def add_orca(x):
        add("orca", x["address"], x["tokenA"], x["tokenB"], x["tokenA"]["decimals"], x["tokenB"]["decimals"], float(x["price"]),
            x["feeRate"] / 1e6, 1 - x["protocolFeeRate"] / 1e4, float(x["tvlUsdc"] or 0), x.get("adaptiveFeeEnabled"))

    for pg in range(1, 7):
        r = http(f"{RAY}/pools/info/list?poolType=concentrated&poolSortField=volume30d&sortType=desc&pageSize=250&page={pg}")
        for x in ((r or {}).get("data") or {}).get("data", []):
            add_ray(x)
    cur = ""
    for _i in range(6):
        r = http(f"{ORCA}/pools?sortBy=volume&sortDirection=desc&size=100{cur}")
        for x in (r or {}).get("data", []):
            add_orca(x)
        m = (r or {}).get("meta") or {}
        nx = (m.get("cursor") or {}).get("next") or m.get("next")
        if not nx:
            break
        cur = f"&next={nx}"
    urls = []                                      # todos los pools de cada mint, también los hoy vacíos
    for m in list(mints):
        urls += [(m, f"{RAY}/pools/info/mint?mint1={m}&poolType=concentrated&poolSortField=default&sortType=desc&pageSize=100&page=1"),
                 (m, f"{ORCA}/pools?token={m}&size=50")]
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda z: http(z[1]), urls))
    for (mint, u), r in zip(urls, res):
        if r is None:
            return None
        if u.startswith(RAY):
            for x in (r.get("data") or {}).get("data", []):
                add_ray(x)
        else:
            for x in r.get("data", []):
                if mint in (x["tokenMintA"], x["tokenMintB"]):
                    add_orca(x)
    return list(cand.values())


def gecko_hours(pool_id, before, n=1000):
    """[[hora, cierre, volumen USD]] hasta `before`, solo horas con operaciones. None si no respondió."""
    r = http(f"{GECKO}/{pool_id}/ohlcv/hour?aggregate=1&limit={n}&before_timestamp={before}&currency=usd", key="gecko", per_s=GECKO_RATE)
    return None if r is None else sorted([int(z[0]), z[4], z[5]] for z in ((r.get("data") or {}).get("attributes") or {}).get("ohlcv_list", []))


def perp_hours(symbol, since):
    """Velas de 1 h [[hora, cierre, volumen USD]] y funding [[hora, tasa]] del perp desde `since`."""
    k = http(f"{FAPI}/fapi/v1/klines?symbol={symbol}&interval=1h&startTime={since * 1000}&limit=1500")
    f = http(f"{FAPI}/fapi/v1/fundingRate?symbol={symbol}&startTime={since * 1000}&limit=1000")
    if k is None or f is None:
        return None
    return {"k": [[z[0] // 1000, float(z[4]), float(z[7])] for z in k], "funding": [[z["fundingTime"] // 1000, float(z["fundingRate"])] for z in f]}


# ── Liquidez de días pasados, desde los eventos de swap ───────────
def block_at(target, slot, t):
    """Slot con hora a ≤ 5 min de `target`, partiendo de un (slot, hora) conocido."""
    pace = 0.25
    for _ in range(12):
        if abs(t - target) <= 300:
            return slot, t
        nxt = int(slot + (target - t) / pace)
        for k in range(10):
            nt = rpc("getBlockTime", [nxt + k], tries=2)
            if nt:
                break
        else:
            return None, None
        nxt += k
        if nt != t and nxt != slot:
            pace = min(0.6, max(0.1, (nt - t) / (nxt - slot)))
        slot, t = nxt, nt
    return slot, t


def liq_day(p, sig, t_anchor, n=3):
    """Hasta `n` lecturas de liquidez antes del ancla, separadas en el tiempo."""
    s = rpc("getSignaturesForAddress", [p["id"], {"before": sig, "limit": 200}])
    if s is None:
        return None
    ok = [z for z in s if not z["err"] and z["blockTime"] > t_anchor - 30 * HOUR]     # nada de días anteriores
    if not ok:
        return []
    order = [int(i * (len(ok) - 1) / 8) for i in (0, 4, 8, 2, 6, 1, 3, 5, 7)]
    got, lost = [], False
    for i in dict.fromkeys(order):
        tx = rpc("getTransaction", [ok[i]["signature"], {"encoding": "json", "maxSupportedTransactionVersion": 1}], tries=3)
        ev, lost = None, lost or not tx
        for l in ((tx or {}).get("meta") or {}).get("logMessages") or []:
            if l.startswith("Program data: "):
                ev = parse_event(base64.b64decode(l[14:]), p) or ev
        if ev:
            got.append([ok[i]["blockTime"], ev["D"], ev["px"], ev["fee"]])
        if len(got) >= n:
            break
    return got if got or not lost else None         # None = fallo de red: se reintenta en otra corrida


def anchor(day):
    """Firma de una transacción cualquiera a las 21:00 UTC del día: punto de partida para leer hacia atrás. (firma, hora) o None."""
    slot, now = rpc("getSlot", []), int(time.time())
    if not slot:
        return None
    s, t = block_at(day + ANCHOR_HOUR * HOUR, slot, now)
    for k in range(8 if s else 0):
        b = rpc("getBlock", [s + k, {"transactionDetails": "signatures", "rewards": False, "maxSupportedTransactionVersion": 1}], tries=2)
        if b and b.get("signatures"):
            return b["signatures"][0], t
    return None
