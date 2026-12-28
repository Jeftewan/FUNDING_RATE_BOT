"""scripts/position_forensics.py: desglose, veredicto y lectura de swaps (sin red ni DB)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import position_forensics as pf  # noqa: E402

TOKEN = "0x0e63b9c287e32a05e6b9ab8ee8df88a2760225a9"


def _pieverse():
    return {"earned": 25.53946315, "fees": 0.564907, "net_earned": 286.21496115, "price_pnl": 261.240405,
            "capital_used": 998.1555, "reason": "auto", "exec_json": {
                "spot_entry": 3.656429317815324, "perp_entry": 3.6601308823529406, "spot_exit": 6.41178,
                "perp_exit": 4.511791176470588, "spot_qty_out": 136.84871680587187, "perp_qty_out": 136.0,
                "exit_ref_mids": {"spot_mid": 4.523582144154016, "perp_mid": 4.52205}}}


def test_pieverse_separa_la_suerte():
    h = _pieverse()
    d = pf.decompose(h)
    assert d["excess"] == pytest.approx(258.40, abs=0.01)
    assert d["price_market"] == pytest.approx(2.84, abs=0.01)
    assert d["net_calc"] == pytest.approx(d["net"], abs=0.001)
    assert d["kind"] == "suerte"
    assert pf.legs_price_pnl(pf.exit_parts(h)) == pytest.approx(h["price_pnl"], abs=0.001)


def test_cierre_normal_y_cola():
    h = _pieverse()
    h["exec_json"].update(spot_exit=4.52)
    h.update(price_pnl=2.35, net_earned=27.32)
    d = pf.decompose(h)
    assert d["kind"] == "normal" and abs(d["excess"]) < 1
    h.update(price_pnl=-203.0)
    assert pf.decompose(h)["kind"] == "cola"


def test_sin_referencia_no_se_supone():
    h = _pieverse()
    h["exec_json"].pop("exit_ref_mids")
    d = pf.decompose(h)
    assert d["excess"] is None and d["price_market"] is None and d["price"] == h["price_pnl"]
    h["price_pnl"] = None
    d = pf.decompose(h)
    assert d["net_calc"] is None and d["kind"] == pf.UNKNOWN
    assert pf.legs_price_pnl([{"exec": {"spot_entry": 1.0}}]) is None


def test_suma_todos_los_tramos():
    """BULLA #68: rebalanceo + dos cierres; exec_json solo trae el último, sin pierna perp."""
    def job(kind, se, sq, pe, pq, ref):
        return {"kind": kind, "status": "done", "result_json": {"exec": {
            "spot_entry": 2.0, "perp_entry": 2.0, "spot_exit": se, "spot_qty_out": sq,
            "perp_exit": pe, "perp_qty_out": pq, "exit_ref_mids": {"spot_mid": ref}}}}
    jobs = [{"kind": "open", "status": "done", "result_json": {}}, job("rebalance", 3.0, 10, 3.1, 10, 3.0),
            {"kind": "close", "status": "failed", "result_json": {}}, job("close", 1.0, 5, None, 0.0, 1.1)]
    h = {"exec_json": jobs[-1]["result_json"]["exec"], "price_pnl": -6.0, "net_earned": -6.0, "capital_used": 100}
    parts = pf.exit_parts(h, jobs)
    assert len(parts) == 2
    assert pf.legs_price_pnl(parts) == pytest.approx(10 - 11 - 5)
    assert pf.leg_total(parts, "spot") == pytest.approx(35) and pf.leg_total(parts, "perp") == pytest.approx(31)
    assert pf.decompose(h, parts)["excess"] == pytest.approx(-0.5)
    h["exec_json"] = {"spot_exit": 9.0, "perp_exit": 9.0}      # liquidada fuera de los jobs
    assert pf.exit_parts(h, jobs)[-1]["job"] is None


def test_veredicto():
    ok, bad = pf.compare("a", 10, 10.01, 0.05), pf.compare("b", 10, 11, 0.05)
    miss = pf.compare("c", 10, None, 0.05)
    assert pf.verdict([ok]) == "REAL"
    assert pf.verdict([ok, miss]) == "REAL en lo verificado; sin verificar: c"
    assert pf.verdict([ok, bad, miss]) == "NO CUADRA: b"


def _log(a0, a1, price):
    word = lambda v: (v % (1 << 256)).to_bytes(32, "big").hex()  # noqa: E731
    return {"topics": [pf.SWAP_TOPICS[0]], "data": "0x" + word(a0) + word(a1) + word(int(price ** 0.5 * 2 ** 96))}


def test_swap_en_ambos_ordenes_del_par():
    compra = pf.swap_of(_log(-1280 * 10 ** 18, 9297 * 10 ** 18, 13.637), TOKEN)
    assert compra["token"] == pytest.approx(-1280) and compra["usdt"] == pytest.approx(9297)
    assert compra["price"] == pytest.approx(13.637, rel=1e-6)
    inv = pf.swap_of(_log(9297 * 10 ** 18, -1280 * 10 ** 18, 1 / 13.637), "0x" + "f" * 40)
    assert inv["token"] == pytest.approx(-1280) and inv["price"] == pytest.approx(13.637, rel=1e-6)
    assert pf.swap_of({"topics": ["0xabc"], "data": "0x"}, TOKEN) is None
