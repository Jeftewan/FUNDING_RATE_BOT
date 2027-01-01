"""Datos del estudio Yield: pools de Raydium/Orca con perp en Binance — LOCAL, read-only, sin llaves.

  python -u scripts/yield_dataset.py                 # todos los pasos (reanudable)
  python -u scripts/yield_dataset.py --step pools|vol|perp|anchors|liq|check [--only METAx]

La liquidez activa sale de los eventos de swap (no del TVL de hoy): el RPC público guarda el historial, pero
`getSignaturesForAddress` solo acepta firmas como cursor. Se salta en el tiempo con la firma de un bloque («ancla») por día.
Salida: `cache/yield/` (pools.json, vol/, perp/, anchors.json, liq/).
"""
import argparse
import base64
import collections
import hashlib
import json
import os
import math
import struct
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "cache" / os.environ.get("YIELD_OUT", "yield")          # otra carpeta = otro periodo
RPC = "https://api.mainnet-beta.solana.com"
FAPI = "https://fapi.binance.com"
GECKO = "https://api.geckoterminal.com/api/v2/networks/solana/pools"
RAY = "https://api-v3.raydium.io"
ORCA = "https://api.orca.so/v2/solana"
HOUR, DAY = 3600, 86400
DAYS = int(os.environ.get("YIELD_DAYS", "150"))
GECKO_RATE = 0.16               # medido: unas 10 llamadas por minuto
ANCHOR_HOUR = 21                 # UTC: cierre de la sesión de EE. UU., cuando se concentra el volumen
STABLE = {"USDC", "USDT", "USDG", "USD1", "PYUSD"}
CRYPTO = {"SOL": "SOLUSDT", "WSOL": "SOLUSDT", "CBBTC": "BTCUSDT", "WBTC": "BTCUSDT", "WETH": "ETHUSDT",
          "ETH": "ETHUSDT", "ZEC": "ZECUSDT", "HYPE": "HYPEUSDT"}
SCAN, READ_D = 6, 100_000   # días entre lecturas del barrido; USD de densidad para leer a diario
MIN_VOL_14D = 50_000             # USD/día en la mejor ventana de 14 días: por debajo no pudo ser elegible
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
LIM = Limiter()


def http(url, body=None, key=None, per_s=5.0, tries=5, timeout=40):
    err = None
    for i in range(tries):
        LIM.wait(key or url.split("/")[2], per_s)
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                         headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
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
    print(f"  fallo {url[:90]}: {err}", flush=True)
    return None


def rpc(method, params, tries=5):
    for i in range(tries):
        r = http(RPC, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, key=method, per_s=RPC_RATE.get(method, 0.85))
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


def save(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    tmp.replace(p)


def load(p: Path, default=None):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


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


# ── Pasos ─────────────────────────────────────────────────────────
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


def step_pools(_):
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
            raise SystemExit(f"sin respuesta: {u}")
        if u.startswith(RAY):
            for x in (r.get("data") or {}).get("data", []):
                add_ray(x)
        else:
            for x in r.get("data", []):
                if mint in (x["tokenMintA"], x["tokenMintB"]):
                    add_orca(x)
    print(f"candidatos {len(cand)} de {len(mints)} mints", flush=True)
    save(OUT / "candidates.json", list(cand.values()))


def step_filter(_):
    """Deja los pools que alguna vez pudieron ser elegibles por volumen. Reanudable: un fallo de red no excluye al pool."""
    daily, keep, now = load(OUT / "daily.json", {}), [], int(time.time())
    cand = load(OUT / "candidates.json")
    for n, p in enumerate(cand):
        if p["id"] in daily:
            continue
        r = http(f"{GECKO}/{p['id']}/ohlcv/day?aggregate=1&limit={DAYS}&currency=usd", key="gecko", per_s=GECKO_RATE, tries=8)
        if r is None:
            continue
        daily[p["id"]] = r
        if n % 10 == 0:
            save(OUT / "daily.json", daily)
            print(f"filtro {n}/{len(cand)}", flush=True)
    save(OUT / "daily.json", daily)
    lost = [p["id"] for p in cand if p["id"] not in daily]
    if lost:
        print("sin volumen, repetir el paso:", len(lost))
        return
    for p in cand:
        r = daily[p["id"]]
        v = {z[0]: z[5] for z in ((r or {}).get("data") or {}).get("attributes", {}).get("ohlcv_list", []) if z[0] > now - DAYS * DAY}
        d0 = now // DAY * DAY
        s = [v.get(d0 - i * DAY, 0) for i in range(DAYS)]
        best = max(sum(s[i:i + 14]) / 14 for i in range(DAYS - 13))
        if best >= MIN_VOL_14D:
            keep.append(dict(p, vol_best14=round(best), vol_total=round(sum(s))))
    if len([p for p in keep if p["kind"] == "crypto"]) > 8:
        top = sorted((p for p in keep if p["kind"] == "crypto"), key=lambda p: -p["vol_total"])[:8]
        keep = [p for p in keep if p["kind"] != "crypto"] + top
    save(OUT / "pools.json", {"asof": now, "pools": sorted(keep, key=lambda p: -p["vol_total"])})
    print(f"pools {len(keep)}: tradfi {sum(p['kind'] == 'tradfi' for p in keep)}, tvl hoy < 20k {sum(p['tvl'] < 2e4 for p in keep)}")


def pools(only=None):
    ps = load(OUT / "pools.json")["pools"]
    return [p for p in ps if not only or p["sym"] == only or p["id"].startswith(only)]


def step_vol(only):
    asof = load(OUT / "pools.json")["asof"]
    for p in pools(only):
        f = OUT / "vol" / f"{p['id']}.json"
        if f.exists():
            continue
        rows, before = {}, asof
        while before > asof - DAYS * DAY:
            r = http(f"{GECKO}/{p['id']}/ohlcv/hour?aggregate=1&limit=1000&before_timestamp={before}&currency=usd", key="gecko", per_s=GECKO_RATE)
            l = ((r or {}).get("data") or {}).get("attributes", {}).get("ohlcv_list", [])
            if not l:
                break
            rows.update({int(z[0]): [z[4], z[5]] for z in l})
            if l[-1][0] >= before:
                break
            before = l[-1][0]
        save(f, sorted([t, *v] for t, v in rows.items() if t >= asof - DAYS * DAY))
        print(f"vol {p['venue']} {p['sym']} {len(rows)}", flush=True)


def step_perp(only):
    asof = load(OUT / "pools.json")["asof"]
    for s in sorted({p["perp"] for p in pools(only)}):
        f = OUT / "perp" / f"{s}.json"
        if f.exists():
            continue
        k, t = [], (asof - DAYS * DAY) * 1000
        while True:
            r = http(f"{FAPI}/fapi/v1/klines?symbol={s}&interval=1h&startTime={t}&limit=1500")
            k += [[z[0] // 1000, float(z[4]), float(z[7])] for z in r or []]
            if not r or len(r) < 1500:
                break
            t = r[-1][0] + 1
        fu, t = [], (asof - DAYS * DAY) * 1000
        while True:
            r = http(f"{FAPI}/fapi/v1/fundingRate?symbol={s}&startTime={t}&limit=1000")
            fu += [[z["fundingTime"] // 1000, float(z["fundingRate"])] for z in r or []]
            if not r or len(r) < 1000:
                break
            t = r[-1]["fundingTime"] + 1
        save(f, {"k": k, "funding": fu})
        print(f"perp {s} velas {len(k)} funding {len(fu)}", flush=True)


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


def step_anchors(_):
    f = OUT / "anchors.json"
    a, asof = load(f, {}), load(OUT / "pools.json", {"asof": int(time.time())})["asof"]
    slot0, t0, lock = rpc("getSlot", []), int(time.time()), threading.Lock()
    days = [asof // DAY * DAY - i * DAY for i in range(DAYS + 1)]
    todo = [d for d in days if str(d) not in a and d + ANCHOR_HOUR * HOUR <= asof]

    def run(day):
        target = day + ANCHOR_HOUR * HOUR
        with lock:
            near = min([(slot0, t0)] + [(v["slot"], v["t"]) for v in a.values()], key=lambda z: abs(z[1] - target))
        s, bt = block_at(target, *near)
        for k in range(8 if s else 0):
            b = rpc("getBlock", [s + k, {"transactionDetails": "signatures", "rewards": False, "maxSupportedTransactionVersion": 1}], tries=2)
            if b and b.get("signatures"):
                with lock:
                    a[str(day)] = {"slot": s + k, "t": bt, "sig": b["signatures"][0]}
                    save(f, a)
                return
        print("ancla sin bloque", day, flush=True)

    with ThreadPoolExecutor(10) as ex:
        list(ex.map(run, todo))
    print(f"anclas {len(a)} de {len(days)}", flush=True)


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


def step_liq(only, workers=24, scan=False):
    """`scan`: 1 lectura cada `SCAN` días de todos los pools. Completa: diaria, solo donde la densidad se acercó al mínimo elegible."""
    anchors = load(OUT / "anchors.json")
    todo, state, lock = [], {}, threading.Lock()
    for p in pools(only):
        q = state[p["id"]] = load(OUT / "liq" / f"{p['id']}.json", {})
        if scan:
            todo += [(p, d, 1) for i, d in enumerate(sorted(anchors, reverse=True)) if i % SCAN == 0 and d not in q]
            continue
        top = max((e[1] for v in q.values() for e in v), default=0)
        if top < READ_D:
            continue
        dv = collections.defaultdict(float)
        for t, _, v in load(OUT / "vol" / f"{p['id']}.json", []):
            dv[t // DAY * DAY] += v
        todo += [(p, d, 1) for d in anchors if d not in q and dv[int(d)] >= 5000]
    todo.sort(key=lambda z: z[1])
    print(f"lecturas pendientes {len(todo)} en {len({z[0]['id'] for z in todo})} pools", flush=True)
    done, t0 = [0], time.time()

    def run(z):
        p, d, n = z
        r = liq_day(p, anchors[d]["sig"], anchors[d]["t"], n)
        with lock:
            if r is not None:
                state[p["id"]][d] = r
            done[0] += 1
            if done[0] % 100 == 0 or done[0] == len(todo):
                for k, v in state.items():
                    save(OUT / "liq" / f"{k}.json", v)
                print(f"liq {done[0]}/{len(todo)} {round((time.time() - t0) / 60, 1)} min", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(run, todo))


def intra_day(p, day, fees, sig, n=4):
    """`n` lecturas del día en los cuantiles de la comisión horaria (0–20 h UTC). None = fallo de red."""
    f = fees[:ANCHOR_HOUR]
    if sum(f) <= 0:
        return []
    cum, want = [sum(f[:i + 1]) / sum(f) for i in range(len(f))], []
    for k in range(n):
        q = (k + .5) / n
        h = next(i for i, c in enumerate(cum) if c >= q)
        lo = cum[h - 1] if h else 0
        want.append(day + (h + (q - lo) / (cum[h] - lo)) * HOUR)
    sigs, before = [], sig                                      # todas las operaciones del día, hacia atrás desde el ancla
    for _ in range(25):
        s = rpc("getSignaturesForAddress", [p["id"], {"before": before, "limit": 1000}])
        if s is None:
            return None
        sigs += [z for z in s if not z["err"]]
        if len(s) < 1000 or s[-1]["blockTime"] < want[0] - HOUR:
            break
        before = s[-1]["signature"]
    got = []
    for t in want:
        for z in sorted((z for z in sigs if abs(z["blockTime"] - t) <= 1.5 * HOUR), key=lambda z: abs(z["blockTime"] - t))[:8]:
            tx = rpc("getTransaction", [z["signature"], {"encoding": "json", "maxSupportedTransactionVersion": 1}], tries=3)
            ev = None
            for l in ((tx or {}).get("meta") or {}).get("logMessages") or []:
                if l.startswith("Program data: "):
                    ev = parse_event(base64.b64decode(l[14:]), p) or ev
            if ev:
                got.append([z["blockTime"], ev["D"], ev["px"], ev["fee"]])
                break
    return got


def step_intra(only, workers=24):
    """Lecturas intradía de los pool-día en posición (`yield_study.py --held`)."""
    held, anchors, P = load(OUT / "held.json"), load(OUT / "anchors.json"), {p["id"]: p for p in pools(only)}
    f, lock, done, t0 = OUT / "liq_intra.json", threading.Lock(), [0], time.time()
    state = load(f, {})
    todo = [(k, *k.split("|")) for k in held if k not in state and k.split("|")[0] in P and k.split("|")[1] in anchors]
    print("pool-día pendientes", len(todo), flush=True)

    def run(z):
        k, i, d = z
        r = intra_day(P[i], int(d), held[k], anchors[d]["sig"])
        with lock:
            if r is not None:
                state[k] = r
            done[0] += 1
            if done[0] % 25 == 0 or done[0] == len(todo):
                save(f, state)
                print(f"intra {done[0]}/{len(todo)} {round((time.time() - t0) / 60, 1)} min", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(run, todo))


def step_check(only):
    """Cobertura y contraste: tasa de comisión del evento contra la nominal; precio del evento contra el perp."""
    print("venue sym tvl dias_vol dias_liq D_mediana D_hoy/D_med fee_evento/nominal px/perp")
    for p in pools(only):
        v, q = load(OUT / "vol" / f"{p['id']}.json", []), load(OUT / "liq" / f"{p['id']}.json", {})
        k = {z[0]: z[1] for z in load(OUT / "perp" / f"{p['perp']}.json", {"k": []})["k"]}
        ev = [e for d in sorted(q) for e in q[d]]
        if not ev:
            print(p["venue"][:4], p["sym"], round(p["tvl"]), "sin lecturas")
            continue
        med = lambda x: sorted(x)[len(x) // 2] if x else float("nan")
        D = [e[1] for e in ev]
        fr = [e[3] / p["fee"] for e in ev if e[3]]
        pr = [e[2] / k[e[0] // HOUR * HOUR] for e in ev if k.get(e[0] // HOUR * HOUR)]
        print(p["venue"][:4], p["sym"], round(p["tvl"]), len({z[0] // DAY for z in v if z[2]}), sum(bool(x) for x in q.values()),
              round(med(D)), round(med(D[-9:]) / med(D), 2), round(med(fr), 2) if fr else "-", round(med(pr), 4) if pr else "-")


STEPS = {"pools": step_pools, "filter": step_filter, "vol": step_vol, "perp": step_perp, "anchors": step_anchors, "scan": lambda only: step_liq(only, scan=True), "liq": step_liq, "intra": step_intra, "check": step_check}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=STEPS)
    ap.add_argument("--only")
    a = ap.parse_args()
    for name, fn in STEPS.items():
        if a.step in (None, name) and not (a.step is None and name in ("pools", "filter") and (OUT / "pools.json").exists()):
            print(f"== {name}", flush=True)
            fn(a.only)
