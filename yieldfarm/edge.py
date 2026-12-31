"""Matemática del LP en rango. Sin red ni estado: la usan el estudio, el papel y el bot real.

`D` = densidad: USD de liquidez que cruza el precio por unidad de log-precio. Con esa unidad:
  comisión que cobra una posición = comisiones del pool · D_propia / (D_pool + D_propia)
  costo del movimiento (LVR)      = D · varianza / 2
El cociente (margen) no depende del ancho del rango; el ancho solo decide cuánta densidad da cada dólar.
"""
import math

import numpy as np

SHAPES = ("spot", "curve", "bidask")
_N = 400


def margin(fees, density, var):
    """Comisiones del LP ÷ LVR del mismo periodo. > 1 gana una posición cubierta (antes de costos)."""
    lvr = density * var / 2
    return fees / lvr if lvr > 0 else float("nan")


class Range:
    """Posición de 1 USD en `[P0·e^-w, P0·e^w]`. `x` = ln(P/P0). Cada tramo vende el token a su propio precio."""

    def __init__(self, w: float, shape: str = "spot"):
        if not w > 0:
            raise ValueError("ancho no válido")
        self.w, self.shape = w, shape
        self.u = np.linspace(-w, w, _N + 1)
        mid = (self.u[1:] + self.u[:-1]) / 2
        du = 2 * w / _N
        d = {"spot": np.ones(_N), "curve": 2 * (1 - np.abs(mid) / w), "bidask": 2 * np.abs(mid) / w}[shape]
        tok = np.where(mid > 0, d * np.exp(-mid) * du, 0).sum()     # token al precio inicial = 1
        usd = np.where(mid <= 0, d * du, 0).sum()
        self.d = d / (tok + usd)
        self._usd = np.concatenate([[0], np.cumsum(self.d * du)])
        t = self.d * np.exp(-mid) * du
        self._tok = np.concatenate([np.cumsum(t[::-1])[::-1], [0]])

    def token(self, x: float) -> float:
        """Unidades de token (precio inicial = 1)."""
        return float(np.interp(x, self.u, self._tok))

    def usd(self, x: float) -> float:
        return float(np.interp(x, self.u, self._usd))

    def value(self, x: float) -> float:
        return self.token(x) * math.exp(x) + self.usd(x)

    def density(self, x: float) -> float:
        """USD por unidad de log-precio en `x`; 0 fuera de rango."""
        if abs(x) >= self.w:
            return 0.0
        return float(self.d[min(_N - 1, int((x + self.w) / (2 * self.w) * _N))])
