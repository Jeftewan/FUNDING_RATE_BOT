"""Costo real de comprar y vender cada token por Jupiter (mitad de la ida y vuelta) — LOCAL, solo cotiza, no opera.

  python -u scripts/yield_costs.py            # escribe cache/yield/swapcost.json {mint: [sym, costo a 750 USD, costo a 2.000 USD]}
"""
import json
import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import certifi

OUT = Path(__file__).resolve().parent.parent / "cache" / "yield"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
CTX = ssl.create_default_context(cafile=certifi.where())


def quote(a, b, n):
    u = f"https://lite-api.jup.ag/swap/v1/quote?inputMint={a}&outputMint={b}&amount={n}&slippageBps=500"
    for _ in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), context=CTX, timeout=20) as r:
                return int(json.load(r)["outAmount"])
        except Exception:
            time.sleep(4)
    return None


def side(mint, usd):
    o = quote(USDC, mint, usd * 10**6)
    b = quote(mint, USDC, o) if o else None
    return None if not b else round((1 - b / usd / 1e6) / 2, 5)


if __name__ == "__main__":
    f = OUT / "swapcost.json"
    M = {p["mint"]: p["sym"] for p in json.loads((OUT / "pools.json").read_text())["pools"] if p["kind"] == "tradfi"}
    with ThreadPoolExecutor(2) as ex:
        R = dict(zip(M, ex.map(lambda m: [M[m], side(m, 750), side(m, 2000)], M)))
    f.write_text(json.dumps(R, indent=0))
    for v in sorted(R.values(), key=lambda v: v[1] if v[1] is not None else 9):
        print(*v)
