# Consenso calibrado contra el éxito real — 20261228

Éxito = APR neto realizado (salida al 3.er pago seguido ≤ 0, tope 30 d; costo Alpha 1.11 % del nocional, CEX 0.30 %) ≥ APR neto predicho al entrar. Candidatos con pred > 0 (CEX ∪ Alpha): 258,624; evaluados fuera de muestra 149,244 (2025-11-27 → 2026-11-27, walk-forward mensual, purga 31 d). Señales desde 2025-11-29. Tasa base de éxito 43.8%.

## Métricas fuera de muestra

| P | Brier | log-loss | BSS vs base | confiabilidad | resolución | ECE | ΔBrier vs A1 [IC 95 %] | trimestres mejor | tramo ≥ 9 | monótono |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| tasa base | 0.2534 | 0.7001 | +0.000 | 0.0061 | 0.0001 | 0.078 | -0.0000 [-0.0000, -0.0000] | 40% | 38% | sí |
| A1 consenso vigente + isotónica | 0.2534 | 0.7001 | +0.000 | 0.0061 | 0.0001 | 0.078 | +0.0000 [+0.0000, +0.0000] | 0% | 38% | sí |
| B pool logit + Venn-Abers | 0.2577 | 0.7117 | -0.017 | 0.0143 | 0.0026 | 0.097 | +0.0043 [+0.0014, +0.0072] | 80% | 51% | no |
| C HistGB + Venn-Abers | 0.2526 | 0.7017 | +0.003 | 0.0098 | 0.0039 | 0.074 | -0.0009 [-0.0042, +0.0027] | 80% | 72% | no |

### Tramos — A1 consenso vigente + isotónica

| consenso | n | P media | % éxito | APR real mediano | ±10 pp |
| --- | --- | --- | --- | --- | --- |
| 4–5 | 45442 | 50% | 43% | 11.9 | ok |
| 5–6 | 103802 | 52% | 44% | 12.3 | NO |

### Tramos — B pool logit + Venn-Abers

| consenso | n | P media | % éxito | APR real mediano | ±10 pp |
| --- | --- | --- | --- | --- | --- |
| 0–1 | 394 | 8% | 41% | 28.7 | NO |
| 1–2 | 1484 | 15% | 38% | 21.6 | NO |
| 2–3 | 14322 | 27% | 54% | 25.1 | NO |
| 3–4 | 23209 | 36% | 40% | 16.5 | ok |
| 4–5 | 53980 | 45% | 40% | 13.0 | ok |
| 5–6 | 34996 | 54% | 43% | 8.9 | NO |
| 6–7 | 18409 | 64% | 52% | 7.0 | NO |
| 7–8 | 2361 | 73% | 50% | 3.4 | NO |
| 8–9 | 84 | 83% | 51% | 4.2 | NO |
| 9–10 | 5 | 94% | 60% | 15.4 | ok |

### Tramos — C HistGB + Venn-Abers

| consenso | n | P media | % éxito | APR real mediano | ±10 pp |
| --- | --- | --- | --- | --- | --- |
| 0–1 | 66 | 8% | 29% | 22.0 | NO |
| 1–2 | 6361 | 18% | 37% | 21.0 | NO |
| 2–3 | 13926 | 25% | 47% | 21.6 | NO |
| 3–4 | 25072 | 36% | 36% | 16.1 | ok |
| 4–5 | 51207 | 44% | 40% | 12.3 | ok |
| 5–6 | 33058 | 55% | 48% | 10.0 | ok |
| 6–7 | 15090 | 65% | 52% | 6.1 | NO |
| 7–8 | 3625 | 74% | 60% | 5.1 | NO |
| 8–9 | 714 | 84% | 68% | 7.6 | NO |
| 9–10 | 125 | 93% | 94% | 9.9 | ok |

### Brier por trimestre (vs A1)

| trimestre | n | B | C | A1 |
| --- | --- | --- | --- | --- |
| 2025Q4 | 9803 | 0.2484 | 0.2347 | 0.2539 |
| 2026Q1 | 26890 | 0.2541 | 0.2496 | 0.2636 |
| 2026Q2 | 35885 | 0.2900 | 0.2803 | 0.2541 |
| 2026Q3 | 48334 | 0.2490 | 0.2417 | 0.2495 |
| 2026Q4 | 28332 | 0.2384 | 0.2450 | 0.2495 |

## Criterio pre-registrado

- B pool logit + Venn-Abers — 1 ΔBrier vs A1 (IC < 0, ≥ 80 % trimestres): no
- B pool logit + Venn-Abers — 2 calibración (ECE ≤ 0.05, tramos ±10 pp, monótono): no
- B pool logit + Venn-Abers — 3 resolución (tramo ≥ 9 ≥ 1.5× base): no
- B pool logit + Venn-Abers — 5 confirmación motor (BSS > 0, ECE ≤ 0.08): no
- C HistGB + Venn-Abers — 1 ΔBrier vs A1 (IC < 0, ≥ 80 % trimestres): no
- C HistGB + Venn-Abers — 2 calibración (ECE ≤ 0.05, tramos ±10 pp, monótono): no
- C HistGB + Venn-Abers — 3 resolución (tramo ≥ 9 ≥ 1.5× base): PASA
- C HistGB + Venn-Abers — 5 confirmación motor (BSS > 0, ECE ≤ 0.08): no

## Confirmación con el motor de ejecución (23,338 filas, 25 tokens Alpha, éxito 58.8%)

| P | Brier | BSS vs base | ECE | tramo ≥ 9 |
| --- | --- | --- | --- | --- |
| tasa base | 0.2476 | +0.000 | 0.067 | 57% |
| A1 consenso vigente + isotónica | 0.2476 | -0.000 | 0.067 | 57% |
| B pool logit + Venn-Abers | 0.2728 | -0.102 | 0.145 | 68% |
| C HistGB + Venn-Abers | 0.2749 | -0.110 | 0.174 | 71% |

## Analistas (pool logit entrenado con todo)

| analista | variable | coef | log-odds decil bajo → alto | cobertura |
| --- | --- | --- | --- | --- |
| Modelo | `p_prod` | +1.174 | +0.84 → -0.91 | 100% |
| Tasa vigente | `rate_apr` | -0.570 | +0.00 → -0.43 | 100% |
| Brecha | `pred_gap` | -0.289 | -0.21 → -0.50 | 100% |
| Incertidumbre | `relw` | +0.272 | -0.61 → +0.38 | 82% |
| Racha | `streak` | +0.469 | +0.70 → -0.02 | 100% |
| Constancia | `pct` | +0.469 | +0.70 → -0.02 | 100% |
| Régimen | `regime_median_daily` | +0.655 | +0.06 → +0.04 | 100% |
| Volumen | `log_volume` | +0.654 | -0.07 → +0.45 | 100% |
| Intervalo | `ih` | +0.284 | +0.34 → +0.47 | 100% |
| Multitud | `crowd` | +0.490 | +0.32 → -0.36 | 100% |
| Basis | `basis_24h` | +0.058 | +0.12 → -0.19 | 43% |
| Interés abierto | `log_oi_usd` | +0.679 | -0.19 → -0.24 | 47% |
| Flujo OI | `oi_chg_24h_pct` | -0.709 | -0.18 → -0.24 | 47% |
| Top traders | `top_ls_24h` | +0.880 | -0.47 → +0.06 | 47% |
| Volatilidad | `volatility_7d` | -0.730 | -0.20 → -0.19 | 47% |

## Éxito por quintil de predicción (lo esperado sube → cuesta más cumplir)

| quintil p_prod | n | pred mediana | % éxito | APR real mediano |
| --- | --- | --- | --- | --- |
| 1 | 30081 | 3.1 | 60% | 6.0 |
| 2 | 29639 | 8.5 | 52% | 9.1 |
| 3 | 29826 | 14.9 | 43% | 12.1 |
| 4 | 29849 | 20.6 | 35% | 15.7 |
| 5 | 29849 | 31.9 | 29% | 22.6 |

## Sizing sobre los picks (81; P = B pool logit + Venn-Abers)

| sizing | PnL USD | anual % | DD % |
| --- | --- | --- | --- |
| sin sizing | 1257.2 | 24.1 | 0.61 |
| consenso vigente | 1563.7 | 30.0 | 0.76 |
| P calibrada | 1203.6 | 23.1 | 0.76 |

| trimestre | picks | consenso vigente | P calibrada |
| --- | --- | --- | --- |
| 2025Q4 | 12 | 195.6 | 166.9 |
| 2026Q1 | 19 | 280.5 | 197.2 |
| 2026Q2 | 20 | 387.7 | 306.0 |
| 2026Q3 | 19 | 318.2 | 261.8 |
| 2026Q4 | 11 | 381.7 | 271.6 |

Gate sizing: NO pasa

## Veredicto

- Agregador elegido: ninguno pasa → se mantiene el consenso vigente.