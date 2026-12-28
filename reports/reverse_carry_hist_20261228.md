# Carry inverso con tasas históricas — 20261228

Pre-registro: `reports/prereg_estrategias_20261228.md` §4. Señales: 8106; con tasa publicada al entrar: 7752; con precio de ambas piernas: 7686.

## Componentes por operación (% del nocional)
|  | received | interest | basis | net | days |
|---|---|---|---|---|---|
| mean | 1.535 | 0.880 | 0.148 | 0.503 | 4.808 |
| 50% | 0.139 | 0.319 | 0.054 | -0.344 | 2.667 |
| min | -0.286 | 0.001 | -19.738 | -19.770 | 0.125 |

Media neta por operación, IC 95 % por bloques: [0.400; 0.616] %.

## Cartera (5 cupos, 1x, 28 arranques)

%/mes +1.67, IC 95 % [+0.85; +2.57]; caída 5.8 %; peor 1 % -5.0 %; desde 2026-10-01: +6.24 %/mes.

| trimestre | %/mes |
|---|---|
| 2024Q1 | -0.41 |
| 2024Q2 | 0.11 |
| 2024Q3 | -0.00 |
| 2024Q4 | 0.82 |
| 2025Q1 | 3.06 |
| 2025Q2 | 2.88 |
| 2025Q3 | -1.45 |
| 2025Q4 | 1.69 |
| 2026Q1 | 0.25 |
| 2026Q2 | 0.92 |
| 2026Q3 | 5.77 |
| 2026Q4 | 6.24 |

## Préstamo disponible en las señales (≥ 1.000 USD, foto en vivo)
| ts | señales | con_prestamo |
|---|---|---|
| 1798472220 | 26 | 9 |

**Veredicto: pasa** la parte histórica del gate.
## Sensibilidad posterior: préstamo limitado (no cambia el gate)
Foto de 351 activos con margin y perp (2026-12-28): 54 % tiene ≥ 1.000 USD prestables. Falta justo donde más se gana:

| interés diario al entrar | activos con préstamo | operaciones históricas | neto medio por operación |
|---|---|---|---|
| ≤ 0,02 % | 89–100 % | 451 | −0,22 % |
| 0,02–0,05 % | 89 % | 1.237 | −0,09 % |
| 0,05–0,10 % | 70 % | 889 | +0,25 % |
| 0,10–0,20 % | 43 % | 2.773 | +0,38 % |
| > 0,20 % | 20 % | 2.336 | +1,20 % |

| cartera | %/mes | IC 95 % | Q %/mes | trimestres + |
|---|---|---|---|---|
| todas las señales | +1,67 | [0,85; 2,57] | +6,24 | 75 % |
| solo interés ≤ 0,20 % | +1,05 | [0,42; 1,78] | +3,73 | 83 % |
| solo interés ≤ 0,10 % | +0,32 | [−0,12; 0,83] | +4,46 | 42 % |
| disponibilidad sorteada por tramo (4 sorteos) | +0,64 a +1,27 | mínimo inferior 0,09 | +3,85 a +6,22 | 50–83 % |

Una sola foto no mide el gate del 80 %: el 2026-12-28 lo cumplía el 35 % de las señales. **Se habilita solo el registro
en vivo de tasa e inventario; no hay órdenes.** Al revisar, contar solo las señales con préstamo real al entrar.
