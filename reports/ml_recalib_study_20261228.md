# Recalibración del modelo — 2026-12-28

Pre-registro: `reports/prereg_estrategias_20261228.md` §1A. Cartera de 5 cupos a 1x, promedio de 28 arranques, solo funding y comisiones (sin precio). Lo abierto se valora a hoy; se exigen ≥ 7 d de vida.

## Comparación con el rival (C: receta vigente reentrenada; Q: modelo vigente)

| modelo | tramo | %/mes rival | %/mes | diferencia [IC 95 %] | IC rival | IC | peor 1 % rival | peor 1 % | ops |
|---|---|---|---|---|---|---|---|---|---|
| M2 | C | +0.90 | +0.88 | -0.02 [-0.10; +0.07] | 0.677 | 0.683 | -3.72 | -3.49 | 32 |
| M2 | Q | +2.66 | +2.40 | -0.21 [-0.50; -0.01] | 0.667 | 0.693 | -0.63 | -1.88 | 13 |
| M3 | C | +0.90 | +0.89 | -0.01 [-0.10; +0.08] | 0.677 | 0.681 | -3.72 | -2.85 | 32 |
| M3 | Q | +2.66 | +2.53 | -0.10 [-0.59; +0.27] | 0.667 | 0.689 | -0.63 | -1.84 | 14 |
| M4 | C | +1.22 | +1.19 | -0.03 [-0.20; +0.13] | 0.670 | 0.676 | -4.36 | -6.28 | 34 |
| M4 | Q | +2.66 | +2.60 | -0.04 [-0.82; +0.58] | 0.667 | 0.708 | -0.63 | -1.34 | 13 |

## Mismas entradas Alpha en el motor v2 (D 0,3), Q

| modelo | nocional USD | %/mes vigente | %/mes |
|---|---|---|---|
| M2 | 500 | -0.77 | -0.98 |
| M2 | 1,000 | -1.17 | -1.75 |
| M3 | 500 | -0.77 | +0.22 |
| M3 | 1,000 | -1.17 | +0.06 |
| M4 | 500 | -0.77 | +0.02 |
| M4 | 1,000 | -1.17 | -0.24 |

## Gate

- **M2**: no pasa (C: %/mes no, IC sí, peor 1 % sí; Q: %/mes no, IC sí, peor 1 % no, IC95 > 0 no).
- **M3**: no pasa (C: %/mes no, IC sí, peor 1 % sí; Q: %/mes no, IC sí, peor 1 % no, IC95 > 0 no).
- **M4**: no pasa (C: %/mes no, IC sí, peor 1 % no; Q: %/mes no, IC sí, peor 1 % no, IC95 > 0 no).
- **M1**: no pasa. Filas con score ≥ 70 en la mitad final de Q: 31.1 % hoy, 38.0 % recalibrado (esperado 30 %).
