# Guía de indicadores (8 láminas de `Guia/`, @DaviddDotTech)

Texto de las láminas, para no releer las imágenes. Describe un bot de **tendencia direccional**: una línea base, dos
confirmaciones, un filtro de volatilidad y una salida.

| # | Indicador | Papel | Regla |
|---|---|---|---|
| 1 | McGinley Dynamic (14) | Línea base | `md = md[1] + (close − md[1]) / (0.6·14·(close/md[1])^4)`. Largo: cierre > md y md sube; corto: lo contrario; mixto: nada |
| 2 | ATR (14) | Stop y tamaño | Stop a 1,5 ATR; cantidad = 1 % del capital / (1,5 ATR). Sin trailing |
| 3 | ADX (14) | Fuerza | Si ADX < 25 no se opera |
| 4 | Supertrend (10, 3) | Confirmación | Debe coincidir con la línea base |
| 5 | RSI (14) | Confirmación | > 50 confirma largo, < 50 corto. Sin 70/30 |
| 6 | Ancho de Bollinger (20, 2) | Volatilidad | Solo operar si el ancho supera su media de 20 velas |
| 7 | Donchian (20) | Salida | Largo sale al cerrar bajo el mínimo de 20 velas previas; corto, sobre el máximo |

**Principios útiles**: un indicador solo sirve si se escribe como regla y se prueba; un filtro quita operaciones, nunca
las agrega; comparar siempre con y sin cada filtro.

**Cifras que declara el autor** (sin prueba fuera de muestra ni costos de funding): SEI 155 trades, 47,1 % de aciertos, factor de
beneficio 1,81; mejor bot 973 trades, 39,8 %, factor 1,53, +7.207 %; un trade a 11x con +125 %.

**Lectura crítica**: los bots mostrados son los elegidos por el autor; ADX y el ancho de Bollinger miden casi lo mismo; las
siete reglas salen del precio, así que las confirmaciones no son independientes. El estudio está en
`scripts/trend_study.py` (pre-registro `reports/prereg_estrategias_20261228.md` §3).
