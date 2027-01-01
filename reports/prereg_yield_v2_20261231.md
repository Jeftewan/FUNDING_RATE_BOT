# Pre-registro Yield v2: reglas contra el apagón de nov–dic (2026-12-31, 21:00)

**Ya visto:** todo el periodo 17-ago a 31-dic con la regla base (`yield_study_20261231.md`) y el diagnóstico de abajo. Por eso ese periodo solo **elige**; no demuestra nada.
**No visto:** 18-jul a 17-ago. Se descarga aparte (`cache/yield_prev`) y se usa una sola vez, con la regla ya elegida.

## Diagnóstico (costos medidos)
- La regla no rota: espera el borde o que el margen de 14 días caiga bajo 1,1.
- **Entra en el pico:** el margen mediano de un pool es 3,2 en los 3 días previos a la entrada y 1,8–2,0 después; 131 entradas. La ventana de 14 días predice mejor que las de 1, 3 y 7.
- Por operación en nov–dic: comisión +1,41 %, movimiento −1,50 %, fricciones ~−1,0 % (swaps, ajustes, separación pool–perp). En ago–oct: +4,33, −1,24 y −0,4.
- Entrar con el pool > 0,3 % más caro que el perp (frente a su mediana de 14 días) rindió 0,84 % por operación; con el pool más barato, 1,42 %.
- Tokens con swap > 0,2 % por lado: 0,42 % por operación; el resto, 1,82 %.

## Reglas, una a la vez sobre la base
| | Regla | Mecanismo |
|---|---|---|
| R1 | Margen = el menor entre el de 14 días y el mismo con cada día topado a 2× la comisión mediana | no entrar por un pico |
| R2 | Solo tokens con costo ≤ 0,2 % por lado | fricción |
| R3 | Entrar solo si el pool no está > 0,1 % más caro que el perp frente a su mediana de 14 días | no pagar sobreprecio |
| R4 | Salir si el margen de los últimos 3 días < 1,0 | reaccionar antes |
| R5 | Rotar una vez al día, tras 24 h, si la ventaja neta esperada en 7 días supera 2× el costo del cambio | ir al mejor pool |
| R6 | Ancho 1,5 | menos salidas y ajustes |
| R7 | No entrar si la mediana del margen de 7 días de los pools elegibles < 1,0 | freno de mercado |

Combinaciones: C1 = R1+R2+R3+R6 · C2 = C1+R5 · C3 = C1+R4+R7 · C4 = todas. No se prueban más ni se ajustan umbrales.

## Cómo se decide
- Costos medidos; 7 arranques; tramos 14–60, 60–105 y 105–150. Liquidez: lecturas intradía donde existan; si no, el promedio de la parte propia con las lecturas del día, el anterior y el
  siguiente. La base se recalcula igual.
- **Elección:** entre los casos con rival +50 % ≥ 4,5 % en todo el periodo, el de mayor **peor tramo**. Si dos quedan a menos de 2 puntos, el de menos reglas.
- **Comprobación:** releer con 4 lecturas los días en posición del elegido; y repetirlo en dos mitades de activos (por orden alfabético del perp, alternados).
- **Examen (18-jul a 17-ago, una vez):** anual ≥ 9,5 %, peor semana ≥ −2 % y caída ≤ 5 %. Son 30 días de una época probablemente buena: aprobarlo no basta para dinero real.
- **Salida posible:** aprobar elección y examen habilita **papel**; el dinero real exige ≥ 4 semanas nuevas en papel que cumplan la puerta original.

## Adenda (21:25, tras la elección y antes del examen)
- Peor tramo: C1 5,2 %, R6 4,9 %, C3 y C4 4,2 %, R1 3,6 %. Por la regla de desempate (a menos de 2 puntos, el de menos reglas) el elegido es **R6**. C1 tiene mejor riesgo (0 semanas
  negativas de 18, caída −1,3 %, rival +50 % 17,7 %) y se examina también, **declarado como segundo**: que pase C1 y no R6 no cuenta como aprobado.
- R4 (salida rápida) y R5 (rotar) empeoran: 27,7 % y 33,3 % frente a 45,8 % de la base. Se descartan.
- El examen usa 41 días de datos (señales desde el 7-jul, operación del **21-jul al 17-ago**) y no 44: así el volumen cabe en una página por pool. Cambio hecho sin haber visto resultados.
