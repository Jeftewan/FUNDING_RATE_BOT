"""Comprueba en la red real, sin llave y sin enviar nada, las transacciones del módulo Yield (usa wallets públicas con saldo como pagador).

  python -u scripts/yield_sim_chain.py [SIMBOLO ...]
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from yieldfarm import defi, solana as sol, sources as so      # noqa: E402
from yieldfarm.venues import VENUES, base                     # noqa: E402

POOLS = json.loads((ROOT / "cache" / "yield" / "pools.json").read_text())["pools"]


def rich(st, progs, need0, need1):
    """Alguien que operó hace poco en el pool y tiene saldo de las dos monedas."""
    seen = set()
    for s in (so.rpc("getSignaturesForAddress", [st.id, {"limit": 200}]) or [])[::4][:40]:
        t = so.rpc("getTransaction", [s["signature"], {"encoding": "json", "maxSupportedTransactionVersion": 1}], tries=2)
        for b in ((t or {}).get("meta") or {}).get("postTokenBalances") or []:
            o = b.get("owner")
            if not o or o in seen or b["mint"] not in (st.mint0, st.mint1):
                continue
            seen.add(o)
            try:
                k = sol.K(o)
                if not k.is_on_curve():
                    continue
                v = sol.balances(k, {st.mint0: sol.K(progs[st.mint0]), st.mint1: sol.K(progs[st.mint1])})
                if v[st.mint0] >= need0 and v[st.mint1] >= need1 and sol.sol_balance(k) > .1:
                    return k
            except Exception:
                continue
    return None


def main(syms, venue=None):
    for sym in syms:
        for p in [p for p in POOLS if p["sym"] == sym and p["tvl"] > 20_000 and venue in (None, p["venue"])][:2]:
            v = VENUES[p["venue"]]
            st = v.pool_state(p["id"], sol.accounts([p["id"]])[p["id"]][1])
            mi = sol.mint_info([st.mint0, st.mint1, *[m for m, _ in st.rewards]])
            progs = {m: i["program"] for m, i in mi.items()}
            D = so.density(st.liquidity, float(st.sqrt), p)
            lo, hi = base.ticks(st.sqrt, .05, .05, st.spacing)
            L = base.liquidity_for(1e30, 1e30, st.sqrt, lo, hi) or 1
            px = base.token_price(st, p)
            usd = 100.0
            a0, a1 = base.amounts(10 ** 9, st.sqrt, lo, hi)
            tot = (a0 / 10 ** p["dec_a"] * (px if p["quote_b"] else 1)) + (a1 / 10 ** p["dec_b"] * (1 if p["quote_b"] else px))
            L = int(10 ** 9 * usd / tot)
            a0, a1 = base.amounts(L, st.sqrt, lo, hi)
            ex = [str(k) for k in v.arrays(st, lo, hi)]
            have = sol.accounts(ex)
            print(f"\n{p['venue']} {sym} px {px:.3f} D {D:,.0f} rango {lo}..{hi} abierto {st.enabled} incentivos {len(st.rewards)} arreglos existentes {len(have)}/{len(set(ex))} estable {st.mint1[:4] if p['quote_b'] else st.mint0[:4]}", flush=True)
            o = rich(st, progs, a0 * 1.1, a1 * 1.1)
            if not o:
                print("  sin wallet de prueba")
                continue
            ixs, sg, mint = v.open_ixs(o, st, progs, lo, hi, L, int(a0 * 1.02) + 2, int(a1 * 1.02) + 2)
            pre = [sol.create_ata_ix(o, o, sol.K(m), sol.K(progs[m])) for m in progs]
            a = defi.dry_run(o, pre + ixs, sg, [v.position_key(mint)])
            print("  abrir:", "OK" if not a["err"] else sol.explain(a), a["units"], flush=True)
            if not a["err"]:
                q = v.position(a["accounts"][str(v.position_key(mint))])
                print("    posición leída:", q["lo"] == lo and q["hi"] == hi and q["liquidity"] == L and q["mint"] == mint and q["pool"] == st.id)
                b = defi.dry_run(o, pre + ixs + v.close_ixs(o, st, progs, mint, lo, hi, L, int(a0 * .98), int(a1 * .98)), sg)
                print("  abrir y cerrar:", "OK" if not b["err"] else sol.explain(b), b["units"], flush=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    a = sys.argv[1:] or ["AAPLx", "GMEx"]
    main([x for x in a if x not in VENUES], next((x for x in a if x in VENUES), None))
