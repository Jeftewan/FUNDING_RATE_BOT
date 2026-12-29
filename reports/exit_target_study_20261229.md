# Salida favorable según la entrada — 20261229

Pre-registro: `prereg_salida_favorable_20261229.md`. 89,119 operaciones, 99 tokens, 2025-10-08 a 2026-12-26.

## 1. Calibración de la salida

- Error absoluto mediano 0.113 pp (límite 0,10); sesgo +0.026 pp; suavización 1 min.
- Llegada en la primera ventana de 48 h: real 75% (8 posiciones, IC 41%–93%), motor 88%.
- Disparo → llenado: real -0.21 pp, motor -0.42; costo extra de venta 0.00 pp.
- **No calibra: el resultado es indicativo.**

## 2. Por operación (sin ADL)

| variante | neto | precio | precio med | funding | salidas ≥ 0 % | SL % | ADL posible % | espera med h | espera p90 h | p5 | llenado |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 actual | 2.43 | -0.05 | -0.26 | 2.29 | 26.44 | 2.27 | 31.43 | 3.97 | 50.67 | -0.32 | 0.71 |
| T1 cada tramo de venta | 2.49 | -0.00 | -0.22 | 2.31 | 29.93 | 2.28 | 31.52 | 8.43 | 109.63 | -0.28 | 0.71 |
| S1 precio ≥ 0 sin plazo | 2.77 | 0.06 | -0.13 | 2.54 | 37.20 | 2.49 | 34.54 | 13.67 | 720.12 | -0.11 | 0.71 |
| S2 objetivo con freno | 2.43 | -0.03 | -0.23 | 2.28 | 29.08 | 2.27 | 31.34 | 1.78 | 23.70 | -0.28 | 0.71 |
| S3 S2 desde el primer pago ≤ 0 | 2.18 | 0.01 | -0.18 | 2.11 | 32.78 | 1.88 | 28.04 | 1.25 | 20.98 | -0.16 | 0.71 |
| N1 cada tramo de compra | 2.39 | 0.02 | -0.21 | 2.19 | 28.36 | 2.27 | 31.43 | 3.97 | 50.67 | -0.17 | 0.67 |

## 3. Gate frente a S0

| variante | Δ op | IC | trim. | Δ C | Δ Q | Δp5 | espera añadida d | falla | pasa |
|---|---|---|---|---|---|---|---|---|---|
| T1 cada tramo de venta | 0.059 | [+0.055, +0.064] | 6/6 | -0.172 | -0.176 | 0.044 | 0.019 | cartera C, cartera Q, peor 1 % | no |
| S1 precio ≥ 0 sin plazo | 0.337 | [+0.313, +0.361] | 6/6 | -0.156 | -0.003 | 0.216 | 0.065 | cartera C, cartera Q, peor 1 %, SL+ADL | no |
| S2 objetivo con freno | -0.000 | [-0.009, +0.008] | 4/6 | 0.019 | -0.072 | 0.040 | -0.006 | Δ op > 0 (IC), trimestres ≥ 80 %, cartera Q, +15 pp favorables | no |
| S3 S2 desde el primer pago ≤ 0 | -0.255 | [-0.331, -0.184] | 0/6 | 0.223 | -0.176 | 0.161 | -0.100 | Δ op > 0 (IC), trimestres ≥ 80 %, cartera Q, +15 pp favorables | no |
| N1 cada tramo de compra | -0.042 | [-0.055, -0.030] | 0/6 | -0.120 | -0.013 | 0.150 | 0.000 | Δ op > 0 (IC), trimestres ≥ 80 %, cartera C, cartera Q | no |

## 4. Cartera de 5 cupos (ADL sorteado, 200 repeticiones)

| variante | C %/mes | Q %/mes | p10 Q | peor 1 % | caída C | caída Q | ops C | ops Q | ADL % ops |
|---|---|---|---|---|---|---|---|---|---|
| S0 actual | 1.86 | 1.67 | 0.86 | -12.39 | 0.55 | 0.67 | 73.16 | 16.50 | 10.80 |
| T1 cada tramo de venta | 1.69 | 1.49 | 0.84 | -16.57 | 0.80 | 0.73 | 73.50 | 16.34 | 10.41 |
| S1 precio ≥ 0 sin plazo | 1.70 | 1.67 | 0.90 | -18.16 | 0.80 | 0.62 | 60.98 | 13.71 | 10.85 |
| S2 objetivo con freno | 1.88 | 1.60 | 0.88 | -11.64 | 0.46 | 0.67 | 73.75 | 16.77 | 10.04 |
| S3 S2 desde el primer pago ≤ 0 | 2.08 | 1.49 | 0.98 | -10.75 | 0.44 | 0.68 | 85.37 | 18.73 | 8.06 |
| N1 cada tramo de compra | 1.74 | 1.66 | 0.91 | -12.11 | 0.56 | 0.60 | 73.19 | 16.48 | 10.79 |
| S0 actual · sin BULLA | 1.84 | 1.36 | 0.77 | -11.49 | 0.66 | 0.38 | 72.58 | 16.38 | 9.23 |
| T1 cada tramo de venta · sin BULLA | 1.71 | 1.30 | 0.73 | -10.07 | 0.53 | 0.40 | 72.15 | 16.37 | 9.48 |
| S1 precio ≥ 0 sin plazo · sin BULLA | 1.89 | 1.26 | 0.96 | -12.25 | 0.61 | 0.33 | 62.49 | 13.77 | 9.44 |
| S2 objetivo con freno · sin BULLA | 1.93 | 1.38 | 0.89 | -9.89 | 0.52 | 0.38 | 71.59 | 16.58 | 9.49 |
| S3 S2 desde el primer pago ≤ 0 · sin BULLA | 1.70 | 1.31 | 1.03 | -8.74 | 0.48 | 0.30 | 82.01 | 18.05 | 7.10 |
| N1 cada tramo de compra · sin BULLA | 1.79 | 1.33 | 0.91 | -10.50 | 0.58 | 0.35 | 72.55 | 16.38 | 9.22 |

## 5. Dónde gana y dónde pierde

| variante | corte | n | neto S0 | Δ neto | Δ precio | Δ funding |
|---|---|---|---|---|---|---|
| T1 cada tramo de venta | b0 (-99.0, 0.0] | 28033 | 1.76 | 0.06 | 0.04 | 0.02 |
| T1 cada tramo de venta | b0 (0.0, 0.25] | 36324 | 2.28 | 0.05 | 0.04 | 0.02 |
| T1 cada tramo de venta | b0 (0.25, 0.5] | 17213 | 2.95 | 0.06 | 0.04 | 0.02 |
| T1 cada tramo de venta | b0 (0.5, 99.0] | 7549 | 4.44 | 0.09 | 0.07 | 0.02 |
| T1 cada tramo de venta | r (0.0, 0.7] | 17807 | 2.85 | 0.04 | 0.03 | 0.01 |
| T1 cada tramo de venta | r (0.7, 0.95] | 26035 | 1.98 | 0.06 | 0.04 | 0.02 |
| T1 cada tramo de venta | r (0.95, 1.05] | 11122 | 1.93 | 0.08 | 0.05 | 0.02 |
| T1 cada tramo de venta | r (1.05, 1.4] | 18893 | 2.61 | 0.07 | 0.05 | 0.02 |
| T1 cada tramo de venta | r (1.4, 99.0] | 15262 | 2.85 | 0.05 | 0.03 | 0.02 |
| S1 precio ≥ 0 sin plazo | b0 (-99.0, 0.0] | 28033 | 1.76 | 0.59 | 0.17 | 0.42 |
| S1 precio ≥ 0 sin plazo | b0 (0.0, 0.25] | 36324 | 2.28 | 0.27 | 0.08 | 0.20 |
| S1 precio ≥ 0 sin plazo | b0 (0.25, 0.5] | 17213 | 2.95 | 0.18 | 0.06 | 0.12 |
| S1 precio ≥ 0 sin plazo | b0 (0.5, 99.0] | 7549 | 4.44 | 0.07 | 0.01 | 0.06 |
| S1 precio ≥ 0 sin plazo | r (0.0, 0.7] | 17807 | 2.85 | 0.14 | 0.04 | 0.10 |
| S1 precio ≥ 0 sin plazo | r (0.7, 0.95] | 26035 | 1.98 | 0.23 | 0.07 | 0.16 |
| S1 precio ≥ 0 sin plazo | r (0.95, 1.05] | 11122 | 1.93 | 0.26 | 0.08 | 0.19 |
| S1 precio ≥ 0 sin plazo | r (1.05, 1.4] | 18893 | 2.61 | 0.38 | 0.12 | 0.26 |
| S1 precio ≥ 0 sin plazo | r (1.4, 99.0] | 15262 | 2.85 | 0.75 | 0.19 | 0.57 |
| S2 objetivo con freno | b0 (-99.0, 0.0] | 28033 | 1.76 | 0.04 | 0.04 | 0.00 |
| S2 objetivo con freno | b0 (0.0, 0.25] | 36324 | 2.28 | -0.01 | 0.01 | -0.02 |
| S2 objetivo con freno | b0 (0.25, 0.5] | 17213 | 2.95 | -0.02 | 0.01 | -0.03 |
| S2 objetivo con freno | b0 (0.5, 99.0] | 7549 | 4.44 | -0.06 | -0.03 | -0.03 |
| S2 objetivo con freno | r (0.0, 0.7] | 17807 | 2.85 | -0.01 | -0.00 | -0.01 |
| S2 objetivo con freno | r (0.7, 0.95] | 26035 | 1.98 | 0.00 | 0.02 | -0.01 |
| S2 objetivo con freno | r (0.95, 1.05] | 11122 | 1.93 | 0.01 | 0.03 | -0.01 |
| S2 objetivo con freno | r (1.05, 1.4] | 18893 | 2.61 | 0.02 | 0.03 | -0.02 |
| S2 objetivo con freno | r (1.4, 99.0] | 15262 | 2.85 | -0.02 | 0.01 | -0.03 |
| S3 S2 desde el primer pago ≤ 0 | b0 (-99.0, 0.0] | 28033 | 1.76 | -0.14 | -0.04 | -0.10 |
| S3 S2 desde el primer pago ≤ 0 | b0 (0.0, 0.25] | 36324 | 2.28 | -0.24 | -0.07 | -0.18 |
| S3 S2 desde el primer pago ≤ 0 | b0 (0.25, 0.5] | 17213 | 2.95 | -0.33 | -0.13 | -0.20 |
| S3 S2 desde el primer pago ≤ 0 | b0 (0.5, 99.0] | 7549 | 4.44 | -0.57 | -0.23 | -0.34 |
| S3 S2 desde el primer pago ≤ 0 | r (0.0, 0.7] | 17807 | 2.85 | -0.15 | 0.01 | -0.16 |
| S3 S2 desde el primer pago ≤ 0 | r (0.7, 0.95] | 26035 | 1.98 | -0.11 | 0.03 | -0.14 |
| S3 S2 desde el primer pago ≤ 0 | r (0.95, 1.05] | 11122 | 1.93 | -0.09 | 0.05 | -0.14 |
| S3 S2 desde el primer pago ≤ 0 | r (1.05, 1.4] | 18893 | 2.61 | -0.32 | -0.14 | -0.18 |
| S3 S2 desde el primer pago ≤ 0 | r (1.4, 99.0] | 15262 | 2.85 | -0.67 | -0.41 | -0.27 |
| N1 cada tramo de compra | b0 (-99.0, 0.0] | 28033 | 1.76 | 0.01 | 0.21 | -0.20 |
| N1 cada tramo de compra | b0 (0.0, 0.25] | 36324 | 2.28 | -0.03 | 0.02 | -0.05 |
| N1 cada tramo de compra | b0 (0.25, 0.5] | 17213 | 2.95 | -0.07 | -0.00 | -0.06 |
| N1 cada tramo de compra | b0 (0.5, 99.0] | 7549 | 4.44 | -0.22 | -0.09 | -0.13 |
| N1 cada tramo de compra | r (0.0, 0.7] | 17807 | 2.85 | -0.03 | 0.03 | -0.06 |
| N1 cada tramo de compra | r (0.7, 0.95] | 26035 | 1.98 | -0.05 | 0.05 | -0.10 |
| N1 cada tramo de compra | r (0.95, 1.05] | 11122 | 1.93 | -0.05 | 0.07 | -0.12 |
| N1 cada tramo de compra | r (1.05, 1.4] | 18893 | 2.61 | -0.06 | 0.07 | -0.13 |
| N1 cada tramo de compra | r (1.4, 99.0] | 15262 | 2.85 | -0.02 | 0.11 | -0.13 |

## 6. Cierres reales con espera (una venta por posición)

Resultado de precio en % del nocional; h = horas desde que se pidió el cierre. Velas 1m a los precios de entrada reales.

| token | b0 % | real % | real h | S1 % | S1 h | S2 % | S2 h |
|---|---|---|---|---|---|---|---|
| CLO | -0.25 | -0.38 | 14.71 | -0.37 | 109.42 | -0.47 | 0.97 |
| JCT | -0.35 | -0.42 | 39.16 | -0.53 | 176.87 | -0.42 | 0.02 |
| 4 | -0.19 | — | — | -0.52 | 72.28 | -0.78 | 9.57 |
| TRADOOR | 0.12 | -0.19 | 0.96 | 0.02 | 0.25 | 0.02 | 0.25 |
| FIGHT | 0.24 | 0.27 | 1.58 | -0.12 | 0.07 | -0.12 | 0.07 |
| LIGHT | 0.14 | -0.21 | 17.34 | 0.02 | 0.95 | 0.06 | 3.82 |
| VELVET | -0.14 | -0.26 | 244.36 | -0.28 | 273.92 | -0.70 | 1.12 |
| FIGHT | 0.05 | 0.03 | 33.78 | -0.04 | 0.02 | -0.04 | 0.02 |

## 7. Sensibilidad exploratoria (posterior al resultado, no decide)

Una de cada 6 entradas, sin ADL. ¿El resultado depende de que el motor dispare con prints sueltos? No.

| suavización | variante | disparo → llenado | salidas ≥ 0 % | precio | neto | Δ op | días | neto por 30 d de cupo |
|---|---|---|---|---|---|---|---|---|
| 1 min | S0 actual | -0.422 | 26.3 | -0.019 | 2.454 | — | 28.1 | 2.616 |
| 1 min | T1 cada tramo | -0.360 | 29.9 | 0.022 | 2.512 | +0.058 | 28.6 | 2.631 |
| 1 min | S1 precio ≥ 0 | -0.294 | 37.0 | 0.085 | 2.788 | +0.334 | 34.2 | 2.447 |
| 1 min | S2 con freno | -0.172 | 29.0 | 0.003 | 2.459 | +0.005 | 28.1 | 2.625 |
| 5 min | S0 actual | -0.369 | 27.3 | -0.008 | 2.487 | — | 28.4 | 2.626 |
| 5 min | T1 cada tramo | -0.304 | 30.9 | 0.034 | 2.551 | +0.063 | 29.0 | 2.639 |
| 5 min | S1 precio ≥ 0 | -0.207 | 39.9 | 0.113 | 2.902 | +0.415 | 35.5 | 2.455 |
| 5 min | S2 con freno | -0.129 | 28.4 | 0.008 | 2.452 | -0.035 | 27.9 | 2.633 |

## 8. Conclusión

- **Ninguna variante pasa el gate** y el motor no calibra (0,113 pp frente a 0,10). No se activa ninguna regla automática.
- Exigir precio ≥ 0 sin plazo (S1) mejora cada operación (+0,34 pp), pero 3/4 de la mejora es funding de quedarse más días, no precio
  (+0,11). Ocupa el cupo 6 días más y rinde menos por cupo; en cartera no gana ni en C ni en Q.
- El objetivo con tope y freno (S2) equivale a la regla actual (Δ 0,00). Salir desde el primer pago ≤ 0 (S3) pierde 0,26 pp: corta
  posiciones que vuelven a cobrar.
- Tramo a tramo (T1) gana 0,06 pp por operación en 6/6 trimestres, pero su cartera queda por debajo; por cupo la diferencia es ~0,02.
- **La entrada pesa más que la salida**: neto por operación de 1,76 % con b0 ≤ 0, 2,28 con 0–0,25, 2,95 con 0,25–0,5 y 4,44 con > 0,5.
  No es una regla nueva: umbrales de entrada de 0,5–0,75 ya se descartaron porque se pierden entradas.
