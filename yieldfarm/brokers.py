"""Ejecución de cada paso de una posición: en papel (precios reales, costos medidos) o real (Solana + Binance).

Los dos exponen las mismas operaciones. Cada una recibe `sent(ref, **datos)`, que guarda el comprobante ANTES de enviar, y devuelve
cantidades reales: {usd, tok, gas…}. `outcome(paso)` dice qué pasó con un comprobante guardado: 'ok', 'no' (nunca entró) o 'wait'.
"""
import logging
import math
import time

from yieldfarm import defi, policy as pol, solana as sol, sources as so
from yieldfarm.venues import VENUES, base

log = logging.getLogger("bot")
UNRESOLVED = 180                       # s: pasado esto, una transacción que no aparece ya no puede entrar


def decimals(m):
    return m["dec_a"] if m["quote_b"] else m["dec_b"]


def split(st, m, lo, hi):
    """(parte del dinero que va en token, liquidez por USD) a los precios de ahora."""
    px, k = base.token_price(st, m), 10 ** 12
    a0, a1 = base.amounts(k, st.sqrt, lo, hi)
    tok, usd = (a0, a1) if m["quote_b"] else (a1, a0)
    vt, vu = tok / 10 ** decimals(m) * px, usd / 1e6
    return vt / (vt + vu), k / (vt + vu)


def holding(st, m, lo, hi, L):
    """(token en unidades enteras, USDC) que hay hoy dentro de una posición."""
    a0, a1 = base.amounts(L, st.sqrt, lo, hi)
    return (a0 / 10 ** m["dec_a"], a1 / 1e6) if m["quote_b"] else (a1 / 10 ** m["dec_b"], a0 / 1e6)


class Paper:
    """Ejecución simulada: el costo del cambio es el medido en Jupiter y las comisiones del LP salen del contador del pool."""
    real = False

    def __init__(self, market, P=None):
        self.m, self.P = market, P or pol.Policy()

    def _swap(self, pos):
        c = (self.m.meta[pos.pool_id].get("swap"))
        return .01 if c is None else c

    def preflight(self, *a):
        return None

    def buy(self, pos, usd, sent):
        px = self.m.view(pos.pool_id)["px"]
        return dict(usd=usd, tok=usd / px * (1 - self._swap(pos)), gas=self.P.gas)

    def sell(self, pos, tok, sent, tries=1):
        px = self.m.view(pos.pool_id)["px"]
        return dict(usd=tok * px * (1 - self._swap(pos)), tok=tok, gas=self.P.gas)

    def perp(self, pos, side, qty, sent, tag):
        pp = self.m.marks[pos.perp][0]
        return dict(qty=qty, avg=pp, fee=qty * pp * self.P.perp_cost)

    def lp(self, pos, tok, usd, w, sent):
        m, st = self.m.meta[pos.pool_id], self.m.pool(pos.pool_id)
        lo, hi = base.ticks(st.sqrt, w, w, st.spacing)
        f, per = split(st, m, lo, hi)
        px = base.token_price(st, m)
        val = min(tok * px / f if f else math.inf, usd / (1 - f) if f < 1 else math.inf)
        return dict(lo=lo, hi=hi, L=str(int(val * per)), nft=None, usd=val * (1 - f), tok=val * f / px, gas=self.P.gas)

    def unlp(self, pos, fees, sent):
        m, st = self.m.meta[pos.pool_id], self.m.pool(pos.pool_id)
        t, u = holding(st, m, pos.tick_lo, pos.tick_hi, int(pos.liquidity))
        return dict(tok=t + fees[0], usd=u + fees[1], gas=self.P.gas)

    def stop(self, pos, price):
        return dict(id=None, price=price)

    def unstop(self, pos):
        return True

    def short(self, pos):
        return {"qty": pos.short_qty or 0, "liq": 0}

    def buyback(self, pos, qty):
        return None

    def funding(self, pos, since):
        r = so.http(f"{so.FAPI}/fapi/v1/fundingRate?symbol={pos.perp}&startTime={int(since * 1000) + 1}&limit=100", tries=2, timeout=10)
        pp = self.m.marks[pos.perp][0]
        return [(f"f{x['fundingTime']}", x["fundingTime"] // 1000, (pos.short_qty or 0) * (float(x.get("markPrice") or 0) or pp) * float(x["fundingRate"])) for x in r or []]


class Real:
    """Wallet dedicada en Solana + short en Binance. Un solo hilo la usa a la vez."""
    real = True

    def __init__(self, market, creds, secret, P=None):
        from exchanges import trade_executor as te
        self.m, self.P, self.te, self.creds = market, P or pol.Policy(), te, creds
        self.w = sol.Wallet(secret)
        self._cli = None

    @property
    def cli(self):
        if self._cli is None:
            self._cli = self.te.hedge_client(self.creds)
        return self._cli

    def sol_px(self):
        return self.m.marks.get("SOLUSDT", (0, 0))[0]

    def _gas(self, ch):
        return -ch.get("SOL", 0) / 1e9 * self.sol_px()

    def _prog(self, pid):
        return self.m.meta[pid]["program"]

    # ── Saldos ────────────────────────────────────────────────────
    def funds(self):
        """{usdc, usdt, lent, ctokens, rate, sol, fut}: todo en unidades enteras. Lanza si la cadena no responde."""
        z = defi.reserve()
        b = sol.balances(self.w.pubkey, {sol.USDC: sol.TOKEN, sol.USDT: sol.TOKEN, str(z["ctoken"]): sol.TOKEN})
        ct = b[str(z["ctoken"])]
        return dict(usdc=b[sol.USDC] / 1e6, usdt=b[sol.USDT] / 1e6, ctokens=ct, rate=z["rate"], lent=ct * z["rate"] / 1e6, sol=sol.sol_balance(self.w.pubkey),
                    fut=self.te.hedge_free_usdt(self.cli), lendable=z["status"] == 0)

    def preflight(self, pid, size, lev, w, funds):
        """Motivo por el que no se puede abrir ahora, o None."""
        m, st = self.m.meta[pid], self.m.pool(pid)
        v = VENUES[m["venue"]]
        if not st or not st.enabled:
            return "el pool no admite operaciones ahora"
        if funds["sol"] < .05:
            return f"falta SOL para comisiones de red (hay {funds['sol']:.3f}, mínimo 0.05)"
        if funds["usdc"] + funds["lent"] < size * 1.01:
            return f"faltan {size * 1.01 - funds['usdc'] - funds['lent']:.0f} USDC en la wallet"
        t = sol.mint_info([m["mint"]])[m["mint"]]
        if t["paused"] or t["fee"] or t["hook"]:
            return "el emisor tiene el token pausado o restringido"
        lo, hi = base.ticks(st.sqrt, w, w, st.spacing)
        keys = {str(k) for k in v.arrays(st, lo, hi)}
        miss = len(keys - set(sol.accounts(keys)))
        if miss * v.ARRAY_RENT * self.sol_px() > .002 * size:
            return "habría que pagar la creación de tramos del pool"
        c = defi.side_cost(m["mint"], size / 2)
        if c is None or c > self.P.max_swap:
            return "el cambio cuesta demasiado en este momento" if c is not None else "sin ruta de cambio en Jupiter"
        x = self.m.view(pid)
        return self.te.hedge_preflight(self.cli, m["perp"], lev, size / 2 / x["pp"], x["pp"])

    def idle(self, f, lend):
        """USDT → USDC y lo ocioso a Kamino. Devuelve si movió algo."""
        moved = False
        if f["usdt"] > 5:
            f["usdc"] += defi.swap(self.w, sol.USDT, str(sol.TOKEN), sol.USDC, str(sol.TOKEN), int(f["usdt"] * 1e6), 10)["got"] / 1e6
            moved = True
        if lend and f["lendable"] and f["usdc"] > 20:
            defi.kamino_deposit(self.w, int((f["usdc"] - 1) * 1e6))
            moved = True
        return moved

    # ── Comprobantes ──────────────────────────────────────────────
    def outcome(self, pos, s):
        if s.get("perp"):
            try:
                return "ok" if self.te.hedge_find(self.cli, pos.perp, s["ref"]) else "no"
            except Exception as e:
                log.warning(f"yield orden {s['ref']}: {e}")
                return "wait"
        st = sol.status(s["ref"])
        if st in ("ok", "failed"):
            return "ok" if st == "ok" else "no"
        return "no" if st is None and time.time() - s["at"] > UNRESOLVED else "wait"

    def read(self, pos, s):
        """Resultado de un paso que ya entró, a partir de su comprobante."""
        if s.get("perp"):
            return self.te.hedge_find(self.cli, pos.perp, s["ref"])
        ch = sol.token_changes(s["ref"], self.w.pubkey)
        m = self.m.meta[pos.pool_id]
        t, u = ch.get(m["mint"], 0) / 10 ** decimals(m), ch.get(sol.USDC, 0) / 1e6
        return dict({k: s[k] for k in ("lo", "hi", "L", "nft") if k in s}, tok=abs(t), usd=abs(u), gas=self._gas(ch))

    # ── Operaciones ───────────────────────────────────────────────
    def withdraw(self, pos, usd, sent):
        f = self.funds()
        if f["usdc"] >= usd:
            return dict(usd=0, tok=0, gas=0)
        defi.kamino_withdraw(self.w, int((usd - f["usdc"]) * 1e6) + 1, f["ctokens"], on_sent=sent)

    def buy(self, pos, usd, sent):
        defi.swap(self.w, sol.USDC, str(sol.TOKEN), self.m.meta[pos.pool_id]["mint"], self._prog(pos.pool_id), int(usd * 1e6), 50, on_sent=sent)

    def sell(self, pos, tok, sent, tries=1):
        m = self.m.meta[pos.pool_id]
        have = sol.balances(self.w.pubkey, {m["mint"]: sol.K(m["program"])})[m["mint"]]
        raw = min(have, math.ceil(tok * 10 ** decimals(m)))
        if raw <= 0:
            return dict(usd=0, tok=tok, gas=0)
        defi.swap(self.w, m["mint"], m["program"], sol.USDC, str(sol.TOKEN), raw, min(300, 50 * 2 ** (tries - 1)), on_sent=sent)

    def perp(self, pos, side, qty, sent, tag):
        coid = f"yf{pos.id}-{tag}"[:36]
        sent(coid, perp=True)
        return self.te.hedge_order(self.cli, pos.perp, side, qty, coid)

    def _state(self, pid):
        """Estado del pool leído en este momento, no el del último ciclo."""
        a = sol.accounts([pid])
        if pid not in a:
            raise sol.ChainError("No se pudo leer el pool")
        return VENUES[self.m.meta[pid]["venue"]].pool_state(pid, a[pid][1])

    def _progs(self, st, m):
        ms = [x for x, _ in st.rewards if x not in (m["mint"], sol.USDC)]
        out = {m["mint"]: m["program"], sol.USDC: str(sol.TOKEN)}
        return {**out, **{k: i["program"] for k, i in (sol.mint_info(ms) if ms else {}).items()}}

    def _atas(self, progs):
        return [sol.create_ata_ix(self.w.pubkey, self.w.pubkey, sol.K(k), sol.K(p)) for k, p in progs.items()]

    def lp(self, pos, tok, usd, w, sent):
        m, st = self.m.meta[pos.pool_id], self._state(pos.pool_id)
        lo, hi = base.ticks(st.sqrt, w, w, st.spacing)
        t, u = int(tok * 10 ** decimals(m)), int(usd * 1e6)
        a0, a1 = (t, u) if m["quote_b"] else (u, t)
        L = base.liquidity_for(a0 * .997, a1 * .997, st.sqrt, lo, hi)      # holgura para que un tick de precio no la haga fallar
        progs = self._progs(st, m)
        ixs, signers, nft = VENUES[m["venue"]].open_ixs(self.w.pubkey, st, progs, lo, hi, L, a0, a1)
        sol.send(self.w, self._atas(progs) + ixs, signers, on_sent=lambda sig: sent(sig, lo=lo, hi=hi, L=str(L), nft=nft))

    def unlp(self, pos, fees, sent):
        m, v = self.m.meta[pos.pool_id], VENUES[self.m.meta[pos.pool_id]["venue"]]
        st, key = self._state(pos.pool_id), str(v.position_key(pos.nft))
        a = sol.accounts([key])
        if key not in a:
            raise sol.ChainError("La posición ya no existe en la red: revisar la wallet")
        q = v.position(a[key][1])
        a0, a1 = base.amounts(q["liquidity"], st.sqrt, q["lo"], q["hi"])
        progs = self._progs(st, m)
        # tolerancia en precio, no en cantidad: el reparto entre monedas cambia al moverse, pero el valor total no
        lo_s, hi_s = st.sqrt * sol_dec(.995), st.sqrt * sol_dec(1.005)
        m0 = base.amounts(q["liquidity"], hi_s, q["lo"], q["hi"])[0]
        m1 = base.amounts(q["liquidity"], lo_s, q["lo"], q["hi"])[1]
        ixs = v.close_ixs(self.w.pubkey, st, progs, pos.nft, q["lo"], q["hi"], q["liquidity"], int(min(a0, m0)), int(min(a1, m1)))
        sol.send(self.w, self._atas(progs) + ixs, on_sent=sent)

    def stop(self, pos, price):
        if not self.unstop(pos):
            raise sol.ChainError("no se pudieron revisar los stops anteriores")
        return self.te.hedge_stop(self.cli, pos.perp, price, f"yf{pos.id}-stop{int(time.time()) % 10 ** 6}")

    def unstop(self, pos):
        return self.te.hedge_stop_clear(self.cli, pos.perp)

    def short(self, pos):
        return self.te.hedge_state(self.cli, pos.perp)

    def buyback(self, pos, qty):
        b = self.te.hedge_buyback(self.cli, pos.perp, qty, pos.opened_at * 1000)
        return b and dict(qty=qty, avg=b["avg"], fee=b["fee_usd"])

    def funding(self, pos, since):
        from exchanges.binance_account import BinanceAccount
        return [(r["id"], r["ts"] // 1000, r["amount"]) for r in BinanceAccount(self.creds).funding_income(pos.perp[:-4], int(since * 1000) + 1)]


def sol_dec(x):
    from decimal import Decimal
    return Decimal(str(x))
