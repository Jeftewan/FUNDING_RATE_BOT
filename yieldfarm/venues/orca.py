"""Orca Whirlpools: lectura de pools y posiciones, e instrucciones para abrir, cobrar y cerrar."""
import struct
from decimal import Decimal

from solders.instruction import Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey

from yieldfarm.solana import ATA, MEMO, SYSTEM, TOKEN22, K, ata, disc, pda, r, w
from yieldfarm.venues.base import Q64, PoolState, i32, u64, u128

PROGRAM = K("whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc")
META_AUTH = K("3axbTs2z5GBy6usVbNVoqEgZMng3vZvMnAoX29BFfwhr")
ARRAY = 88
ARRAY_RENT = 0.0025                    # arreglo dinámico vacío, más lo que crece al usar dos ticks


def pool_state(pid, b) -> PoolState:
    pk = lambda o: str(Pubkey.from_bytes(b[o:o + 32]))
    rw = [(pk(269 + 128 * i), pk(301 + 128 * i)) for i in range(3) if any(b[269 + 128 * i:301 + 128 * i])]
    return PoolState(str(pid), "orca", pk(101), pk(181), pk(133), pk(213), struct.unpack_from("<H", b, 41)[0], u128(b, 49), Decimal(u128(b, 65)) / Q64, i32(b, 81),
                     u128(b, 165), u128(b, 245), rw, extra={"fee": struct.unpack_from("<H", b, 45)[0] / 1e6})


def array_start(tick, spacing):
    return tick // (ARRAY * spacing) * (ARRAY * spacing)


def array_key(pool, start):
    return pda([b"tick_array", K(pool), str(start).encode()], PROGRAM)


def arrays(st, lo, hi):
    return [array_key(st.id, array_start(t, st.spacing)) for t in (lo, hi)]


def position_key(mint):
    return pda([b"position", K(mint)], PROGRAM)


def _common(owner, st, progs, mint, lo, hi):
    a = arrays(st, lo, hi)
    m0, m1 = K(st.mint0), K(st.mint1)
    p0, p1 = K(progs[st.mint0]), K(progs[st.mint1])
    return [w(K(st.id)), r(p0), r(p1), r(MEMO), r(owner, True), w(position_key(mint)), r(ata(owner, K(mint), TOKEN22)), r(m0), r(m1), w(ata(owner, m0, p0)), w(ata(owner, m1, p1)),
            w(K(st.vault0)), w(K(st.vault1)), w(a[0]), w(a[1])]


def open_ixs(owner, st, progs, lo, hi, L, max0, max1):
    kp = Keypair()
    m, p = kp.pubkey(), K(st.id)
    ix = []
    for t, k in {array_start(t, st.spacing): k for t, k in zip((lo, hi), arrays(st, lo, hi))}.items():
        ix.append(Instruction(PROGRAM, disc("initialize_dynamic_tick_array") + struct.pack("<i", t) + b"\x01", [r(p), w(owner, True), w(k), r(SYSTEM)]))      # idempotente
    ix.append(Instruction(PROGRAM, disc("open_position_with_token_extensions") + struct.pack("<2i", lo, hi) + b"\x00",
                          [w(owner, True), r(owner), w(position_key(str(m))), w(m, True), w(ata(owner, m, TOKEN22)), r(p), r(TOKEN22), r(SYSTEM), r(ATA), r(META_AUTH)]))
    ix.append(Instruction(PROGRAM, disc("increase_liquidity_v2") + L.to_bytes(16, "little") + struct.pack("<2Q", max0, max1) + b"\x00", _common(owner, st, progs, str(m), lo, hi)))
    return ix, [kp], str(m)


def position(b) -> dict:
    return dict(pool=str(Pubkey.from_bytes(b[8:40])), mint=str(Pubkey.from_bytes(b[40:72])), liquidity=u128(b, 72), lo=i32(b, 88), hi=i32(b, 92), owed0=u64(b, 112), owed1=u64(b, 136))


def _collect(owner, st, progs, mint):
    m0, m1 = K(st.mint0), K(st.mint1)
    p0, p1 = K(progs[st.mint0]), K(progs[st.mint1])
    nft = ata(owner, K(mint), TOKEN22)
    ix = [Instruction(PROGRAM, disc("collect_fees_v2") + b"\x00", [r(K(st.id)), r(owner, True), w(position_key(mint)), r(nft), r(m0), r(m1), w(ata(owner, m0, p0)), w(K(st.vault0)),
                                                                   w(ata(owner, m1, p1)), w(K(st.vault1)), r(p0), r(p1), r(MEMO)])]
    for i, (rm, rv) in enumerate(st.rewards):                # sin cobrar los incentivos el contrato no deja cerrar
        ix.append(Instruction(PROGRAM, disc("collect_reward_v2") + bytes([i]) + b"\x00",
                              [r(K(st.id)), r(owner, True), w(position_key(mint)), r(nft), w(ata(owner, K(rm), K(progs[rm]))), r(K(rm)), w(K(rv)), r(K(progs[rm])), r(MEMO)]))
    return ix


def collect_ixs(owner, st, progs, mint, lo, hi):
    a = arrays(st, lo, hi)
    return [Instruction(PROGRAM, disc("update_fees_and_rewards"), [w(K(st.id)), w(position_key(mint)), r(a[0]), r(a[1])]), *_collect(owner, st, progs, mint)]


def close_ixs(owner, st, progs, mint, lo, hi, L, min0, min1):
    m = K(mint)
    return [Instruction(PROGRAM, disc("decrease_liquidity_v2") + L.to_bytes(16, "little") + struct.pack("<2Q", min0, min1) + b"\x00", _common(owner, st, progs, mint, lo, hi)),
            *_collect(owner, st, progs, mint),
            Instruction(PROGRAM, disc("close_position_with_token_extensions"), [r(owner, True), w(owner), w(position_key(mint)), w(m), w(ata(owner, m, TOKEN22)), r(TOKEN22)])]
