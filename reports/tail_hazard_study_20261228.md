# Riesgo de cola en Alpha — 20261228

Pre-registro: `reports/prereg_estrategias_20261228.md` §1B.

Panel: 447,696 días-perp, 665 perps, 3.45 % con caída ≥ 30 % en 4 h en los 7 d siguientes. Operaciones del motor (D 0,3): 178,950, 96 tokens, entradas 2025-10-08 → 2026-12-26.

## 1. ¿Qué anticipa la cola? (AUC; 0,5 = azar)
Eventos: 6028 días-perp en 2026, 1463 en Q; token-semanas con pérdida del motor en Q: 67 de 849.

| factor | caída, 2026 | caída, Q | pérdida motor, C | pérdida motor, Q |
|---|---|---|---|---|
| P | 0.80 | 0.80 | 0.67 | 0.79 |
| daily | 0.69 | 0.72 | 0.59 | 0.69 |
| rng24 | 0.75 | 0.71 | 0.68 | 0.79 |
| vol7 | 0.74 | 0.69 | 0.65 | 0.76 |
| abs7 | 0.69 | 0.66 | 0.65 | 0.80 |
| lvol | 0.65 | 0.63 | 0.63 | 0.76 |
| pre7 | 0.59 | 0.61 | 0.58 | 0.68 |
| lage | 0.30 | 0.28 | 0.49 | 0.62 |

Logística 0.801 frente a `rng24` 0.754 → se usa **P**.

## 2a. Neto del motor por percentil de riesgo — C
| tramo | n | neto | p1 | perdida | adl |
|---|---|---|---|---|---|
| 0–25 | 14042 | 2.26 | -12.46 | 4.76 | 15.52 |
| 25–50 | 17786 | 1.92 | -16.75 | 3.91 | 12.17 |
| 50–75 | 19564 | 2.04 | -12.78 | 3.28 | 14.46 |
| 75–90 | 11755 | 2.01 | -10.83 | 3.73 | 18.61 |
| 90–97 | 5272 | 1.40 | -12.18 | 4.70 | 25.55 |
| 97–100 | 2006 | 0.94 | -14.93 | 7.08 | 44.17 |

## 2b. Neto del motor por percentil de riesgo — Q
| tramo | n | neto | p1 | perdida | adl |
|---|---|---|---|---|---|
| 0–25 | 7833 | 1.86 | -4.53 | 1.11 | 14.03 |
| 25–50 | 4090 | 2.00 | -3.10 | 0.78 | 20.29 |
| 50–75 | 2312 | 1.88 | -3.89 | 0.95 | 16.87 |
| 75–90 | 1370 | 1.53 | -6.13 | 3.21 | 23.14 |
| 90–97 | 853 | -0.60 | -56.14 | 9.14 | 38.22 |
| 97–100 | 620 | 3.95 | -38.62 | 12.90 | 49.19 |

## 3. Cartera de 5,000 USD (%/mes sobre el capital, 5 cupos, 1x)
| variante | C | Q | C estrés | Q estrés | peor 1 % estrés | caída C | caída Q | ops Q | trim ≥ base | gate a/b/c/d | pasa |
|---|---|---|---|---|---|---|---|---|---|---|---|
| base | 2.16 | -0.84 | 1.59 | -4.93 | -98.42 | 4.97 | 20.22 | 29.64 | 5/5 | ✓✓✗✓ | — |
| H1 castigo | 1.85 | -0.97 | 1.82 | -0.97 | -44.05 | 0.54 | 4.12 | 12.79 | 4/5 | ✓✗✓✓ | no |
| H2 bloquear | 2.44 | -1.10 | 2.16 | -3.50 | -102.80 | 3.03 | 12.03 | 20.64 | 4/5 | ✓✗✗✓ | no |
| H3 medio tamaño | 2.09 | -1.11 | 1.60 | -4.47 | -98.42 | 4.69 | 16.29 | 29.64 | 3/5 | ✓✗✗✗ | no |
| H4 salida | 1.98 | 0.52 | 1.42 | -2.88 | -82.60 | 4.41 | 18.50 | 42.68 | 2/5 | ✗✗✗✗ | no |

## 3. Cartera de 10,000 USD (%/mes sobre el capital, 5 cupos, 1x)
| variante | C | Q | C estrés | Q estrés | peor 1 % estrés | caída C | caída Q | ops Q | trim ≥ base | gate a/b/c/d | pasa |
|---|---|---|---|---|---|---|---|---|---|---|---|
| base | 2.03 | -1.13 | 1.45 | -5.36 | -98.65 | 4.83 | 20.99 | 29.61 | 5/5 | ✓✓✗✓ | — |
| H1 castigo | 1.86 | -1.02 | 1.85 | -1.02 | -44.32 | 0.25 | 4.15 | 12.79 | 4/5 | ✓✗✓✓ | no |
| H2 bloquear | 2.26 | -1.04 | 1.95 | -3.43 | -104.33 | 3.65 | 11.86 | 20.32 | 4/5 | ✓✓✗✓ | no |
| H3 medio tamaño | 2.05 | -1.28 | 1.61 | -4.73 | -98.65 | 4.27 | 16.77 | 29.61 | 3/5 | ✓✗✗✗ | no |
| H4 salida | 1.78 | 0.47 | 1.24 | -2.88 | -87.47 | 4.85 | 18.37 | 42.21 | 3/5 | ✗✗✗✗ | no |

**Veredicto: ninguna variante pasa.**
