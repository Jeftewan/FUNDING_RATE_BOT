# Pre-registro — cola Alpha, modelo, acciones, tendencia, carry inverso y cartera (2026-12-28)

Se commitea antes de correr los estudios. Trimestre reciente **Q** = 2026-10-01 → hoy; control **C** = lo anterior.

**Lo ya visto** (no es prueba limpia): AUC de cola de `rng24`, `vol7`, funding, volumen, OI y basis con entradas
anteriores a 2026-07; funding a 30/90/180 d de 24 pares de acciones; IC semanal del modelo hasta el 2026-12-06.

## Reglas comunes
- Una decisión en `t` solo usa datos con cierre ≤ `t`. Los labels de entrenamiento deben haber cerrado antes del corte.
- Carteras: 5 cupos, un token a la vez, promedio de 28 arranques (día 0 a 27) para quitar el azar del calendario.
- Diferencias entre variantes: serie semanal (promedio de arranques), bootstrap de semanas (2.000), IC 95 %.
- Operaciones sin salida al final de los datos: se cierran a mercado; no se descartan.
- Q son ~13 semanas y un solo régimen: una mejora que solo exista en Q se marca **frágil** y no pasa.

## 1B · Riesgo de cola en Alpha (`scripts/tail_hazard_study.py`)
- **Etiqueta independiente** Y: en los 7 d siguientes, el mínimo de alguna vela 1 h del perp queda ≥ 30 % debajo del
  máximo de las 4 h previas. Universo: todos los perps cripto desde 2024 con deslistados, una observación diaria a las
  00:00 UTC, volumen diario ≥ 100 k USD.
- **Etiqueta del motor**: neto ≤ −4 % o ADL, motor v2 con D = 0,3.
- **Factores**: `rng24`, `vol7`, log volumen, funding diario (media 24 h), subida de 7 d en valor absoluto y con signo,
  días desde el listado, log OI y basis 24 h (estos dos solo se informan por AUC: no existen antes de 2025-11).
- **Riesgo** P: regresión logística sobre los factores estandarizados (recorte 1–99 %), reajustada cada semana con los
  datos previos. Se compara con usar solo `rng24`; si la logística no mejora la AUC en ≥ 0,01, se usa solo `rng24`.
- **Umbral U**: percentil 97 de P en los candidatos Alpha de los 180 d previos.
- **Variantes**: H1 score − 1.560·P (pérdida de 30 % del nocional, anualizada), entra si > 0; H2 no entrar con P > U;
  H3 medio tamaño con P > U; H4 cerrar si P cruza U durante la tenencia (lectura diaria).
- **Estrés**: el neto de cada operación con ADL y pérdida se multiplica por 2.
- **Gate** (10 k y 5 k USD): (a) con estrés, %/mes ≥ base en C y en Q; (b) sin estrés, ≥ base − 0,10 pp en ambos;
  (c) media del peor 1 % de las operaciones tomadas (con estrés) ≥ 25 % menor en pérdida; (d) ≥ 3/4 de los trimestres con
  estrés ≥ base. Si pasan varias, la de mayor %/mes con estrés en C.

## 1A · Modelo (`scripts/ml_recalib_study.py`)
- Label L3: funding neto hasta el 3.er pago ≤ 0, tope 30 d, menos la fee; `y_rate` como en `ml_v2`. Filas de los últimos
  30 d sin salida: funding acumulado hasta hoy si tienen ≥ 7 d.
- **M0** vigente (20261009). **M1** M0 con percentiles de calibración de los últimos 90 d. **M2** receta vigente con L3.
  **M3** M2 con peso de vida media 90 d. **M4** M3 + señales de `analysis/signal_features.py`.
- Folds: semanales en Q (desde 2026-10-09, fin del entrenamiento de M0) y mensuales en C (12 meses). En C el rival es la
  receta de M0 reentrenada en cada fold, porque M0 ya vio esos datos. M4 en C solo desde 2026-02.
- **Gate** M2–M4: %/mes mayor en Q **y** en C; IC 95 % de la diferencia en Q > 0; IC diario ≥ rival − 0,005; peor 1 % de
  las operaciones no peor; y, sobre las mismas entradas Alpha, neto del motor v2 (D 0,3) ≥ rival en Q.
- **Gate** M1: |% de filas con score ≥ 70 − 30| en la mitad final de Q baja al menos a la mitad, con percentiles
  ajustados solo con datos previos. No cambia el orden.
- Se corrige además la purga: antes 16 d con un label de hasta 30 d.

## 2 · Carry de acciones (`scripts/equity_carry_study.py`)
- Pares perp TradFi ↔ `<BASE>BUSDT`, con ≥ 30 d de ambas piernas y volumen spot mediano de 7 d ≥ 0,5 M USD/día.
- Señal: funding anualizado de los 7 d previos (F7). Decisión diaria a las 00:00 UTC, ejecución en la hora siguiente.
- **V1** 5 cupos, entra con F7 ≥ 6 %, sale con F7 < 1 %. **V2** igual con 10 cupos. **V3** 5 cupos, sale al 3.er pago ≤ 0.
- PnL: funding liquidado + cambio de basis con cierres 1 h − costos. Costos por ida y vuelta: spot 0,10 % ×2, perp
  0,05 % ×2, medio spread 0,02 % ×4 = 0,38 %. Se informa el caso con comisión spot 0. Capital por cupo = 1 + 1/L.
- Leverage L 2, 3 y 5; el margen se repone cuando el perp sube 0,5/L y paga 0,38 % sobre la fracción movida.
- **Gate**: %/mes ≥ 0,4 con IC 95 % > 0, caída ≤ 3 %, ≥ 3/4 de los trimestres con ≥ 30 d positivos, Q > 0, y 100 k USD
  con impacto ≤ 10 pb según el libro actual en los pares elegidos.

## 3 · Tendencia (`scripts/trend_study.py`)
- Perps cripto USDT, velas 4 h y 1 d desde 2021, deslistados incluidos. Universo de cada mes: 30 mayores por volumen de los
  30 d previos, con ≥ 60 d de historia. Señal al cierre de la vela, ejecución en la apertura siguiente.
- Costos 0,15 % por lado y funding real desde 2024 (antes 0,03 %/día en contra del largo).
- **G** receta de las guías: precio y McGinley(14) subiendo, ADX(14) > 25, Supertrend(10, 3), RSI(14) vs 50, ancho de
  Bollinger(20, 2) sobre su media de 20; stop 1,5 ATR(14); salida Donchian(20). Riesgo por operación 0,5 %, nocional por
  posición ≤ 20 % y bruto ≤ 200 % del capital.
- **G−x**: G sin cada una de ADX, Supertrend, RSI y ancho de Bollinger (4 variantes).
- **D** Donchian combinado (20, 55, 100 velas de 1 d), tamaño por volatilidad. **T** signo del retorno de 28 y 90 d, tamaño
  por volatilidad. Referencias: BTC comprado y mezcla del universo.
- Cada una en largo/corto y solo largo; G y G−x en 4 h y 1 d: 24 variantes en total.
- Selección con 2021–2024; prueba 2025-01 → hoy. Para comparar, todas se escalan a 20 % de volatilidad anual con la
  volatilidad de 2021–2024.
- **Gate** (prueba): Sharpe neto ≥ 0,8; probabilidad de Sharpe > 0 corregida por 24 ensayos (Deflated Sharpe) ≥ 0,90;
  caída ≤ 20 %; Q ≥ 0; |correlación mensual con el carry| ≤ 0,3. G solo se elige si supera a D en la prueba.

## 4 · Carry inverso con tasas históricas (`scripts/reverse_carry_study.py --hist`)
- Mismas reglas de diciembre, con la tasa diaria histórica VIP 0 del activo en cada día de la operación.
- **Gate**: %/mes > 0 con IC 95 % > 0, ≥ 3/4 trimestres, Q > 0 y préstamo disponible en ≥ 80 % de las señales (esto último
  solo se puede medir en vivo: pasar el resto habilita el registro, no órdenes).

## 5 · Cartera (`scripts/portfolio_mix_study.py`)
- Solo estrategias que pasaron, más el carry Alpha vigente como referencia. Pesos fijos por tramo: ≤ 10 k 60/20/20,
  10–50 k 40/40/20, ≥ 100 k 20/60/20 (Alpha/acciones/tendencia); lo que no pasó queda en caja.
- Capacidad: el nocional Alpha por cupo no supera el tamaño con impacto ≤ 0,5 % por pierna según `alpha_cost.csv`.
- Se informa %/mes, p10, caída y correlaciones, con y sin estrés ×2 en Alpha. No hay gate: es la medición del objetivo.
