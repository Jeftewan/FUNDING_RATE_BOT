# Carry inverso (funding negativo) — 20261213

Pre-registro: `reports/prereg_extremes_20261213.md` §D3. Long perp + short spot con préstamo de margin; entrada tras 3 pagos ≤ -0.01 %, salida al 3.er pago ≥ 0 o 30 d; préstamo a la tasa pública VIP 0 **actual** (no hay histórica: limitación).

## Componentes por operación (% del nocional)
| n | received | interest | basis | net | days |
|---|---|---|---|---|---|
| 6523 | 1.46 | 0.99 | 0.17 | 0.34 | 4.87 |

IC 95 % (bloques símbolo×semana) de la media neta: [0.219, 0.466]

## Por trimestre
| q | mean | size |
|---|---|---|
| 2024Q1 | 0.43 | 93 |
| 2024Q2 | -0.23 | 198 |
| 2024Q3 | -0.38 | 309 |
| 2024Q4 | 0.24 | 171 |
| 2025Q1 | 0.15 | 592 |
| 2025Q2 | -0.03 | 764 |
| 2025Q3 | -0.05 | 619 |
| 2025Q4 | 0.15 | 1221 |
| 2026Q1 | 0.91 | 1079 |
| 2026Q2 | 0.19 | 695 |
| 2026Q3 | 1.63 | 511 |
| 2026Q4 | 0.52 | 271 |

## Cartera (5 cupos)
| capital | ops | %/mes | p10 mes | meses + |
|---|---|---|---|---|
| 5000 | 975 | 1.40 | -1.50 | 22/35 |
| 10000 | 975 | 1.40 | -1.50 | 22/35 |

Meses de funding bajo (quintil inferior de los meses de la cartera, 7 meses): 1.684 %/mes a 10k.

## Sensibilidad al costo del préstamo (no es gate; la tasa usada es la vigente)
| interés × | neto op % | %/mes | p10 mes | meses + |
|---|---|---|---|---|
| 1 | 0.34 | 1.40 | -1.50 | 22/35 |
| 2 | -0.65 | -1.19 | -4.35 | 8/35 |
| 3 | -1.63 | -3.77 | -7.65 | 4/35 |

Limitaciones: disponibilidad de préstamo no verificada (en funding negativo muchos quieren el short spot); sin slippage adicional sobre las fees; basis con cierres 1h.

**Veredicto: pasa.**
