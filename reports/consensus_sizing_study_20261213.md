# Consenso v2 y monto sugerido — motor v2 (ADL D = 0.4) — 20261213

Pre-registro: `reports/prereg_profit_v2_20261213.md` §B–C. Solo meses de test del walk-forward (desde el mes 5). Sizing por multiplicador del neto (escala lineal: conservador al reducir).

## B · Consenso v1 (prod) por tramo en el motor v2
| cb | n | net | p1 | adl |
|---|---|---|---|---|
| (0.0, 4.0] | 35709 | 1.45 | -9.40 | 4.74 |
| (4.0, 5.0] | 13533 | 1.75 | -7.79 | 5.37 |
| (5.0, 6.0] | 22125 | 1.70 | -15.19 | 4.99 |
| (6.0, 7.0] | 16517 | 1.78 | -10.10 | 5.41 |
| (7.0, 8.5] | 27305 | 2.37 | -10.81 | 4.65 |
| (8.5, 10.0] | 20685 | 2.43 | -15.34 | 8.29 |

## B · Consenso v2 por tramo
| cb | n | net | p1 | adl |
|---|---|---|---|---|
| (0, 4] | 37684 | 1.45 | -9.43 | 5.85 |
| (4, 5] | 19329 | 1.67 | -14.10 | 6.14 |
| (5, 6] | 19604 | 1.76 | -13.88 | 6.04 |
| (6, 7] | 19626 | 2.13 | -9.50 | 5.81 |
| (7, 10] | 39631 | 2.38 | -11.00 | 4.25 |

## B · Analistas que votan por mes (v2)
| mes | votan |
|---|---|
| 2026-02 | p_prod+, relw−, log_oi_usd−, daily+, rng24−, vol7− |
| 2026-03 | p_prod+, relw−, log_oi_usd−, volatility_7d−, daily+, rng24−, vol7− |
| 2026-04 | p_prod+, relw−, log_oi_usd−, daily+, rng24−, vol7− |
| 2026-05 | p_prod+, relw−, daily+ |
| 2026-06 | p_prod+, relw−, daily+, rng24−, vol7− |
| 2026-07 | p_prod+, relw−, daily+, rng24−, vol7− |
| 2026-08 | p_prod+, relw−, daily+, rng24−, vol7− |
| 2026-09 | p_prod+, relw−, daily+, rng24−, vol7− |
| 2026-10 | p_prod+, relw−, daily+, rng24−, vol7− |
| 2026-11 | p_prod+, relw−, volatility_7d−, daily+, rng24−, vol7− |

## B · Gate v2 vs v1
| variante | capital | %/mes | Δ | p10 | DD % | p1 op % | trim ≥ base | pasa |
|---|---|---|---|---|---|---|---|---|
| v1 (prod) | 5000 | 2.90 | 0.00 | 0.64 | 1.97 | -11.33 | 2/2 |  |
| v2 | 5000 | 2.92 | 0.01 | 0.64 | 1.59 | -11.01 | 1/2 | no |
| v1 (prod) | 10000 | 2.86 | 0.00 | 0.85 | 4.79 | -11.38 | 2/2 |  |
| v2 | 10000 | 2.90 | 0.04 | 0.85 | 4.04 | -11.15 | 2/2 | no |

## C · Monto sugerido vs monto fijo
| variante | capital | %/mes | Δ | p10 | DD % | p1 op % | trim ≥ base | pasa |
|---|---|---|---|---|---|---|---|---|
| B0 monto fijo | 5000 | 2.33 | 0.00 | 0.51 | 1.59 | -10.66 | 2/2 |  |
| C4 consenso v1 | 5000 | 2.90 | 0.57 | 0.64 | 1.97 | -11.33 | 2/2 | no |
| C1 óptimo por costo | 5000 | 2.33 | 0.00 | 0.51 | 1.59 | -10.11 | 2/2 | no |
| C2 presupuesto de cola | 5000 | 2.17 | -0.17 | 0.50 | 1.60 | -10.49 | 1/2 | no |
| C3 = min(C1, C2) | 5000 | 2.17 | -0.16 | 0.50 | 1.60 | -9.78 | 1/2 | no |
| B0 monto fijo | 10000 | 2.30 | 0.00 | 0.68 | 3.84 | -10.86 | 2/2 |  |
| C4 consenso v1 | 10000 | 2.86 | 0.56 | 0.85 | 4.79 | -11.38 | 2/2 | no |
| C1 óptimo por costo | 10000 | 2.30 | 0.00 | 0.68 | 3.84 | -10.16 | 2/2 | no |
| C2 presupuesto de cola | 10000 | 2.14 | -0.16 | 0.55 | 3.84 | -10.54 | 1/2 | no |
| C3 = min(C1, C2) | 10000 | 2.14 | -0.16 | 0.55 | 3.84 | -9.79 | 1/2 | no |

## C · Monto sugerido vs consenso v1 (prod)
| variante | capital | %/mes | Δ | p10 | DD % | p1 op % | trim ≥ base | pasa |
|---|---|---|---|---|---|---|---|---|
| C4 consenso v1 | 5000 | 2.90 | 0.00 | 0.64 | 1.97 | -11.33 | 2/2 |  |
| C1 óptimo por costo | 5000 | 2.33 | -0.57 | 0.51 | 1.59 | -10.11 | 0/2 | no |
| C2 presupuesto de cola | 5000 | 2.17 | -0.73 | 0.50 | 1.60 | -10.49 | 0/2 | no |
| C3 = min(C1, C2) | 5000 | 2.17 | -0.73 | 0.50 | 1.60 | -9.78 | 0/2 | no |
| C4 consenso v1 | 10000 | 2.86 | 0.00 | 0.85 | 4.79 | -11.38 | 2/2 |  |
| C1 óptimo por costo | 10000 | 2.30 | -0.56 | 0.68 | 3.84 | -10.16 | 0/2 | no |
| C2 presupuesto de cola | 10000 | 2.14 | -0.72 | 0.55 | 3.84 | -10.54 | 0/2 | no |
| C3 = min(C1, C2) | 10000 | 2.14 | -0.72 | 0.55 | 3.84 | -9.79 | 0/2 | no |
