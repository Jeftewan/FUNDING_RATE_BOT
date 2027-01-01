"""Estudio del rango: los niveles no miran el futuro y la prueba distingue rebotes reales de azar."""
import numpy as np
import pytest

from scripts import yield_levels as yl

BARS = 7


def walk(days, seed, level=None):
    """Camino al azar por hora; con `level`, el precio rebota en ±level·σ diaria alrededor del inicio."""
    rng = np.random.default_rng(seed)
    r = rng.normal(0, .01 / BARS ** .5, days * BARS)
    x = np.cumsum(r)
    if level:
        w = level * .01
        x = np.abs((x + w) % (4 * w) - 2 * w) - w               # reflejado entre −w y w
    return 100 * np.exp(x), np.ones(len(x)), np.repeat(np.arange(days), BARS) + 18000


@pytest.mark.parametrize("kind", yl.KINDS)
def test_niveles_sin_mirar_el_futuro(kind):
    c, v, day = walk(200, 3)
    t = 120
    cut = (t + 1) * BARS
    c2, v2 = c.copy(), v.copy()
    c2[cut:], v2[cut:] = c2[cut:] * 3, 50
    out = []
    for a, b in ((c, v), (c2, v2)):
        x = np.log(a)
        D = yl.daily(x, b, day)
        out.append(yl.levels(kind, t, yl.sigma(D[2], t), x, b, D))
    assert len(out[0]) and np.array_equal(*out)


def test_duracion_cuenta_el_primer_cierre_fuera():
    z = np.array([.5, 1.0, -2.0, 3.0])
    P = (np.maximum.accumulate(z), np.maximum.accumulate(-z), 4)
    assert yl.stay(P, 1.5, 2.5) == 3 and yl.stay(P, 5, 2.5) == 4 and yl.stay(P, 5, 9) == 4


def test_azar_no_pasa_y_rebotes_puestos_si():
    azar = {k: yl.verdict({f"A{i}": yl.study(*walk(500, i), k, reps=40) for i in range(6)}) for k in yl.KINDS}
    assert not any(r["pasa"] for r in azar.values())
    assert all(abs(r["ganancia"]) < .06 for r in azar.values())
    r = yl.verdict({f"A{i}": yl.study(*walk(500, i, 3.5), "N3", reps=40) for i in range(6)})
    assert r["ganancia"] > .10 and r["lo"] > 0


def test_rebote():
    def b(z, at):
        return yl.bounce(None, np.array(z), at)
    assert b([.5, 2.0, 1.4], 2.0) is True and b([-.5, -2.0, -2.6], -2.0) is False and b([.5, 1.0], 2.0) is None
