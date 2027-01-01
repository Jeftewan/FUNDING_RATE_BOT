"""Cambios por Jupiter y préstamo del dinero ocioso en Kamino."""
import base64
import logging
import os
import struct

from solders.instruction import Instruction
from solders.message import MessageV0
from solders.transaction import VersionedTransaction

from yieldfarm import sources as so
from yieldfarm.solana import SYSVAR_IX, TOKEN, USDC, ChainError, K, accounts, ata, build, blockhash, create_ata_ix, disc, explain, pda, r, send, simulate, token_changes, w

log = logging.getLogger("bot")
JUP = os.environ.get("JUPITER_URL", "https://lite-api.jup.ag").rstrip("/")


# ── Jupiter ───────────────────────────────────────────────────────
def quote(mint_in, mint_out, amount: int, slippage_bps=50):
    """Cotización o None. `amount` en unidades crudas."""
    q = so.http(f"{JUP}/swap/v1/quote?inputMint={mint_in}&outputMint={mint_out}&amount={int(amount)}&slippageBps={int(slippage_bps)}&restrictIntermediateTokens=true",
                key="jupiter", per_s=0.9, tries=4, timeout=20)
    return q if q and q.get("outAmount") else None


def side_cost(mint, usd=750.0):
    """Costo por lado de comprar y vender `usd` del token (mitad de la ida y vuelta). None = sin ruta."""
    a = quote(USDC, mint, usd * 1e6)
    b = quote(mint, USDC, int(a["outAmount"])) if a else None
    return None if not b else max(0.0, (1 - int(b["outAmount"]) / usd / 1e6) / 2)


def swap_message(pubkey, q):
    """Mensaje de la transacción que arma Jupiter, comprobado: la paga el usuario y solo la firma él."""
    r_ = so.http(f"{JUP}/swap/v1/swap", {"quoteResponse": q, "userPublicKey": str(pubkey), "wrapAndUnwrapSol": True, "dynamicComputeUnitLimit": True,
                                        "prioritizationFeeLamports": {"priorityLevelWithMaxLamports": {"maxLamports": 200_000, "priorityLevel": "high"}}},
                 key="jupiter", per_s=0.9, tries=3, timeout=25)
    if not r_ or not r_.get("swapTransaction"):
        raise ChainError("Jupiter no entregó la transacción del cambio")
    m = VersionedTransaction.from_bytes(base64.b64decode(r_["swapTransaction"])).message
    if not isinstance(m, MessageV0) or m.header.num_required_signatures != 1 or m.account_keys[0] != pubkey:
        raise ChainError("La transacción de Jupiter no tiene la forma esperada")
    return m


def check_swap(msg, owner, mint_in, prog_in, amount, mint_out, prog_out, min_out):
    """Simula y exige: no gastar más de lo pedido, recibir al menos el mínimo, y que las dos cuentas sigan siendo del dueño y sin delegados."""
    a, b = ata(owner, K(mint_in), K(prog_in)), ata(owner, K(mint_out), K(prog_out))
    before = accounts([a, b])
    bal = lambda d: struct.unpack_from("<Q", d, 64)[0] if d else 0
    sim = simulate(msg, [a, b])
    if sim["err"]:
        raise ChainError(f"La simulación del cambio falló: {explain(sim)}")
    i0, o0 = (bal(before[str(k)][1]) if str(k) in before else 0 for k in (a, b))
    ia, oa = sim["accounts"][str(a)], sim["accounts"][str(b)]
    spent, got = i0 - bal(ia), bal(oa) - o0
    if spent > amount or got < min_out:
        raise ChainError(f"El cambio simulado no cuadra: gasta {spent} (máx. {amount}) y entrega {got} (mín. {min_out})")
    for d in (ia, oa):
        if d and (d[32:64] != bytes(owner) or d[72:76] != b"\0\0\0\0" or d[129:133] != b"\0\0\0\0"):
            raise ChainError("El cambio dejaría un permiso sobre la cuenta: se cancela")
    return spent, got


def swap(wallet, mint_in, prog_in, mint_out, prog_out, amount: int, slippage_bps=50, on_sent=None) -> dict:
    """→ dict(sig, spent, got) con las cantidades del recibo."""
    q = quote(mint_in, mint_out, amount, slippage_bps)
    if not q:
        raise ChainError("Jupiter no encontró ruta para el cambio")
    msg = swap_message(wallet.pubkey, q)
    check_swap(msg, wallet.pubkey, mint_in, prog_in, amount, mint_out, prog_out, int(q["otherAmountThreshold"]))
    sig = send(wallet, raw=msg, on_sent=on_sent)
    ch = token_changes(sig, wallet.pubkey)
    return {"sig": sig, "spent": -ch.get(mint_in, 0), "got": ch.get(mint_out, 0), "quoted": int(q["outAmount"])}


# ── Kamino (mercado principal, reserva de USDC) ───────────────────
KLEND = K("KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD")
RESERVE = K("D6q6wuQSrifJKZYpR1M8R4YawnLDtDsMmWM1NbBmgJ59")
MARKET = K("7u3HeHxYDLhnCoErrtycNokbQYbWGzLs6JSDqGAv5PfF")


def reserve():
    """Datos de la reserva que hacen falta para prestar y retirar."""
    got = accounts([RESERVE]).get(str(RESERVE))
    if not got or got[0] != str(KLEND) or len(got[1]) != 8624:
        raise ChainError("La reserva de Kamino no tiene el formato esperado")
    b = got[1]
    from solders.pubkey import Pubkey
    pk = lambda o: Pubkey.from_bytes(b[o:o + 32])
    sf = lambda o: int.from_bytes(b[o:o + 16], "little") / 2 ** 60
    if pk(32) != MARKET or str(pk(128)) != USDC:
        raise ChainError("La reserva de Kamino no es la de USDC del mercado principal")
    avail = struct.unpack_from("<Q", b, 224)[0]
    total = avail + sf(232) - sf(344) - sf(360) - sf(376)
    return dict(supply=pk(160), ctoken=pk(2560), minted=struct.unpack_from("<Q", b, 2592)[0], available=avail, rate=total / max(1, struct.unpack_from("<Q", b, 2592)[0]),
                scope=pk(5112), swb=pk(5160), swb_twap=pk(5192), pyth=pk(5224), status=b[4856])


def _refresh(z):
    null = K("nu11111111111111111111111111111111111111111")
    opt = lambda k: r(KLEND) if k == null or bytes(k) == bytes(32) else r(k)           # opcional ausente = el propio programa
    return Instruction(KLEND, disc("refresh_reserve"), [w(RESERVE), r(MARKET), opt(z["pyth"]), opt(z["swb"]), opt(z["swb_twap"]), opt(z["scope"])])


def kamino_ixs(owner, z, amount: int, deposit: bool):
    """`amount`: USDC crudo al prestar; cTokens crudos al retirar."""
    auth = pda([b"lma", MARKET], KLEND)
    usdc, ct = ata(owner, K(USDC)), ata(owner, z["ctoken"])
    tail = [r(TOKEN), r(TOKEN), r(SYSVAR_IX)]
    data = disc("deposit_reserve_liquidity" if deposit else "redeem_reserve_collateral") + struct.pack("<Q", amount)
    if deposit:
        acc = [r(owner, True), w(RESERVE), r(MARKET), r(auth), r(K(USDC)), w(z["supply"]), w(z["ctoken"]), w(usdc), w(ct), *tail]
    else:
        acc = [r(owner, True), r(MARKET), w(RESERVE), r(auth), r(K(USDC)), w(z["ctoken"]), w(z["supply"]), w(ct), w(usdc), *tail]
    return [create_ata_ix(owner, owner, K(USDC), TOKEN), create_ata_ix(owner, owner, z["ctoken"], TOKEN), _refresh(z), Instruction(KLEND, data, acc)]


def kamino_apy():
    """Tasa anual publicada por Kamino para la reserva de USDC, o None."""
    for x in so.http(f"https://api.kamino.finance/kamino-market/{MARKET}/reserves/metrics", tries=2) or []:
        if x.get("reserve") == str(RESERVE):
            return float(x["supplyApy"])
    return None


def kamino_deposit(wallet, amount: int, on_sent=None) -> str:
    return send(wallet, kamino_ixs(wallet.pubkey, reserve(), amount, True), on_sent=on_sent)


def kamino_withdraw(wallet, amount: int, ctokens: int, on_sent=None) -> str:
    """Retira al menos `amount` USDC crudos, o todo si no alcanza."""
    z = reserve()
    need = min(ctokens, int(amount / z["rate"]) + 2)
    return send(wallet, kamino_ixs(wallet.pubkey, z, need, False), on_sent=on_sent)


def dry_run(owner, ixs, signers=(), watch=()):
    """Simulación sin llave: para comprobar instrucciones contra la red real."""
    bh, _ = blockhash()
    msg, _ = build(owner, ixs, bh, signers)
    return simulate(msg, watch)
