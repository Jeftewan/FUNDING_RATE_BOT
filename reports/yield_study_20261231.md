# Estudio Yield: LP cubierto en acciones tokenizadas (2026-12-31)

Pre-registro: `reports/prereg_yield_20261231.md` (cuatro adendas; la tercera y la cuarta son posteriores a la primera corrida y están marcadas).
Código: `scripts/yield_dataset.py`, `yield_costs.py`, `yield_study.py`, `yield_ml.py`; reglas en `yieldfarm/`.

## Resultado
**La estrategia no pasa la puerta.** Cumple cinco de cinco condiciones con los costos supuestos y cuatro de cinco con los medidos: con 50 % más de liquidez rival
rinde 1,3 %, menos que el piso de Kamino (4,5 %). Además, el rendimiento se apagó durante el periodo y fue negativo en los últimos 45 días.
**El selector con aprendizaje tampoco pasa**; queda la regla.

## Datos
- 150 días (3-ago a 31-dic de 2026), 137 pools de Raydium y Orca, también los hoy vacíos; 118 de acciones y oro entran al simulador. Meteora no está: sus eventos no traen liquidez.
- Liquidez activa real: 1 lectura diaria (señales) y hasta 4 por día en 656 pool-día en posición (lo que se cobra).
- Comprobado: comisión del evento = publicada (Orca 1,01; Raydium 1,00); precio del pool frente al perp a ≤ 0,5 %.

## Puerta (promedio de 7 arranques, 5.000 USD, neto sobre todo el capital)
| Condición | Costos supuestos | Costos medidos |
|---|---|---|
| 1 · Anual ≥ 9,5 % | 51,6 % ✓ | 43,3 % ✓ |
| 2 · IC 90 % inferior > 4,5 % | 27,0 % ✓ | 12,2 % ✓ |
| 3 · Peor semana ≥ −2 %, caída ≤ 5 % | −1,1 % / −2,8 % ✓ | −1,8 % / −4,5 % ✓ |
| 4 · Ningún activo > 50 % | AAPL 35 % ✓ | AAPL 42 % ✓ |
| 5 · Rival +50 % > 4,5 % | 13,8 % ✓ | **1,3 % ✗** |

Las cifras anuales son el promedio de un periodo que cambió mucho; no son una proyección.

## Por qué no se acepta el promedio
| Tramo | Cartera, costos medidos | Costos supuestos | Margen mediano de los pools grandes | Pools con margen > 1,3 |
|---|---|---|---|---|
| 17-ago a 2-oct | +102,9 % | +105,6 % | 1,49 | 54 % |
| 2-oct a 16-nov | +50,9 % | +47,2 % | 1,09 | 37 % |
| 16-nov a 31-dic | **−18,5 %** | **−3,9 %** | 1,06 | 26 % |

Tasas anualizadas de tramos de 45 días: sirve el signo y la dirección, no el tamaño.

- **Una trayectoria con costos medidos, primer contra último tramo:** comisiones 924 → 431 USD; resultado neto +571 → −61 USD. La cobertura funcionó (LP −432; short, funding y apertura +4): lo que
  faltó fueron comisiones. Los activos rentables se acabaron y la regla pasó a DJT, AVGO, IBM, RDDT y DKNG, con swaps de 0,3–1,2 % por lado.
- **Resultado frágil frente a la competencia:** costos medidos, +10 % de rival 25 %, +25 % 31 %, +50 % 1 %. No es monótono: la cartera cambia de pools con cada supuesto.
- **No depende de un solo activo:** sin AAPL 49 %, sin AAPL ni SQQQ 31 %.
- **Hubo viento a favor:** tres salidas por arriba por cada una por abajo. Por eso «solo vigilante» (120–128 %) y «medio short» (75–94 %) superan a la base; es la subida del mercado,
  no la estrategia.

## Variantes (costos supuestos / medidos)
| Variante | Anual | Peor semana | Caída |
|---|---|---|---|
| Base (ancho 1,0) | 51,6 / 43,3 % | −1,1 / −1,8 % | −2,8 / −4,5 % |
| V1 medio short | 94,0 / 74,5 % | −0,4 / −1,9 % | −1,8 / −3,4 % |
| V2 solo vigilante | 128,4 / 120,1 % | −2,3 / −2,9 % | −3,8 / −3,7 % |
| V3 short fijo | 70,1 / 47,6 % | −1,1 / −2,6 % | −2,6 / −4,5 % |
| V4 ancho 0,75 | 59,5 / 51,7 % | −1,4 / −1,6 % | −4,8 / −4,9 % |
| **V5 ancho 1,5** | **28,4 / 32,9 %** | **−0,2 / −0,3 %** | **−1,2 / −1,1 %** |
| V6 Curve | 63,6 / 45,0 % | −1,8 / −2,6 % | −3,4 / −5,4 % |
| V7 Bid-Ask | 41,7 / 30,6 % | −0,9 / −1,7 % | −2,2 / −4,6 % |
| V8 sin fin de semana | 40,0 / 27,5 % | −1,2 / −1,3 % | −3,0 / −5,2 % |
| V9 solo cripto | 4,5 % (nunca entra) | — | — |
| 25.000 USD | 32,2 / 22,6 % | −0,6 / −2,1 % | −1,7 / −5,4 % |
| 100.000 USD | 18,7 / 12,4 % | −0,7 / −1,0 % | −1,5 / −2,7 % |

**V5 es la mejor candidata, no una aprobada.** Con rival +50 % da 11,5 / 10,4 % y cumpliría las cinco condiciones, pero es la mejor elegida entre nueve después de ver los resultados, sus días
no se releyeron todos y en los últimos 45 días rindió 4,2 %, lo mismo que Kamino. Necesita datos nuevos.

## Selector
Se predice el margen a 7 días; «reservado» son las 4 últimas semanas. Anual con costos supuestos / medidos.

| Selector | Error adelante | Error reservado | Anual adelante | Anual reservado |
|---|---|---|---|---|
| Regla de 14 días | **0,520** | 0,406 | 35,1 / 34,2 % | −0,1 / −12,2 % |
| Ridge | 0,546 | 0,393 (−3 %) | 48,1 / 8,2 % | −5,2 / −1,5 % |
| HistGB | 0,572 | **0,388** (−4 %) | 40,3 / 33,9 % | 7,0 / −13,8 % |

La puerta pedía ≥ 5 % menos error y no ganar menos en las dos partes. Ninguno lo logra. La ventaja de la prueba previa (14 % en Meteora) no se repitió.

## Cómo cambió la cifra
59,7 % (una lectura diaria) → 51,6 % (cuatro lecturas en los días en posición) → 43,3 % (costos medidos). La revisión contraria empezó porque 10 pool-día daban el 31 % de las comisiones.

## Límites
- 18 semanas y unas 40 aperturas por trayectoria; los 7 arranques se solapan y no son pruebas independientes.
- Costos cotizados una sola vez, de noche, en festivo y con la bolsa cerrada; se aplican a todo el periodo.
- Precios por hora: un salto dentro de la hora no se ve completo. Sin congelaciones de token, ADL ni fallos de ejecución.
- PFEX no tuvo cotización y se excluyó con costos medidos. El periodo incluye Navidad; no se sabe si la caída es estacional o permanente.

## Decisión propuesta
No construir el ejecutor con dinero real. Registrar en vivo las comisiones por unidad de liquidez con el contador del propio pool (sin el ruido de las lecturas; falta verificarlo) y operar en papel,
con V5 y solo tokens de costo ≤ 0,2 % por lado como hipótesis de un pre-registro nuevo. Kamino recibe el dinero ocioso.
