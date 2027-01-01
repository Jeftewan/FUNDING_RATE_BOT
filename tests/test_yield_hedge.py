"""Órdenes de cobertura de Yield en el ejecutor único: id previo, reduceOnly y «no se sabe» distinto de «no existe»."""
import ccxt
import pytest

from exchanges import trade_executor as te


class Cli:
    id = "binanceusdm"

    def __init__(self):
        self.markets, self.orders, self.calls, self.fail, self.size = {"AAPL/USDT:USDT": {}}, {}, [], None, 0.0

    def market(self, s):
        return {"active": True, "contract": True, "contractSize": 1, "limits": {"amount": {"min": .01}, "cost": {"min": 5}}, "precision": {"amount": .01}, "symbol": s, "base": "AAPL"}

    def amount_to_precision(self, s, a):
        return f"{int(a * 100 + 1e-9) / 100:.2f}"

    def price_to_precision(self, s, p):
        return f"{p:.2f}"

    def create_order(self, sym, typ, side, amt, px, params):
        self.calls.append((typ, side, amt, params))
        if self.fail == "antes":
            raise ccxt.NetworkError("caída")
        o = {"id": str(len(self.calls)), "status": "closed", "filled": amt, "average": 200.0, "cost": 200 * (amt or 0), "amount": amt}
        self.orders[o["id"]] = self.orders[params.get("clientOrderId")] = o
        if self.fail == "después":
            raise ccxt.RequestTimeout("sin respuesta")
        return o

    def fapiPrivatePostOrderTest(self, params):
        self.tested = params
        return {}

    def fetch_order(self, oid, sym, params=None):
        if self.fail == "consulta":
            raise ccxt.NetworkError("caída")
        k = (params or {}).get("origClientOrderId") or oid
        if k not in self.orders:
            raise ccxt.OrderNotFound("Order does not exist.")
        return self.orders[k]

    def fetch_positions(self, syms=None):
        if self.fail == "consulta":
            raise ccxt.NetworkError("caída")
        return [{"symbol": "AAPL/USDT:USDT", "side": "short", "contracts": self.size, "contractSize": 1, "liquidationPrice": 300}] if self.size else []


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setattr(te, "order_fills", lambda *a, **k: {"fee_usd": .1})
    monkeypatch.setattr(te, "POLL_INTERVAL", 0)
    monkeypatch.setattr(te.time, "sleep", lambda s: None)
    return Cli()


def test_abre_con_id_previo_y_cierra_reduce_only(cli):
    assert te.hedge_order(cli, "AAPLUSDT", "sell", .629, "yf1-short1") == {"id": "1", "qty": .62, "avg": 200.0, "fee": .1}
    te.hedge_order(cli, "AAPLUSDT", "buy", .62, "yf1-cover0-1")
    (_, s1, _, p1), (_, s2, _, p2) = cli.calls
    assert (s1, s2) == ("sell", "buy") and p1["clientOrderId"] == "yf1-short1" and not p1.get("reduceOnly") and p2["reduceOnly"]


def test_sin_respuesta_encuentra_la_orden_y_no_repite(cli):
    cli.fail = "después"
    assert te.hedge_order(cli, "AAPLUSDT", "sell", .5, "yf1-short1")["qty"] == .5 and len(cli.calls) == 1


def test_no_se_sabe_no_es_no_existe(cli):
    assert te.hedge_find(cli, "AAPLUSDT", "yf9") is None
    assert te.hedge_state(cli, "AAPLUSDT") == {"qty": 0.0, "liq": 0.0}
    cli.fail = "consulta"
    with pytest.raises(ccxt.NetworkError):
        te.hedge_find(cli, "AAPLUSDT", "yf9")
    assert te.hedge_state(cli, "AAPLUSDT") is None


def test_preflight_dice_el_motivo(cli, monkeypatch):
    monkeypatch.setattr(te, "_ensure_one_way_or_abort", lambda *a: None)
    monkeypatch.setattr(te, "_ensure_margin_and_leverage", lambda *a: None)
    monkeypatch.setattr(te, "hedge_free_usdt", lambda c: 100.0)
    f = lambda q=.6: te.hedge_preflight(cli, "AAPLUSDT", 2, q, 200.0)
    assert f() is None and cli.tested["quantity"] == "0.60" and not cli.calls    # la revisión previa jamás crea una orden
    assert "mínimo" in f(.01)
    assert "faltan" in f(5)
    cli.size = 1
    assert "ya hay un short" in f()
    assert "no está en negociación" in te.hedge_preflight(cli, "ZZZUSDT", 1, 1, 1)


def test_la_orden_de_prueba_de_ccxt_va_al_punto_de_prueba():
    """Con `test=True` en futuros, ccxt llama a /order (real). Se comprueba que la ruta explícita existe y es la de prueba."""
    c = ccxt.binanceusdm({"apiKey": "x", "secret": "y"})
    seen = []
    c.fetch = lambda url, *a, **k: seen.append(url) or {}
    c.fapiPrivatePostOrderTest({"symbol": "AAPLUSDT", "side": "SELL", "type": "MARKET", "quantity": "1"})
    assert seen and all("/fapi/v1/order/test" in u for u in seen)
