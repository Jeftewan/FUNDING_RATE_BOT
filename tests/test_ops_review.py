"""Fórmulas de scripts/ops_review_report.py: cobertura por USDT igual vs cantidad igual."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from ops_review_report import decompose, hedge_pnl  # noqa: E402


@pytest.mark.parametrize("S0,P0,S1,P1", [(1.0, 1.003, 1.2, 1.2), (1.0, 0.997, 0.7, 0.701), (2.0, 2.01, 2.5, 2.49)])
def test_closed_forms(S0, P0, S1, P1):
    X = 1000.0
    b0, b1 = P0 / S0 - 1, P1 / S1 - 1
    usd = hedge_pnl(X, S0, P0, S1, P1, "usd")
    qty = hedge_pnl(X, S0, P0, S1, P1, "qty")
    assert usd == pytest.approx(X * (S1 / S0) * (b0 - b1) / (1 + b0))
    assert qty == pytest.approx(X * (b0 - (S1 / S0) * b1))
    assert qty - usd == pytest.approx(-X * b0 * (P1 / P0 - 1))


def test_decompose_sums_to_price_pnl():
    qs, qp, S0, P0, S1, P1 = 1000.0, 997.0, 1.0, 1.003, 1.2, 1.205
    e, x, d = decompose(qs, qp, S0, P0, S1, P1)
    assert e + x + d == pytest.approx(qs * (S1 - S0) + qp * (P0 - P1))
    assert decompose(qs, qs, S0, P0, S1, P1)[2] == 0


def test_fetch_chain_sin_pendientes_no_usa_la_red(monkeypatch, capsys):
    import ops_review as o
    monkeypatch.setattr(o, "_load", lambda name: {"windows": {(7, "open"): {}}} if name == "chain" else {})
    monkeypatch.setattr(o, "manual_events", lambda db, b: [(2, 7, "AAA", "open", 0, 1.0, 1.0)])
    monkeypatch.setattr(o, "_rpc", lambda *a: pytest.fail("no debe consultar la red"))
    o.fetch_chain()
    assert "nada pendiente" in capsys.readouterr().out


def test_rpc_cuota_agotada_corta_sin_reintentar(monkeypatch):
    import ops_review as o
    urls = []

    class R:
        def json(self):
            return {"error": {"code": -32005, "message": "You've reached your monthly quota limit"}}
    monkeypatch.setenv("BSC_LOGS_RPC_URL", "https://otro")
    monkeypatch.setattr(o.requests, "post", lambda url, **k: urls.append(url) or R())
    with pytest.raises(RuntimeError, match="BSC_LOGS_RPC_URL"):
        o._rpc("eth_blockNumber", [])
    assert urls == ["https://otro"]
