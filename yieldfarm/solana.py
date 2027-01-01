"""Capa de Solana: lectura de cuentas, armado, simulación, firma y envío de transacciones.

Toda transacción se simula antes de enviarse y se confirma por su firma. La llave solo vive en `Wallet` y nunca se imprime.
"""
import base64
import hashlib
import logging
import struct
import time

from solders.address_lookup_table_account import AddressLookupTableAccount
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

from yieldfarm import sources as so

log = logging.getLogger("bot")

K = Pubkey.from_string
TOKEN, TOKEN22 = K("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"), K("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
ATA, SYSTEM = K("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"), K("11111111111111111111111111111111")
RENT, MEMO = K("SysvarRent111111111111111111111111111111111"), K("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")
SYSVAR_IX = K("Sysvar1nstructions1111111111111111111111111")
USDC, USDT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
MAX_U64 = 2 ** 64 - 1


class ChainError(Exception):
    """Fallo legible para el usuario. `sent` = la transacción pudo llegar a la red."""

    def __init__(self, msg, sent=None):
        super().__init__(msg)
        self.sent = sent


class Wallet:
    def __init__(self, secret: str):
        self._kp = parse_key(secret)
        self.pubkey = self._kp.pubkey()

    def __repr__(self):
        return f"Wallet({self.pubkey})"


def parse_key(secret: str) -> Keypair:
    """Llave en base58 (Phantom, Solflare) o arreglo JSON de 64 números (CLI)."""
    s = (secret or "").strip()
    try:
        if s.startswith("["):
            import json
            return Keypair.from_bytes(bytes(json.loads(s)))
        return Keypair.from_base58_string(s)
    except BaseException:                                # solders lanza PanicException, que no es Exception
        raise ValueError("Llave privada de Solana inválida") from None


def disc(name: str, ns="global") -> bytes:
    return hashlib.sha256(f"{ns}:{name}".encode()).digest()[:8]


def pda(seeds, program) -> Pubkey:
    return Pubkey.find_program_address([bytes(s) for s in seeds], program)[0]


def ata(owner, mint, program=TOKEN) -> Pubkey:
    return pda([owner, program, mint], ATA)


def w(k, signer=False):
    return AccountMeta(k, signer, True)


def r(k, signer=False):
    return AccountMeta(k, signer, False)


def create_ata_ix(payer, owner, mint, program) -> Instruction:
    """Idempotente: no falla si la cuenta ya existe."""
    return Instruction(ATA, b"\x01", [w(payer, True), w(ata(owner, mint, program)), r(owner), r(mint), r(SYSTEM), r(program)])


# ── Lectura ───────────────────────────────────────────────────────
def accounts(keys, commitment="confirmed"):
    """{clave: (dueño, bytes)} de las cuentas que existen. Lanza `ChainError` si el RPC no responde: «no existe» y «no se sabe» son distintos."""
    keys, out = [str(k) for k in keys], {}
    for i in range(0, len(keys), 100):
        v = so.rpc("getMultipleAccounts", [keys[i:i + 100], {"encoding": "base64", "commitment": commitment}])
        if v is None:
            raise ChainError("El RPC de Solana no respondió al leer cuentas")
        for k, a in zip(keys[i:i + 100], v["value"]):
            if a:
                out[k] = (a["owner"], base64.b64decode(a["data"][0]))
    return out


def sol_balance(owner) -> float:
    v = so.rpc("getBalance", [str(owner), {"commitment": "confirmed"}])
    if v is None:
        raise ChainError("El RPC de Solana no respondió al leer el saldo")
    return v["value"] / 1e9


def balances(owner, mints) -> dict:
    """{mint: unidades crudas} de las cuentas asociadas. `mints`: {mint: programa del token}."""
    a = {m: ata(owner, K(m), p) for m, p in mints.items()}
    got = accounts(a.values())
    return {m: struct.unpack_from("<Q", got[str(k)][1], 64)[0] if str(k) in got else 0 for m, k in a.items()}


def mint_info(mints) -> dict:
    """{mint: {program, decimals, paused, hook, fee, frozen_default, multiplier}}; lo necesario para saber si se puede operar."""
    v = so.rpc("getMultipleAccounts", [list(mints), {"encoding": "jsonParsed", "commitment": "confirmed"}])
    if v is None:
        raise ChainError("El RPC de Solana no respondió al leer los tokens")
    out = {}
    for m, a in zip(mints, v["value"]):
        if not a:
            continue
        i = a["data"]["parsed"]["info"]
        e = {x["extension"]: x.get("state") or {} for x in i.get("extensions", [])}
        sc = e.get("scaledUiAmountConfig") or {}
        out[m] = dict(program=a["owner"], decimals=i["decimals"], paused=bool((e.get("pausableConfig") or {}).get("paused")),
                      hook=bool((e.get("transferHook") or {}).get("programId")), fee="transferFeeConfig" in e,
                      frozen=(e.get("defaultAccountState") or {}).get("accountState") == "frozen", multiplier=float(sc.get("multiplier") or 1))
    return out


# ── Transacciones ─────────────────────────────────────────────────
def lookup_tables(keys):
    got, out = accounts(keys) if keys else {}, []
    for k in keys:
        if str(k) in got:
            b = got[str(k)][1][56:]
            out.append(AddressLookupTableAccount(K(str(k)), [Pubkey.from_bytes(b[i:i + 32]) for i in range(0, len(b), 32)]))
    return out


def blockhash():
    v = so.rpc("getLatestBlockhash", [{"commitment": "confirmed"}])
    if v is None:
        raise ChainError("El RPC de Solana no respondió")
    return Hash.from_string(v["value"]["blockhash"]), v["value"]["lastValidBlockHeight"]


def build(payer, ixs, bh, signers=(), units=600_000, price=20_000, tables=()):
    """Transacción sin firmar por el dueño. `price` en microlamports por unidad: con 600.000 unidades y 20.000, 0,000012 SOL."""
    msg = MessageV0.try_compile(payer, [set_compute_unit_limit(units), set_compute_unit_price(price), *ixs], list(tables), bh)
    return msg, list(signers)


def simulate(msg, watch=()):
    """→ dict(err, logs, units, accounts). No exige firmas, así que sirve para comprobar sin llave."""
    n = msg.header.num_required_signatures
    tx = VersionedTransaction.populate(msg, [Signature.default()] * n)
    cfg = {"encoding": "base64", "sigVerify": False, "replaceRecentBlockhash": True, "commitment": "confirmed"}
    if watch:
        cfg["accounts"] = {"encoding": "base64", "addresses": [str(k) for k in watch]}
    v = so.rpc("simulateTransaction", [base64.b64encode(bytes(tx)).decode(), cfg])
    if v is None:
        raise ChainError("El RPC de Solana no respondió a la simulación")
    v = v["value"]
    acc = {}
    for k, a in zip(watch, v.get("accounts") or []):
        acc[str(k)] = base64.b64decode(a["data"][0]) if a else None
    return {"err": v["err"], "logs": v.get("logs") or [], "units": v.get("unitsConsumed") or 0, "accounts": acc}


def explain(sim) -> str:
    bad = [x for x in sim["logs"] if "Error" in x or "failed" in x or "insufficient" in x]
    return (bad[0] if bad else str(sim["err"]))[:220]


def status(sig):
    """'ok' | 'failed' | None (no se ve todavía)."""
    v = so.rpc("getSignatureStatuses", [[sig], {"searchTransactionHistory": True}])
    s = (v or {}).get("value", [None])[0]
    if not s:
        return None
    if s.get("err"):
        return "failed"
    return "ok" if s.get("confirmationStatus") in ("confirmed", "finalized") else None


def send(wallet: Wallet, ixs=None, signers=(), units=600_000, price=20_000, tables=(), raw=None, on_sent=None, timeout=75) -> str:
    """Simula, firma, envía y espera. `raw` = mensaje ya armado (Jupiter). `on_sent(firma)` guarda la firma ANTES de enviar, para poder reconciliar."""
    bh, last = blockhash()
    if raw is None:
        msg, extra = build(wallet.pubkey, ixs, bh, signers, units, price, tables)
    else:
        msg, extra = MessageV0(raw.header, raw.account_keys, bh, raw.instructions, raw.address_table_lookups), []
    sim = simulate(msg)
    if sim["err"]:
        raise ChainError(f"La simulación falló: {explain(sim)}")
    if raw is None:                                       # unidades medidas + 25 %: se paga prioridad solo por lo usado
        msg, extra = build(wallet.pubkey, ixs, bh, signers, min(1_400_000, int(sim["units"] * 1.25) + 10_000), price, tables)
    tx = VersionedTransaction(msg, [wallet._kp, *extra])
    sig, body = str(tx.signatures[0]), base64.b64encode(bytes(tx)).decode()
    if on_sent:
        on_sent(sig)
    t0, seen = time.time(), False
    while time.time() - t0 < timeout:
        seen = so.rpc("sendTransaction", [body, {"encoding": "base64", "skipPreflight": True, "maxRetries": 3}], tries=1) is not None or seen
        for _ in range(3):
            time.sleep(2)
            st = status(sig)
            if st == "ok":
                return sig
            if st == "failed":
                raise ChainError(f"La red rechazó la transacción {sig[:12]}…", sent=sig)
        h = so.rpc("getBlockHeight", [{"commitment": "confirmed"}], tries=1)
        if h and h > last:                                # ya no puede entrar
            break
    st = status(sig)
    if st == "ok":
        return sig
    raise ChainError("La transacción no se confirmó" + ("" if seen else " (el RPC no la aceptó)"), sent=sig if st != "failed" else None)


def wait_final(sig, tries=6):
    """Resultado definitivo de una firma guardada: 'ok', 'failed' o None si nunca entró."""
    for _ in range(tries):
        s = status(sig)
        if s:
            return s
        time.sleep(3)
    return None


def token_changes(sig, owner) -> dict:
    """{mint: cambio en unidades crudas} del dueño según el recibo: la cantidad real, no la cotizada."""
    for _ in range(6):
        t = so.rpc("getTransaction", [sig, {"encoding": "json", "maxSupportedTransactionVersion": 1, "commitment": "confirmed"}], tries=2)
        if t:
            break
        time.sleep(2)
    else:
        raise ChainError("No se pudo leer el recibo de la transacción", sent=sig)
    out, m = {}, t["meta"]
    for sgn, k in ((-1, "preTokenBalances"), (1, "postTokenBalances")):
        for b in m.get(k) or []:
            if b.get("owner") == str(owner):
                out[b["mint"]] = out.get(b["mint"], 0) + sgn * int(b["uiTokenAmount"]["amount"])
    keys = t["transaction"]["message"]["accountKeys"]
    i = keys.index(str(owner)) if str(owner) in keys else 0
    out["SOL"] = m["postBalances"][i] - m["preBalances"][i]
    return out
