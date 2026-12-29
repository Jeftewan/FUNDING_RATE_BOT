# Zona favorable en entrada, salida y SL — 20261229

Pre-registro: `prereg_zona_20261229.md`. 125,117 señales (1 de cada 1), 99 tokens. Los mismos datos de la exploración: confirma, no prueba. El motor no calibra la salida y supone que el swap llena al precio exigido.

## Por operación (sin ADL)

| variante | entra % | b0 med | neto | precio | funding | precio ≥ 0 % | salida normal ≥ 0 % | espera p90 h | SL % | precio med SL | p5 | peor 1 % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Actual | 71.23 | 0.11 | 2.45 | 0.21 | 2.26 | 27.83 | 27.86 | 43.48 | 2.27 | -1.70 | -0.31 | -7.13 |
| Entrada | 42.32 | 0.24 | 2.85 | 0.50 | 2.30 | 41.05 | 41.32 | 40.72 | 2.15 | -1.48 | 0.12 | -5.91 |
| Entrada + salida | 42.32 | 0.24 | 3.04 | 0.66 | 2.32 | 85.41 | 86.66 | 98.37 | 2.15 | -1.48 | 0.21 | -5.85 |
| Paquete | 42.32 | 0.24 | 3.04 | 0.67 | 2.32 | 86.05 | 86.66 | 98.37 | 2.11 | 0.06 | 0.28 | -6.01 |
| Paquete sin transferir margen | 42.32 | 0.24 | 2.07 | 0.08 | 1.94 | 83.77 | 92.89 | 16.48 | 27.10 | 0.07 | -1.89 | -22.70 |
| Paquete, sale desde el primer pago ≤ 0 | 42.32 | 0.24 | 2.70 | 0.56 | 2.09 | 88.00 | 88.65 | 65.95 | 1.79 | 0.02 | 0.24 | -5.49 |

## Cartera de 5 cupos (ADL sorteado, p = 0,22, 200 repeticiones)

| variante | C %/mes | Q %/mes | p10 Q | peor 1 % | caída C | caída Q | ops C | ops Q | ADL % ops |
|---|---|---|---|---|---|---|---|---|---|
| Actual | 1.93 | 1.70 | 0.86 | -16.55 | 0.82 | 0.71 | 73.81 | 16.57 | 10.48 |
| Entrada | 2.03 | 1.65 | 0.88 | -18.74 | 0.98 | 0.63 | 71.90 | 17.09 | 9.96 |
| Entrada + salida | 1.86 | 1.61 | 0.96 | -17.59 | 0.88 | 0.64 | 70.80 | 17.07 | 9.69 |
| Paquete | 1.87 | 1.63 | 0.98 | -17.59 | 0.88 | 0.63 | 70.80 | 17.07 | 9.69 |
| Paquete sin transferir margen | 1.76 | 0.91 | -0.40 | -34.07 | 2.08 | 2.69 | 92.58 | 22.48 | 7.37 |
| Paquete, sale desde el primer pago ≤ 0 | 1.58 | 1.68 | 1.04 | -26.45 | 1.94 | 0.76 | 87.25 | 19.86 | 7.09 |
| Actual · sin BULLA | 1.85 | 1.38 | 0.77 | -12.05 | 0.69 | 0.38 | 73.00 | 16.38 | 9.32 |
| Entrada · sin BULLA | 1.91 | 1.32 | 0.79 | -16.93 | 1.06 | 0.37 | 71.74 | 17.04 | 8.83 |
| Entrada + salida · sin BULLA | 1.84 | 1.40 | 0.88 | -16.75 | 1.00 | 0.38 | 71.09 | 16.83 | 8.31 |
| Paquete · sin BULLA | 1.83 | 1.41 | 0.88 | -16.76 | 1.00 | 0.36 | 71.06 | 16.83 | 8.32 |
| Paquete sin transferir margen · sin BULLA | 1.83 | 1.10 | 0.21 | -24.91 | 2.07 | 1.13 | 93.25 | 21.86 | 6.88 |
| Paquete, sale desde el primer pago ≤ 0 · sin BULLA | 1.62 | 1.49 | 1.06 | -23.15 | 1.78 | 0.29 | 85.83 | 19.02 | 6.47 |

## Decisión

- Paquete frente a la regla actual: -0.06 pp/mes antes de octubre, -0.08 después; peor 1 % conjunto -1.04 pp.
- Freno del pre-registro: **no se activa: ZONE_RULES queda en 1 por decisión del usuario**.
