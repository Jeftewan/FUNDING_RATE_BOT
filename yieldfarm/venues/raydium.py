"""Raydium CLMM: lectura de pools y posiciones, e instrucciones para abrir, cobrar y cerrar."""
import struct
from decimal import Decimal

from solders.instruction import Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey

from yieldfarm.solana import ATA, MEMO, RENT, SYSTEM, TOKEN, TOKEN22, K, ata, disc, pda, r, w
from yieldfarm.venues.base import Q64, PoolState, i32, u64, u128

PROGRAM = K("CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK")
ARRAY = 60                             # ticks inicializables por arreglo
ARRAY_RENT = 0.0722                    # SOL que cuesta crear un arreglo de ticks; no se recupera


def pool_state(pid, b) -> PoolState:
    pk = lambda o: str(Pubkey.from_bytes(b[o:o + 32]))
    rw = []
    for i in range(3):
        o = 397 + 169 * i
        if b[o]:                                            # recompensa inicializada, aunque ya no emita: el contrato exige sus cuentas
            rw.append((pk(o + 57), pk(o + 89)))
    status = b[389]
    return PoolState(str(pid), "raydium", pk(73), pk(105), pk(137), pk(169), struct.unpack_from("<H", b, 235)[0], u128(b, 237), Decimal(u128(b, 253)) / Q64, i32(b, 269),
                     u128(b, 277), u128(b, 293), rw, enabled=status & 0b10011 == 0)      # bits 0, 1 y 4: abrir, retirar y operar


def array_start(tick, spacing):
    return tick // (ARRAY * spacing) * (ARRAY * spacing)


def array_key(pool, start):
    return pda([b"tick_array", K(pool), struct.pack(">i", start)], PROGRAM)


def arrays(st, lo, hi):
    return [array_key(st.id, array_start(t, st.spacing)) for t in (lo, hi)]


def _bitmap(st, lo, hi):
    """La extensión del mapa de ticks solo se pasa si el rango sale del mapa principal (±512 arreglos)."""
    lim = 512 * ARRAY * st.spacing
    out = any(not -lim <= array_start(t, st.spacing) < lim for t in (lo, hi))
    return [w(pda([b"pool_tick_array_bitmap_extension", K(st.id)], PROGRAM))] if out else []


def position_key(mint):
    return pda([b"position", K(mint)], PROGRAM)


def open_ixs(owner, st, progs, lo, hi, L, max0, max1):
    """→ (instrucciones, firmantes, mint de la posición). `progs`: programa de cada token."""
    kp = Keypair()
    m = kp.pubkey()
    p = K(st.id)
    proto = pda([b"position", p, struct.pack(">i", lo), struct.pack(">i", hi)], PROGRAM)
    a = arrays(st, lo, hi)
    m0, m1 = K(st.mint0), K(st.mint1)
    data = disc("open_position_with_token22_nft") + struct.pack("<4i", lo, hi, array_start(lo, st.spacing), array_start(hi, st.spacing)) + L.to_bytes(16, "little") \
        + struct.pack("<2Q", max0, max1) + b"\x00" + b"\x00"                    # sin metadatos; la liquidez manda
    ix = Instruction(PROGRAM, data, [w(owner, True), r(owner), w(m, True), w(ata(owner, m, TOKEN22)), w(p), r(proto), w(a[0]), w(a[1]), w(position_key(str(m))),
                                     w(ata(owner, m0, K(progs[st.mint0]))), w(ata(owner, m1, K(progs[st.mint1]))), w(K(st.vault0)), w(K(st.vault1)), r(RENT), r(SYSTEM),
                                     r(TOKEN), r(ATA), r(TOKEN22), r(m0), r(m1), *_bitmap(st, lo, hi)])
    return [ix], [kp], str(m)


def position(b) -> dict:
    return dict(mint=str(Pubkey.from_bytes(b[9:41])), pool=str(Pubkey.from_bytes(b[41:73])), lo=i32(b, 73), hi=i32(b, 77), liquidity=u128(b, 81), owed0=u64(b, 129), owed1=u64(b, 137))


def _decrease(owner, st, progs, mint, lo, hi, L, min0, min1):
    p, m0, m1 = K(st.id), K(st.mint0), K(st.mint1)
    a = arrays(st, lo, hi)
    proto = pda([b"position", p, struct.pack(">i", lo), struct.pack(">i", hi)], PROGRAM)
    rew = []
    for rm, rv in st.rewards:
        rew += [w(K(rv)), w(ata(owner, K(rm), K(progs[rm]))), r(K(rm))]
    data = disc("decrease_liquidity_v2") + L.to_bytes(16, "little") + struct.pack("<2Q", min0, min1)
    return Instruction(PROGRAM, data, [r(owner, True), r(ata(owner, K(mint), TOKEN22)), w(position_key(mint)), w(p), r(proto), w(K(st.vault0)), w(K(st.vault1)), w(a[0]), w(a[1]),
                                       w(ata(owner, m0, K(progs[st.mint0]))), w(ata(owner, m1, K(progs[st.mint1]))), r(TOKEN), r(TOKEN22), r(MEMO), r(m0), r(m1),
                                       *_bitmap(st, lo, hi), *rew])


def collect_ixs(owner, st, progs, mint, lo, hi):
    return [_decrease(owner, st, progs, mint, lo, hi, 0, 0, 0)]


def close_ixs(owner, st, progs, mint, lo, hi, L, min0, min1):
    """Retira todo con sus comisiones y quema el NFT (recupera el depósito de las cuentas)."""
    m = K(mint)
    return [_decrease(owner, st, progs, mint, lo, hi, L, min0, min1),
            Instruction(PROGRAM, disc("close_position"), [w(owner, True), w(m), w(ata(owner, m, TOKEN22)), w(position_key(mint)), r(SYSTEM), r(TOKEN22)])]
