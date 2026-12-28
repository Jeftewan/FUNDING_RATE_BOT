# Cartera por rangos de capital — 2026-12-28

Pre-registro: `reports/prereg_estrategias_20261228.md` §5. Pesos Alpha/acciones/tendencia: 60/20/20, 40/40/20 y 20/60/20. Pasaron su gate: ninguna; lo que no pasó queda en caja (0 %).

Periodo común: 2025-10-08 → 2026-12-27. Nocional Alpha por cupo con impacto ≤ 0,5 %: 1,167 USD. Alpha con el motor corregido de `exit_study_20261228.md`.

| capital | cola Alpha | tramo Alpha usable | %/mes | p10 mes | caída % | Q %/mes |
|---|---|---|---|---|---|---|
| ≤ 10 k | normal | 100 % | 1.08 | 0.55 | 0.42 | 0.95 |
| ≤ 10 k | estrés: ADL ×2 | 100 % | 1.08 | 0.51 | 1.08 | 0.90 |
| 10–50 k | normal | 58 % | 0.42 | 0.21 | 0.16 | 0.37 |
| 10–50 k | estrés: ADL ×2 | 58 % | 0.42 | 0.20 | 0.42 | 0.35 |
| ≥ 100 k | normal | 58 % | 0.21 | 0.11 | 0.08 | 0.18 |
| ≥ 100 k | estrés: ADL ×2 | 58 % | 0.21 | 0.10 | 0.21 | 0.17 |

## Informativo: la caja libre en carry inverso

Solo pasó la parte histórica de su gate. Serie con interés de préstamo ≤ 0,20 %/día (aproxima la disponibilidad vista el 2026-12-28); sin límite de tamaño, así que por encima de 10 k es optimista.

| capital | cola Alpha | en carry inverso | %/mes | p10 mes | caída % | Q %/mes |
|---|---|---|---|---|---|---|
| ≤ 10 k | normal | 40 % | 1.79 | 0.57 | 0.42 | 2.35 |
| ≤ 10 k | estrés: ADL ×2 | 40 % | 1.78 | 0.53 | 1.08 | 2.30 |
| 10–50 k | normal | 60 % | 1.48 | -0.18 | 0.55 | 2.47 |
| 10–50 k | estrés: ADL ×2 | 60 % | 1.48 | -0.19 | 0.59 | 2.45 |
| ≥ 100 k | normal | 80 % | 1.62 | -0.40 | 1.01 | 2.98 |
| ≥ 100 k | estrés: ADL ×2 | 80 % | 1.62 | -0.41 | 0.99 | 2.97 |

## Correlación semanal
|  | alpha | equity | trend | inverso |
|---|---|---|---|---|
| alpha | 1.00 | 0.08 | 0.03 | 0.12 |
| equity | 0.08 | 1.00 | 0.09 | 0.04 |
| trend | 0.03 | 0.09 | 1.00 | -0.08 |
| inverso | 0.12 | 0.04 | -0.08 | 1.00 |
