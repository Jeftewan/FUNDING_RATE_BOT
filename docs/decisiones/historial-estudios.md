# Historial de estudios y decisiones (detalle movido desde CLAUDE.md el 2026-12-13)

Orden: más reciente primero. Cada sección conserva el texto original.

## Yield: ancho y colocación del rango (2027-01-01, rama `feat/hub-yield`)

Pre-registro `reports/prereg_yield_range_20270101.md` → `reports/yield_range_20270101.md`. **Nada pasa; C1 sigue con 1,5 · σ14 · √7.**
- Soportes y resistencias (máximos y mínimos locales, zonas de volumen, extremos de 20 sesiones): duración dentro del rango −0,9 a +2,2 % contra
  bordes barajados, hacía falta +10 %. 41 activos.
- 1,0: +7,4 puntos pareados y 67,2 % en cartera, pero tramo malo 1,2 % contra 4,5 % y su vecino 1,25 pierde (46,7 contra 53,3). Único candidato a papel.
- De 1,75 a 3,0 rinde menos sin proteger más. Ancho por costo y margen = 1,0 en el 98,7 % de los casos. σ de 5 días y esperar en el borde no ayudan.

## Yield: dinero real antes de terminar el papel (2026-12-31)

El pre-registro v2 pedía 4 semanas de papel con C1 y R6 antes de arriesgar dinero. **El usuario decidió activar el ejecutor desde el
inicio** para medir con montos mínimos (250 USD por posición, 3 posiciones) mientras corren el papel y el registro. El chequeo de las 4
semanas se mantiene para el 2027-01-28.

## Yield v3: predictor que anticipa pools (2026-12-31, rama `feat/hub-yield`)

Pre-registro `reports/prereg_yield_v3_predictor.md` → `reports/yield_predictor_20261231.md`. **No pasa → sombra.** HistGB anticipa mejor que el margen de 14 d solo en las 4 semanas reservadas (AUC 0,685 vs
0,642; antes 0,741 vs 0,783) y en cartera rinde menos que C1. Con rival +50 %, C1 desde el 28-sep da −1,1 y −2,2 %. Repetir con ≥ 8 semanas de registro y variables de causa (resultados, interés abierto, liquidez horaria).

## Yield v2: reglas de entrada (2026-12-31, rama `feat/hub-yield`)

Pre-registro `reports/prereg_yield_v2_20261231.md` → `reports/yield_rules_20261231.md`.

- **Causa del apagón:** la regla entraba en el pico de comisiones (margen 3,2 antes, ~2 después); además bajó toda la clase y subieron las fricciones.
- **C1** (sin picos, costo ≤ 0,2 %, sin sobreprecio frente al perp, ancho 1,5): tramo malo −16,2 → 4,5 %, rival +50 % 2,9 → 16,9 %, caída −1,3 %. El pre-registro eligió R6 (solo ancho).
- **Descartado:** rotar al mejor pool, salir por margen de 3 días, freno de mercado.
- R6 y C1 aprueban el examen de 27 días (2–3 operaciones, débil). Habilita papel con ambas; dinero real solo tras ≥ 4 semanas.

## Yield: LP cubierto en acciones tokenizadas y selector (2026-12-31, rama `feat/hub-yield`)

Pre-registro `reports/prereg_yield_20261231.md` → `reports/yield_study_20261231.md`. 137 pools de Raydium y Orca, 150 días, liquidez real por RPC.

- **No pasa.** Base 51,6 % anual con costos supuestos y 43,3 % con los medidos, pero 1,3 % con 50 % más de liquidez rival (piso 4,5 %).
- **Se apagó:** +103 %, +51 % y −18,5 % anualizado por tramos de 45 días; margen mediano de los pools 1,49 → 1,06.
- **Selector** (ridge, HistGB): error 3–4 % menor que la regla en las 4 semanas reservadas y mayor en la validación hacia adelante → no pasa.
- **Hipótesis para datos nuevos:** ancho 1,5σ y tokens con costo ≤ 0,2 % por lado. Cripto nunca entra.
- **Lección de método:** una lectura diaria de liquidez infla el resultado (59,7 → 51,6 %); un costo supuesto de 0,15 % ocultaba costos de hasta 1,65 %.

## Zona favorable en entrada, salida y SL (2026-12-29, mismo PR)

Pre-registro `reports/prereg_zona_20261229.md` → `reports/zone_study_20261229.md`. Decisión del usuario: que todas las entradas y salidas
usen la zona favorable; el estudio solo podía frenarla. 125.117 señales; mismos datos de la exploración y motor sin calibrar: indicativo.

- **Por operación**: precio ≥ 0 en 86 % (hoy 28 %), neto 3,04 % (hoy 2,45), pero entra en 42 % de las señales (hoy 71 %) y la espera
  p90 de salida sube de 43 a 98 h. La venta del spot en el SL deja el precio mediano en +0,06 % (hoy −1,70).
- **En cartera no rinde más**: −0,06 pp/mes antes de octubre y −0,08 después. Peor 1 %: −1,04 pp → el freno (−0,2 pp en ambos periodos o
  −2 pp de cola) **no se activa** y `ZONE_RULES` queda en 1.
- **Reserva**: sin BULLA el peor 1 % empeora 4,71 pp (−16,76 frente a −12,05), más que el límite de 2. El pre-registro pedía correr con y sin
  BULLA pero no decía cuál decide; el script, commiteado antes de correr, usa la serie completa. El deterioro viene del piso de entrada.
- **Transferir margen se mantiene**: sin ella el SL salta en 27 % de las operaciones y el peor 1 % por operación pasa de −6 a −23.
- **Salir en cada aviso amarillo rinde menos**: 2,70 % por operación frente a 3,04, y peor 1 % de cartera −26,45.

## Salida favorable según la entrada (2026-12-29)

Pre-registro `reports/prereg_salida_favorable_20261229.md` → `reports/exit_target_study_20261229.md`. Idea del usuario: cerrar solo
cuando la pierna ganadora supere a la perdedora. Con la misma cantidad, `precio = b0 − b1·r` (b = perp/spot − 1; r = salida / entrada).

- **En real** (13 normales desde 2026-10-20): el precio costó 52 USD de 127 de funding; 2 de 13 cerraron con precio ≥ 0. Entre el
  disparo y el llenado se pierden 0,21 pp (mediana, 7 cierres). Un pico de basis de +0,29 pp queda en +0,10 a los 15 min.
- **Calibración** (`exit_target_calib.py`): error 0,113 pp frente a 0,10 → **no calibra**. Causa visible: `alpha_cost.csv` guarda el
  costo de hoy y se aplica a todo el histórico (VELVET 0,88 % frente a 0,3–0,56 en las esperas). Además TAC, retirado, no tiene velas.
- **Ninguna variante pasa.** Precio ≥ 0 sin plazo: +0,34 pp por operación, pero 3/4 es funding de quedarse más días; por 30 días de
  cupo rinde 2,45 % frente a 2,62. Objetivo con tope p90 y freno: igual que hoy. Desde el primer pago ≤ 0: −0,26 pp. Cada tramo de
  venta con su basis: +0,06 pp por operación, sin mejora en cartera. Cada tramo de compra: −0,04 pp.
- **La entrada pesa más que la salida**: neto por operación 1,76 % con b0 ≤ 0 y 4,44 % con b0 > 0,5.
- A producción va solo el aviso del diálogo de cierre (`GET /api/close_preview/<id>`), que no cambia órdenes.


## Motor corregido, castigo, salidas forzadas, reentrada, consenso y acciones v2 (2026-12-28, mismo PR)

Pre-registro `reports/prereg_salidas_20261228.md`. Informes: `exit_study`, `equity_carry_v2`, `consensus_study`,
`consensus_live` y `consensus_size`, todos `_20261228.md`.

**Corrige la sección siguiente:** el motor de aquel estudio no simulaba el rebalanceo (activo en producción) y suponía ADL en
toda caída ≥ 30 % en 4 h (en real, 2 de 9). Las cifras de cola, H1–H4 y M2–M4 en cartera de abajo salen de ese motor.

| Motor (10 k, 5 cupos) | C %/mes | Q %/mes | Peor 1 % por op | ADL, % ops |
|---|---|---|---|---|
| Anterior: sin rebalanceo, ADL siempre | 2,03 | −1,12 | −50,8 | 32 |
| Con rebalanceo, ADL siempre | 1,93 | +0,98 | −52,2 | 42 |
| **Con rebalanceo, ADL p = 0,22 (base vigente)** | 1,86 | **+1,29** | −20,5 | 9 (real 8–10) |

| Estudio | Resultado | Decisión |
|---|---|---|
| Castigo ajustado (`score − 458·P`) | Peor 1 % de −20,5 a −15,4: 24,8 % menos (pedía 25); sin BULLA, 18 %. C +0,13, Q −0,06 pp; caída Q 1,16 → 0,34 | No pasa por 0,2 puntos; **encendido por decisión del usuario** (`TAIL_PENALTY=0` lo apaga) |
| Tras ADL: reabrir el short (A1, A1b, A2) | −0,03 a +0,01 pp/mes, IC incluye 0; el peor 1 % empeora | No pasa: se vende ya |
| Tras SL: vender todo (S1), límite a 1,5 % (S2) | 0,00 pp/mes | No pasa: 4 tramos × 10 min |
| Veda, tope y medio tamaño por token (R1–R3) | Q −0,09 a −0,20 pp; peor 1 % solo 7–14 % mejor | No pasa |
| Consenso (dos meses más de datos) | Ninguna P calibrada pasa | Se mantiene v1 |
| Acciones v2 (E1–E3) | Señal de 30 d: de −0,16 a +0,13…+0,22 %/mes, IC > 0 | No pasa (gate 0,4) |

- Con rebalanceo casi no hay SL con spot desnudo: 0,05 % de las operaciones simuladas. Por eso S1 y S2 no mueven nada.
- **Límite del motor:** sortea el ADL igual en toda caída ≥ 30 %. Los dos reales ocurrieron en caídas de 67 y 91 %, así que la
  pérdida del ADL puede estar subestimada. El +1,29 no es una predicción: lo real sin suerte fue −3,88 %/mes por BULLA.
- **Sizing por consenso:** ordena (≥ 6: 2,29 % por op; ≤ 5: 1,47), pero a igual capital aporta 0,08 pp por op. El +24 % de su
  informe es casi todo apostar más. En vivo (2026-11-26 → 12-27, 1.657 filas) el tramo 8–9 cumplió solo 12 %.
- **Acciones:** a 2x–10x el leverage del short suma ≤ 0,05 pp. Préstamo de USDT al 3,9 % anual frente a 3–4 % neto por operación:
  apalancar el spot no suma. Simple Earn (> 200 USD) paga 1,56 % anual, ~0,13 %/mes.
- Capacidad con el motor corregido: solo Alpha 1,08 / 0,42 / 0,21 %/mes a ≤ 10 k / 10–50 k / ≥ 100 k.

## Estrategias nuevas, cola Alpha y recalibración (2026-12-28, rama `feat/estrategias-20261228`)

Pre-registro `reports/prereg_estrategias_20261228.md`. Datos renovados hasta 2026-12-28 (`scripts/refresh_data.py`).
Q = desde 2026-10-01; C = antes. **Cifras de cola y cartera con el motor anterior: ver la sección previa.**

| Estudio | Resultado | Decisión |
|---|---|---|
| Cola Alpha (`tail_hazard_study`) | Base en Q: −0,84 (5 k) y −1,13 %/mes (10 k). H1 castigo: caída en Q 20→4 %, pero −0,31 / −0,17 pp en C | Ninguna pasa |
| Modelo (`ml_recalib_study`) | M2–M4 suben el IC de 0,667 a 0,69–0,71 en Q, pero la cartera rinde 0,04–0,21 pp menos | Se mantiene 20261009 |
| Score (M1) | 31,1 % de filas ≥ 70 (esperado 30); recalibrado, 38,0 | No se recalibra |
| Acciones tokenizadas (`equity_carry_study`) | −0,41 a −0,18 %/mes; mejor caso con dividendos neutros y comisión 0: +0,10 | No pasa (gate 0,4) |
| Tendencia, guías (`trend_study`, 24 variantes) | Mejor Sharpe 0,22 en 2025–2026; bruto 0,36 y los costos quitan 0,2 | No pasa (gate 0,8) |
| Carry inverso, tasa histórica (`reverse_carry_study --hist`) | +1,67 %/mes [0,85; 2,57], 75 % de trimestres; con préstamo limitado, +0,64 a +1,27 | Pasa lo histórico → registro sin órdenes |
| Cartera (`portfolio_mix_study`) | Solo Alpha: 0,92 %/mes a ≤ 10 k, 0,36 a 10–50 k, 0,18 a ≥ 100 k; en Q, negativo | Sin `allocator` |

- **¿Qué anticipa la cola?** AUC de una caída ≥ 30 % en 4 h en los 7 d siguientes (Q, 1.463 eventos): logística 0,80,
  funding 0,72, `rng24` 0,71, `vol7` 0,69. El 3 % de mayor riesgo sufre ADL en el 44–49 % de las operaciones.
- **BULLA explica toda la pérdida simulada de Q**: −39,6 puntos frente a +14,1 del resto. H1 no la evita: también entra
  una vez (−44 %). El riesgo es de **concentración y reentrada** en el mismo token, no de un filtro por operación.
- El motor v2 con los datos nuevos **ya ve la cola real** (antes no calibraba): incluye diciembre y las operaciones
  abiertas, valoradas a mercado.
- Brecha real sin suerte: motor +1,08, trades normales +0,57, colas −4,45, total −3,88 %/mes sobre lo desplegado (21 trades).
- Correcciones: el label salía al 2.º pago (producción usa el 3.º); la purga de 16 d filtraba labels de hasta 30 d; las
  entradas recientes sin salida se descartaban (censura).
- Dividendos: el corto los paga en el funding (EWY −11,57 % el 2026-12-15 01:00 UTC) y el token los recibe fuera del precio.
- Préstamo de margin: historial de tasas desde 2024 e inventario son públicos (`exchanges/margin_recorder.py`). El
  2026-12-28, 9 de 26 señales tenían ≥ 1.000 USD prestables; con interés > 0,2 %/día, solo el 20 % de los activos.
- Comisiones: la mediana real de ida y vuelta en perp ya ronda 0,10 % del nocional; pagar con BNB ahorraría ≤ 0,01 pp.

## PIEVERSE #64: ganancia de suerte por un pool distorsionado (2026-12-28, rama `feat/position-forensics`)

- +286,21 USDT netos, **reales** (cuadran con el recibo BSC y con Binance): +27,8 de la estrategia y +258,4 de suerte.
- Una compra de 9.297 USDT llevó un pool de ~4,5 a 13,64; un bot llenó la venta límite del seguro a 6,41 y revendió.
  El perp no se movió. No es señal de estrategia: excluirla al medir rendimiento (`gap_study.classify` → «suerte»).
- Queda `scripts/position_forensics.py --pos N --railway` (skill `forense-posicion`). Informe:
  `reports/position_64_pieverse_20261228.md`.

## Informe del inversor: rentabilidad sobre el capital inicial (2026-12-28, rama `feat/position-forensics`)

- **Base** (`portfolio/reports.py`): neto del mes / capital al cierre del día anterior al 1; antes, el promedio del mes.
  Sin registro previo → el más cercano, marcado estimado. El año encadena los meses. Dic (parcial): user 5 +1.36 %,
  user 2 −11.15 %, user 4 +1.05 %.
- **Aportes y retiros** no se registran: si el capital cambia > 5 % sin explicarse por la ganancia, el informe avisa y
  no ajusta. No se estiman por saltos del capital diario: también los causan los cierres parciales (user 5, 5–10 dic).
- **Dato erróneo**: posición manual #3 (M, Bitget, user 2) con un cobro de +22,388 USD sobre 700; daba +1,255 % en el
  año. El informe descarta pagos > 10 % del capital de la posición y lo indica. La fila sigue en la DB.
- **Excepcionales**: precio ≥ +20 % del capital (`portfolio/returns.py:LUCK_PCT`, única definición). Se señalan en el
  informe; `live_performance`, `ml_health` y `ops_review_report` muestran el total con y sin ellas. Dic: APR −31 % con
  PIEVERSE, −96 % sin ella.
- La referencia «1.7–6.7 % mensual, típico ~3 %» del PDF se cambió por la vigente: simulación ~1.4 %, real normal ~0.5 %.
- `ops_review --fetch chain`: el RPC público agotó su cuota y ninguno de los 13 gratuitos probados sirve logs
  históricos. Las 22 ventanas ya están en caché, así que termina sin red; para nuevas, `BSC_LOGS_RPC_URL`.

## Rentabilidad v2 (2026-12-13, rama `feat/profit-v2-20261213`)

Pre-registros: `reports/prereg_profit_v2_20261213.md` (motor, consenso, monto, Earn) y
`reports/prereg_extremes_20261213.md` (extremos, carry inverso).

- **Motor v2** (`scripts/engine_v2.py --fetch/--fetch-dec/--calibrate/--run/--report` → `reports/engine_v2_20261213.md`):
  - universo: 117 tokens Alpha BSC con perp y candidatos p_prod > 0 (incluye deslistados); 93 con velas;
    2025-10 → 2026-11;
  - ADL en `_exec_engine.protect`: caída ≥ D desde el máximo de 4 h con el short en ganancia → short cerrado a ese
    precio y spot vendido en 4 tramos sin pausa (caso 5);
  - chequeo: D = None, mismos 24 tokens → 2.16 % por op vs 2.19 % del motor v1 (reproduce);
  - base 10k: D — 1.66, D 0.3 2.14, D 0.4 1.86, D 0.5 1.99 %/mes; colas ≤ −4 % de 1.4 a 3.5 % de las ops; ADL de
    2.4 a 15 %;
  - calibración (9 trades reales): real −6.95 % medio, motor −2.17 (sin ADL) / −3.95 (D 0.4) / −1.11 (D 0.4 + rebalanceo).
    BULLA hist 62 (#67) real −33.8 → motor −39.0 sin rebalanceo ✓; hist 63 (#68) real −28.5 → mejor −14.6 ✗.
    **No pasa** el criterio (±30 %). El motor subestima la cola: los estudios sobre él son indicativos;
  - D1 régimen: sin dependencia del funding medio del mercado (terciles 1.7/0.8/1.5 %/mes sin ADL). La brecha de
    utilización es operativa (real 78 %, motor 95 %), no de mercado.
- **Consenso y monto** (`scripts/consensus_sizing_study.py --d 0.4` → `reports/consensus_sizing_study_20261213.md`):
  - v1 en el motor v2: tramo 8.5–10 media 2.43 % por op, p1 −15.3 %, ADL 8.3 %; ≤ 4: 1.45 %, p1 −9.4 %;
  - v2 walk-forward (label neto del motor; |IC| ≥ 0.03, signo ≥ 75 %): votan p_prod+, relw−, daily+, rng24−, vol7−
    (la vol pasa a votar en contra). Cartera 5k/10k +0.01/+0.04 pp, DD menor, p1 algo mejor; solo 2 trimestres de
    test → no pasa el gate (≥ 3/4). Se mantiene v1;
  - C1 óptimo por costo = B0 (el tope del cupo siempre manda); C2 presupuesto de cola −0.16 pp; C3 −0.16 pp. No pasan.
- **Simple Earn USDT**: 4.17 % solo hasta 200 USDT, después 1.17 % APR → ≈ 0.03 pp/mes con 22 % ocioso. No pasa (≥ 0.10).
- **Extremos** (`scripts/extremes_study.py` → `reports/extremes_study_20261213.md`): 4,121 días-símbolo, 522 perps.
  - Día 1: mediana −0.2/−1.3/−1.7/−6.0 % a 1/3/7/14 d; MFE14 +20 %, MAE14 −20 %; P(+30 antes de −15) 19 %.
  - L1/L2/L3 (long) test −0.9/−0.6/−0.8 % por evento; S1–S3 (short) ≈ 0, IC cruza 0. Ninguna pasa.
- **Carry inverso** (`scripts/reverse_carry_study.py` → `reports/reverse_carry_study_20261213.md`): 6,523 ops, 340
  símbolos con margin; cobra 1.46 %, interés 0.99 % (tasa pública VIP 0 **actual**), basis +0.17 %, neto 0.34 % por op,
  IC [0.22, 0.47]; cartera 5 cupos +1.40 %/mes, 22/35 meses +, p10 −1.50; meses de funding bajo +1.68. **Pasa**, pero
  con interés ×2 → −1.19 %/mes. Pendiente: tasas y disponibilidad de préstamo en vivo antes de un modo nuevo.


## Brecha backtest → real y palancas de cola (2026-12-13, rama `feat/profitability-20261213`)

`scripts/gap_study.py` (cachés `cache/ops_review/db.pkl` y `cache/profit_study_signals.pkl`, sin red) →
`reports/gap_study_20261213.md`. Trades auto cerrados desde 2026-10-20 con capital > 200 USD: 20.

Cascada en %/mes sobre el capital desplegado, a 1x:

| Paso | %/mes |
|---|---|
| Motor (prod) | +1.35 |
| Δ funding | −0.10 |
| Δ precio + fees | −0.75 |
| **Trades normales** | **+0.50** (12 trades) |
| Δ colas | −5.37 (7 trades, −528 USD) |
| **Real sin la suerte de JCT** | **−4.87** |

- Utilización ponderada: 78 %. Usuario 2: 31 %, comparte cuenta con el 4.
- Funding de entrada ≥ 0.10 % por período: 4 trades, 3 colas, −462 USD. El resto: 15 trades, −24 USD.
- Basis de los trades normales (mediana):

  | Periodo | Entrada | Salida | Precio (% del capital) |
  |---|---|---|---|
  | Antes del 20-nov | −0.19 | +0.40 | −0.32 |
  | Después | +0.12 | +0.21 | −0.20 |

  La espera de entrada ya corrigió la mayor parte.
- Los cierres manuales de trades normales se hicieron con funding positivo en el piso (~0.005 % por período).

**Palancas** (pre-registro `reports/prereg_20261213.md`, commit previo) → `scripts/tail_filter_study.py` →
`reports/tail_filter_study_20261213.md`. Base: B, a 2.13/2.21 %/mes con 5k/10k.

| Variante | Δ %/mes (5k / 10k) | Resultado |
|---|---|---|
| F1a funding < 0.30 %/d | −0.32 / −0.49 | falla |
| F1b funding < 0.50 %/d | −0.38 / −0.40 | falla |
| F2 vol7 | −0.04 a −0.35 | falla |
| F3a rng24 ≤ 33.2 | +0.08 / +0.05 | solo 2/4 trimestres → no pasa |
| S1 tamaño 0.5× | −0.64 / −0.44 | falla |
| C8 8 cupos | −0.39 / −0.45 | falla |

**Ninguna pasa → sin cambio de código.**

- **Por qué el motor no lo ve**: no modela ADL. En un desplome el short gana y cubre el spot, mientras que en la
  realidad Binance cierra el short y el spot queda desnudo con el on-chain ~30 % debajo (BULLA).
- Además, su universo (24 tokens con velas 1m) no incluye BULLA, TAC, TRADOOR, LIGHT, PIEVERSE ni VELVET.
- En el motor, el funding alto es lo más rentable (+3.6 % por operación en ≥ 1 %/día).
- **Siguiente paso**:
  - modelar ADL en `_exec_engine.lifecycle` (desplome ≥ X % en ventana corta → short cerrado al perp, spot vendido
    con `fast` al on-chain);
  - bajar velas 1m de los tokens nuevos (`exec_study --fetch`);
  - re-correr F1 con el mismo pre-registro.

  Alternativa sin backtest (decisión de riesgo del usuario): tope de exposición conjunta por token con funding
  extremo (BULLA estuvo en dos usuarios a la vez).
- Fuera de este ciclo, con motivo en el pre-registro: leverage 2x, selección, tenencia, utilización.

## BULLA #67/#68: desplome, ADL y spot desnudo (2026-12-11, rama `fix/bulla-adl-20261211`)

`reports/bulla_adl_20261211.md`. 12-05 04–08 UTC BULLA cayó ~90 %; a las 05:59:36 Binance cerró ambos shorts por
**ADL** (fee 0, "maker", a ~0.0405, sobre el mercado). #68 (user 5): el cierre armado vendió el spot desnudo cada
10 min (0.0277 → 0.0071) y el 4.º tramo no se reintentó (2,432 BULLA sueltos). #67 (user 2): solo alertas; el usuario
vendió a mano el 12-09 (48.75 USDT) y la DB quedó `active`. Neto real ≈ −203 (#67) y ≈ −243 (#68).
- **No es el rebalanceo** (vendió con basis +8.6/+15.9 % en la mecha del 12-04, −20/−59, pero ahorró ≈ +85/+64 en el
  desplome) **ni el modelo** (funding cobrado = predicho). Es la cola Alpha: ADL + spot desnudo en caída.
- Fixes: reintento del tramo desnudo por `SwapReverted` (`_naked_swap`); short ido con el precio bajo la entrada →
  venta sin pausas (`_falling_naked`, `naked_exit(fast=True)`) y el vigilante la lanza **siempre** (`trigger: "adl"`,
  sin `AUTO_UNWIND_ON_LIQ`; decisión del usuario). `settle_position.py --fills [--spot-tx H]` liquida sin SL llenado.
- Guarda de basis del rebalanceo **no pasa** (`profit_study.py --guard` → `reports/rebalance_basis_guard_20261211.md`,
  criterio pre-registrado, base R2 60 % de prod): 1x Δ +0.01 pp (IC [−0.005, +0.033] o 3/5 trimestres), 2x
  −0.02/−0.03 pp. El rebalanceo queda igual; no repetir con umbrales 1–4 %. Hipótesis abiertas: funding extremo Alpha como señal de colapso; monitorear `adlQuantile`.
- **Modelo: no re-entrenar** (`reports/ml_health_20261211.md`): IC 0.80 vs 0.68 heurístico, uplift +0.12
  [+0.11, +0.13] OOS purgado, sin degradación semanal; alerta: PSI de `volume` 0.32. `live_performance_20261211.md`:
  predicho 44.0 % vs funding 35.8 % (ponderado), brecha de ejecución (precio) 31 pp. Próximo chequeo ~2026-12-26.

## Consenso calibrado contra el éxito real (2026-11-26, rama `feat/consensus-calibrated`)

Pedido: que consenso k signifique "en k×10 % de los casos parecidos se cumplió lo esperado". Éxito = APR neto
realizado (salida al 3.er pago ≤ 0, tope 30 d; costo Alpha 0.41 % fees + 0.70 % precio real, CEX 0.30 %) ≥
APR neto predicho. `scripts/consensus_study.py` → `reports/consensus_study_20261126.md` (+ `_cal180`): analistas
por deciles → pool logit L2 → Venn-Abers inductivo (Satopää 2016; Vovk & Petej 2014), HistGB como techo,
walk-forward mensual con purga 31 d, 12 meses, señales de 365 d (`signals_dataset.py --days 365`).
- **No pasa → no se exporta tabla v2; el consenso vigente queda igual.** B peor que la tasa base (ΔBrier
  +0.0064, ECE 0.116); con 180 d de calibración (post-hoc) +2.6 % BSS y falla con el motor.
- **Causa**: el modelo está sobre-disperso (decil alto predice 45.7 % → rinde 31.1 %; bajo 1.2 % → 4.5 %), así
  que cumplir lo predicho cae de 61 % a 29 % del quintil bajo al alto y depende del régimen del mes. Tasa base
  44 %. El consenso vigente sí ordena cuánto rinde (APR real 7.0 → 20.8 %, gana 72 → 91 %) y su sizing gana
  (32.4 vs 25.9 % anual). El consenso vigente **no** ordena la P de cumplir (su isotónica queda plana).
- Descartados: `hit7` (acierto reciente del modelo) y Δmultitud 14 d — fuertes este año, nulos el anterior;
  `basis_chg_24h` por paridad (ρ 0.59 en `signals_dataset --check`).
- **Censura**: filas sin 30 d de horizonte observable se excluyen (sin eso el último mes da éxito 2 %); el mismo
  sesgo afecta los hold-out de `ml_v2`/`confidence_study`.
- **Registro en vivo** (nuevo): `market_feature_snapshots.model_prediction/rel_width/consensus/consensus_p/
  consensus_version` = lo que la UI mostró esa hora (worker `_shown_values`, COALESCE en el upsert; 120 d);
  `auto_open` guarda `entry_consensus`. `scripts/consensus_live.py` (solo lectura) → diagrama de confiabilidad
  en vivo; primer chequeo ≈ 2027-01-05. (`score_snapshots` se recorta a 30 filas/par: no sirve para esto.)
- **Recalibrar la cifra "APR esperado" tampoco pasa** (`scripts/apr_calibration_study.py` →
  `reports/apr_calibration_20261126.md`; mapa monótono p_prod → mediana del APR real, 20 cuantiles + PAVA, WF
  mensual 12 m). M2 (mapa por venue Alpha/CEX) pasa pinball (−0.31 [−0.42, −0.20], 5/5 trimestres) y calibración
  (cumple 48.5 %, deciles 45–53 % vs 61 → 28 % del vigente), pero **falla con el motor**: en los 25 tokens Alpha
  del motor lo mostrado se cumple 67 % (63 % aun con el costo fijo) → esos tokens líquidos rinden más que el Alpha
  medio y el mapa los subestimaría. No se exporta; la UI sigue mostrando `model_prediction`. Hipótesis por
  pre-registrar: mapa por venue × liquidez/costo del token.
- Tests: `tests/test_consensus_calibration.py`, `tests/test_market_features.py::test_worker_guarda_lo_mostrado`.

## Revisión de la operación real (2026-11-24, rama `feat/ops-review`)

`scripts/ops_review.py --fetch db|binance|chain [--railway]` (solo lectura: DB, `userTrades`/`income` de Binance con
las keys de cada usuario, transferencias BEP-20 de las wallets manuales vía RPC NodeReal de chainlist en ventanas de
±3 h; `OPS_MANUAL_WALLETS` en `.env`) → `cache/ops_review/` (privado, gitignored); `scripts/ops_review_report.py` →
`reports/ops_review_20261124.md`. Usuarios 2 y 4 comparten la misma cuenta Binance.
- **Cubrir con el mismo USDT (era manual) vs la misma cantidad (API): no cambiar.** Cantidad − USDT = −b₀·(r − 1):
  solo un delta residual de b₀; ambas pagan igual la basis de entrada y de salida. 10 manuales reconstruidos:
  delta −11.8 USD; backtest 25,855 operaciones: Δ +0.010 pp, 3/5 trimestres → no pasa. El bot de Binance cubre por
  cantidad. El motor (`_exec_engine`) valúa como USDT igual; prod opera cantidad igual (indiferente).
- **La basis en la era manual existía pero no se medía** (`price_pnl` vacío; funding de la DB estimado 411 vs 391
  real). Costo de precio por operación similar en ambas eras (~0.6–0.8 % del nocional, sobre todo **basis de
  salida**). La era manual rindió más (2.2 %/mes sin el trade afortunado ESPORTS #33) por **funding ~1.7× mayor**
  (0.19 vs 0.11 %/día del nocional) y **tenencias el doble** (21 vs 10 d).
- **caoviedor (user 5)**: funding +1.55 %/mes, fees −0.14, precio −0.87 → +0.53 %/mes; 62 % de la pérdida de precio
  es el SL de ARIA a 2x. 3 %/mes no es alcanzable a 1x en este régimen.
- **Espera de basis**: entre la lectura que dispara y el llenado la basis cae −0.37 pp (n=5); la basis horaria
  revierte (≥ 0.25 % con media 0.65 → 0.38 la hora siguiente). Reloj del settlement: sin efecto (descartado).
  Pendiente: registrar cada lectura del probe (hoy `progress_json` se pisa) y revisar `FIRE_BASIS_MARGIN`
  (permite ejecutar hasta θ − 0.25). ρ sigue sin medirse (ningún tramo guardó `recovery` utilizable).
- La caché de velas 1m (`cache/binance/klines1m`) ya no está en disco: `exec_study --fetch` la re-baja.
- Tests: `tests/test_ops_review.py`.

**Decisión (2026-11-24): sin cambios de estrategia.** Se mantienen la espera de entrada (θ 0.25 / 6 h) y de
salida (θ 0 / 48 h), el leverage libre en Alpha (decisión del usuario) y los umbrales fijos (el perfil o umbral por
token se descartó: el token mediano alcanza 0.25 % en 6 h el 79 % de las veces; los jobs reales dispararon en
< 20 min; lo lento son las salidas). Sí se arreglaron dos bugs y se instrumentó la espera:
- **El ticker de Binance futuros no trae bid/ask.** `trade_executor._top_of_book` caía a `last`, así que el
  `BasisProbe` leía la basis sobre `last` y no sobre el bid/ask. En `BscSpotLeg`, además, `pb = 0` apagaba la guarda
  por tramo `ONCHAIN_MAX_BASIS`, `_perp_ref` quedaba en `None` y `recovery_tick` guardaba `None` (ρ nunca se midió).
  Ahora `trade_executor.book_bid_ask` (bookTicker → libro) da el bid/ask. Efecto: las lecturas del probe bajan
  ~½ spread (más conservadoras) y la guarda por tramo vuelve a actuar.
- **Lecturas de la espera**: `progress_json.reads` y, al disparar, `params.wait_reads` (últimas `MAX_WAIT_READS` =
  500) + `params.first_read` (la lectura al pedir). `ops_review_report.jobs_table` las muestra (`at_request`,
  `wait_max`); `execution_decomp` usa `perp_ref` por tramo.

**Regla pre-registrada** (evaluar con ≥ 20 ejecuciones instrumentadas o el 2027-01-15, lo que ocurra primero;
`ops_review --fetch db` + `execution_decomp.py` + informe):
- Entradas: se mantiene la espera si la basis realizada de los jobs con espera supera a `first_read` menos la caída
  media medida, con IC 95 % bootstrap > 0. Si no, se ejecuta al pedir. Si la caída disparo → primer tramo es
  ≤ −0.15 pp en la mediana, `FIRE_BASIS_MARGIN` pasa de 0.25 a 0.10.
- Salidas: se mantiene la espera de 48 h si la basis realizada supera en ≥ 0.10 pp a `first_read`, neta del funding
  de la espera. Si no, la espera de salida se acorta a 6 h.
- Pausa entre tramos: con ≥ 10 tramos con ρ medido se aplica la regla de "Metodología de ejecución" (ρ ≈ 1 → 45 s).

**Modelo: no re-entrenar todavía.** Chequeo el **2026-12-02**: `binance_dataset.py`, `ml_health.py
--refresh-cache`, `ml_v2.py --refresh`, `live_performance.py`. Se promueve solo si pasa el gate (WF y hold-out).

## Pérdida por operación y meta mensual (2026-11-17, rama `feat/profit-per-trade`)

`scripts/profit_study.py` (motor `_exec_engine`, entradas = candidatos del modelo con `p_prod > 0` en 25 tokens Alpha,
salida por regla de funding, gas, rebalanceo spot→margen, cartera por usuario) → `reports/profit_study_20261117.md`
y `_cartera.md`. Calibrado vs 10 trades reales (|error| basis 0.32 pp entrada, sin sesgo).
- **La pérdida real vino de cerrar pronto** (mediana 3.6 d) y de entrar con basis negativo (antes del 10-nov):
  salida a los 3 d = +0.07 % por operación / ~1.1 %/mes; con la regla = +1.65 % / ~2.0 %/mes a 1x.
- Adoptado: `CLOSE_SUGGESTED` y `position_verdict` al **tercer settlement sin cobrar** (`scanner/worker.py:settled_rates`,
  `CLOSE_NEG_SETTLED`), salida paciente **basis ≥ 0 hasta 48 h** (`PATIENT_EXIT_*`), aviso de cierre prematuro en el
  diálogo de cierre (`app.js:earlyCloseWarning`).
- No pasan / no repetir: toma de ganancia por convergencia (−1.5 pp), θ de entrada 0.5–0.75, un solo swap, 100 USD/min,
  filtrar por costo esperado (las excluidas ganan +1.1 %), leverage sin rebalanceo (SL 40–51 %).
- Pendiente con potencial: **rebalanceo spot → margen** (vender la ganancia del spot, depositar en futuros, recomprar la
  misma fracción del short): SL 22 % → 1–4 %, p5 −1.16 → 0.00, 2x ≈ 2.3 %/mes (2k–10k USD). No pasa el criterio de
  media (IC cruza 0); requiere implementar y validar con montos chicos. Tramos 100 USD / 5 min (+0.05 pp) esperan ρ real.
  Fricción medida (2x, 60 % del camino): cada rebalanceo vende ~20 % del nocional y cuesta 0.05 % del nocional (pool +
  perp + gas); el basis perp−spot al rebalancear es +0.33 % mediano (pump: el on-chain va detrás) y bloquea ~0.16 pp
  por operación. Total ≈ 0.28 pp por operación rebalanceada vs +1.4 pp de SL evitados. **La variable crítica es la
  latencia del depósito BSC → margen**: 3 min +0.24 pp vs 1x, 15 min +0.10, 45 min −0.23 (peor que 1x). El capital
  queda en Binance al cerrar: volver a la wallet BSC requiere retiro (las keys no lo permiten → manual).
- Meta: 2.5 % mensual sostenido no se alcanza a 1x (~2.0 %); 5 % no aparece en ninguna configuración.

## Reglas del piloto LLM y botones de Telegram (2026-11-18, rama `feat/signals-telegram`)

- **Reglas deterministas del LLM: no pasan** (`python -u scripts/profit_study.py --signals [--reuse]` →
  `reports/signal_rules_study_20261118.md`, base = política de prod, 13 meses, criterio fijado antes). Salida X4
  (basis de venta ≥ +0.2/+0.3/+0.5 y funding en el piso 1 o 3 pagos) pierde 0.8–1.6 pp por operación (0/5 trimestres):
  corta posiciones que cobran hasta el tope de 30 d; la rotación no compensa. Filtro de entrada E5 (fracción de 24 h
  con basis ≥ θ ≥ 30/50/70 %) separa candidatos (entran 96 % vs 69 %, +2.45 vs +1.32 %) pero no mejora la cartera.
  Paridad horario (prod) vs 1m: ρ 0.87. Hipótesis abierta: usar la fracción para **ordenar** (pre-registrar criterio).
  Reglas puras en `analysis/signals.py` (solo backtest; no usar en prod sin que una variante pase). El +0.1–0.4 pp/mes
  del LLM sin la mecha de TA es consistente con ruido → **no LLM en prod**.
- **Botones de Telegram** (`notifications/tg_actions.py`, opt-in `user_configs.tg_actions_enabled` en Config): al
  activarlos se registra el webhook del bot del usuario en `PUBLIC_BASE_URL/api/tg/hook/<uid>` (secret_token
  aleatorio; se guarda su sha256 en `tg_webhook_secret_hash`; `allowed_updates=callback_query`). El webhook valida
  secreto + `chat.id`, y la señal (`user_signals`) pasa `pending → accepted` de forma atómica (doble clic = una
  acción). `CLOSE_SUGGESTED` de posiciones auto/importadas lleva "Cerrar (espera basis ≥ 0)" (vence en 8 h) →
  `routes._start_close` (mismo camino que el botón del dashboard: job `armed` con θx 0.00/48 h). Señal no enviada
  (dedup) se borra. `_send_telegram` acepta `reply_markup` y devuelve `message_id`.
- **Rebalanceo automático + aviso** (decisión del usuario: la latencia decide): `REBALANCED`/`REBALANCE_FAILED` llevan
  botón "Pausar/Reanudar rebalanceo" → `user_configs.rebalance_paused` (también en Config); `_maybe_rebalance` lo
  respeta. Sin aviso previo (sumaría latencia). Habilitar `REBALANCE_ENABLED=1` solo tras medir latencia ≤ 15 min.
- Tests: `tests/test_tg_actions.py`, `tests/test_signals.py`, caso pausa en `tests/test_rebalance.py`.

## Piloto Claude como decisor (2026-11-18, `scripts/llm_policy_study.py`, `reports/llm_policy_pilot_20261118.md`)

Opus 5.5 vía `claude -p` (suscripción; `LLM_CLAUDE_BIN` = CLI ≥ 2.1.280; con Kaspersky usar su CA en
`NODE_EXTRA_CA_CERTS`) decide entradas/tamaño/salidas cada día sobre el mismo motor; cortado en 64 días por límites
de uso. Sin la mecha on-chain de TA (+348 USD de suerte): LLM +2.06 %/mes vs P0 +1.85 (Δ +0.10, IC [−0.41, +0.57]),
vs P0d mismo reloj +0.39 (P 85 %); LLM+ML no mejora (p5 −1.06). Ventaja = rota más y sale cuando el basis de venta es
favorable → **probar esa regla determinista en `profit_study` antes que un LLM en prod** (~0.06 USD/decisión API).

## Rentabilidad real e informes mensuales (2026-11-17, rama `feat/returns-reports-model`)

- **Rentabilidad real sobre capital total** (`portfolio/returns.py`): `capital_used` = spot + margen (a 1x la mitad
  compra spot; solo `exposure` cobra funding). ROC = neto / capital; anual = ROC × 365 / días. Activas
  (`/api/positions`): `net_mtm` = funding − fees (entrada + salida est.) + precio realizado + **no realizado a mercado**
  (`spot_qty·(spot_now − spot_entry) + perp_qty·(perp_entry − perp_now)`, spot = perp / (1 + último `basis_pct` de
  `market_feature_snapshots` ≤ 3 h); sin basis → spot ≈ perp y `mtm_approx`). Cerradas: `real_roc_pct`/`real_apr_pct`
  en `_hist_to_dict`. UI: "Rent. real" en la tarjeta, junto al neto del historial y en el CSV.
- **Informe mensual por inversor** (cada usuario = un inversor): pestaña "Informes" → `GET /api/reports/months`,
  `GET /api/reports/monthly?month=YYYY-MM` (`portfolio/reports.py`). Funding por fecha de cada pago de
  `user_positions.payments_json` (las cerradas conservan la fila; residuo vs historial → mes de cierre), fee de
  entrada al mes de apertura y de salida al de cierre, PnL de precio al cierre. Capital = promedio diario de
  `user_capital_daily` (lo escribe `account_sync._record_capital` cada hora para todos los usuarios); días sin fila →
  registro más cercano (`estimated`); sin ningún registro → capital desplegado. Expectativa 30 d = Σ
  `position_outlook.pred`·`exposure` de las abiertas. `user_history.position_id` nuevo (filas viejas: símbolo +
  `closed_at` ±10 min). PDF en el cliente: jsPDF 2.5.2 + autotable 3.8.4 (jsDelivr, carga bajo demanda), una A4.
- Tests: `tests/test_returns.py`.

**¿Re-entrenar? No (2026-11-17).** `reports/ml_health_20261117.md`: el modelo 20261009 sigue sano fuera de muestra
(IC 0.79 vs 0.67 del heurístico, uplift +0.12, sin degradación semanal, PSI máx 0.18). `scripts/ml_v2.py --refresh`
(dataset hasta 2026-11-17; variantes nuevas `E_3m` y `E_rw` = peso por recencia, vida media 90 d; gate y
`--export VARIANTE` añadidos) → `reports/ml_v2_20261117.md`: **ninguna variante pasa** (WF y hold-out > vigente).
El hold-out (18-oct → 17-nov) rinde 1.7 % anual simulado para el vigente y −6.7 % para "tasa vigente": el último mes
fue flojo para la estrategia (sesgo: el label H30 del último mes solo incluye salidas ya ocurridas).
`scripts/live_performance.py` → `reports/live_performance_20261117.md`: en los trades auto **el funding cobrado (46 %
APR sobre nocional) supera lo predicho (40.8 %)**; la brecha es de ejecución: PnL de precio −40 pp (KOMA, AIN, ARIA,
ZEST: SL/basis/slippage). Top-decil del funding sin compresión (0.134 → 0.142 %/día); bajan los pares ≥ 0.03 %/día
(266 → 213). Palanca: ejecución/basis de salida y riesgo de SL en Alpha, no el modelo. Re-correr ambos en ~15 d.

## Rebalanceo spot → margen (2026-11-17, rama `feat/rebalance-margin`, flag apagado)

Variante R2 de `reports/profit_study_20261117.md` (eventos de SL 22 % → 1–4 %, p5 −1.16 → 0.00; habilita 2x ≈ 2.3 %/mes).
- **Disparo** (`execution/protection.py:_maybe_rebalance`, solo `REBALANCE_ENABLED=1`): mark ≥ ancla +
  `REBALANCE_FRACTION` (0.6) · (SL − ancla); ancla = `protection_json.anchor` o la entrada. Cooldown 30 min
  (`rebalance_at`), venta mínima 10 USD, f ≤ 0.5.
- **Job `rebalance`** (`execution/rebalance.py`): (1) `execute_close` sobre la fracción f = 1 − ancla/mark (vende spot
  y recompra el mismo tanto del short, pareado; la recompra ya aleja la liquidación) → `_apply_partial_close`;
  (2) seguros con ancla = precio de recompra; (3) BSC: USDT de la wallet → dirección de depósito Binance
  (`BinanceAccount.deposit_address/wait_deposit`, timeout 20 min); (4) spot→futuros (`transfer_usdt`) y
  `add_isolated_margin`; (5) seguros re-anclados sobre la liquidación final. Agregar TODO lo vendido como margen
  re-ancla la liquidación exacta del estudio: liq = p·(1 + 1/L)/(1 + mmr).
- Fallo en (3)/(4): la posición queda más segura (short reducido) y el USDT en wallet/tránsito → alerta
  `REBALANCE_FAILED` para terminar a mano. Cada intento queda en `payments_json` (`kind: "rebalance"`, tiempos por
  etapa y `latency_s`). Tras reinicio no se repite (queued → cancelled, running → interrupted + alerta).
- **No necesita IP fija**: depositar y Universal Transfer funcionan con la key sin IP restrict. La IP fija (Railway Pro,
  decisión del usuario) solo hace falta para **retirar** de Binance a la wallet BSC (Fase B, pendiente).
- **Validación antes de habilitar**: `POST /api/positions/<id>/rebalance` `{fraction, confirm:true}` sobre una posición
  chica → medir latencia venta→margen. Si > 15 min no habilitar (el estudio pierde a 45 min). Alpha sigue en 1x hasta
  ≥ 5 rebalanceos reales.
- **Primera validación real (2026-12-02, job #58, FIGHT #66, user 2, 100 USD 1x, f 0.4)**: `done` en 94 s;
  venta→margen **45 s** (envío BSC → crédito Binance 31 s); 19.93 USD vendidos, 19.92 al margen; costo 0.07 USD
  (fees 0.024 + precio −0.042). Piernas 1,135.2 / 1,135 (short real 1,135), sin drift. El primer swap revirtió en la
  simulación y se recotizó (normal). La tarjeta muestra "Short real" del snapshot (sync 5 min): tras rebalancear
  puede verse el short viejo hasta el próximo sync. → latencia ≪ 15 min: se puede habilitar `REBALANCE_ENABLED=1`.
- **Reproducción con los SL reales (2026-11-26, velas MARK 1m, latencia 15 min)**: BULLA #61 (1x, SL a 0.06153 llenó
  0.06304, precio −23.5 USD): un rebalanceo a las 12:15 UTC (MARK 0.0512, f 30 %, ~220 USD de spot) sube la liq de
  0.0680 a 0.0763 **sin** el depósito y a 0.0975 con él (SL 0.0883) → el pico de 0.06416 no lo toca. ARIA #56 (2x):
  3 rebalanceos (0.1886, 0.2274, 0.2741; f 17 % c/u) y sin SL hasta la MARK máx. 0.3206. La seguridad no depende de
  la latencia (la recompra del short va con la venta); el depósito solo devuelve el capital al margen.

## ¿Umbrales fijos o adaptativos? (2026-11-10, rama `feat/adaptive-sizing`)

Job #37 (JCT, posición #58): disparó con basis +0.34 % a tamaño de tramo y compró **de un golpe** 2,082 USD con 0.57 % de impacto → basis real −0.35 %, slippage 12.79 USD. Causa probable (el valor no se guardaba): `suggest_slices` trataba impacto 0/`None` como 1 tramo y, con el mercado cayendo, el mid leído antes quedó sobre el precio a tamaño completo.
- **Arreglo**: `_stable_impact` mide con dos cotizaciones completas alrededor del mid (deriva ≤ 0.1 %, 3 intentos); sin medición válida → `SLICE_MAX`. Los tramos evaluados al disparar son el mínimo a ejecutar (`fire_read.slices` → `min_slices`). `_fire_guard` re-cotiza antes del primer tramo: basis < θ − 0.25 (`FIRE_BASIS_MARGIN`) → `BASIS_GONE`, el job vuelve a `armed` sin operar y, al cerrar, antes de cancelar los seguros. Cierres forzados y spot desnudo exentos.
- **Medición de ρ**: cada tramo guarda `recovery` (mid y perp a 0/60/300/600 s) y el job `slices_plan` (tramos, impacto, basis previo, libro del perp). `scripts/execution_decomp.py` imprime ρ por token. **Con ρ = 1 todo cambia**: 2,100 USD fijos pasan de +6.75 a −3.65 USD por intento; solo ≤ 1,575 USD queda positivo. Tras ≥ 10 ejecuciones decidir la pausa: ρ ≈ 1 → reducir tamaños y volver a 45 s; ρ variable por token → pausa según recuperación medida.
- **θ adaptativo no sirve** (no repetir): con pausa 15 min, θ entre 0 y 0.25 rinde casi igual y 13 reglas según costo, impacto, σ del basis o funding no superan a 0.25 (mejor Δ +0.01 pp). La ventaja de θ alto en tamaños grandes venía de la pausa de 1 min. θ de salida: oráculo ≤ 0.02 pp.
- **Tamaño por token tampoco pasó** (`scripts/size_study.py`, `reports/size_study_20261110.md`): ni topes de impacto ni valor esperado cumplen el criterio; contra 2,100 USD fijos los topes pierden en el caso base (cartera 5 cupos: +1,485 a +1,833 vs +2,022) y solo ayudan si el costo real es mayor. No se implementó capital sugerido. Más cupos con posiciones menores dio más USD (8 cupos, tope 0.6 %: +3,082), pero no estaba en el criterio y una sola trayectoria es ruidosa (3,000 fijos: +280): hipótesis por probar. Re-correr con varias fotos de costo.

## Análisis de oportunidad: panel de analistas + gráficas (2026-11-06, rama `feat/opportunity-analysis`)

Pedido: dejar de ir a Coinglass para elegir y saber cuál oportunidad tiene más probabilidad de cumplirse.
- **Modal "Análisis"** por tarjeta (Binance spot_perp) → `GET /api/opportunities/<id>/analysis?capital=`
  (`analysis/opportunity_analysis.py`, caché 30 min por settlement, cada fuente opcional → `null`):
  funding liquidado (`fapiPublicGetFundingRate` 1000), precio perp vs spot 1h × 30 d (Alpha: VWAP 1h
  on-chain) + basis, OI USD y top L/S (`/futures/data` 1h), predicción en `score_snapshots`, rachas
  anteriores. Pestañas Resumen / Gráficas (Chart.js, eje del funding recortado a p2–p98) / Picos.
- **Panel de analistas** (`analysis/analysts.py`, tabla `models/analyst_table.json` de
  `scripts/analyst_study.py --export`): cada variable vota por terciles; **solo votan las que separan el
  APR realizado fuera de muestra** (|IC| ≥ 0.03 y signo estable ≥ 75 % de periodos, cortes no
  degenerados). Votan: modelo (+0.40), incertidumbre `relw` (−0.19), OI `log_oi_usd` (+0.17),
  `volatility_7d` (+0.10), edad de la racha (+0.04). **No separan**: basis, tendencia del basis, flujo de
  OI, top traders (contexto). Consenso 1–10 = media de votos ponderada por IC.
- **Hallazgo clave**: P(APR ≥ 5 %) es 85–94 % en todos los tramos → la probabilidad no discrimina; el
  consenso sí ordena **cuánto** rinde (APR mediano 13 % → 30 %). La UI muestra frecuencias reales
  (consenso y "análogos" = quintil de predicción × venue × ancho) con n de casos. Orden de la lista: el
  del modelo (ordenar por consenso no fue robusto). **Sizing**: consenso reemplaza a `relw`
  (1.25× ≥ 6 / 0.75× ≤ 5): 34.6 % vs 29.5 % anual, mejor en 5/5 trimestres (`size_by_consensus`).
- Lista: `scanner/worker.py:_attach_consensus` agrega `consensus`, `consensus_label`, `consensus_votes`,
  `consensus_med_apr`, `consensus_reach` y pisa `size_mult`; señales desde `market_feature_snapshots`
  (últimas 80 h). La edad de la racha solo en el modal (necesita historia larga) → el chip puede diferir
  un poco. Orden "Consenso" en la barra. IA: recibe `consenso/votos/hist` y ahora sí `lr` (antes vacío).
- **Señales con historia** (`scripts/signals_dataset.py --days 105`, ~22 min): OI y top L/S de
  data.binance.vision `futures/um/daily/metrics` (cada 5 min; columnas `sum_open_interest`,
  `sum_open_interest_value`, `sum_toptrader_long_short_ratio` = top L/S posición; el taker de vision
  es un punto de 5 min → no se usa), basis de velas 1h (CEX cierres; Alpha VWAP on-chain). Features
  diarios en `analysis/signal_features.py` (mismo código offline/prod). Paridad `--check` vs prod:
  ρ 0.93–1.00 salvo `basis_chg_24h` 0.66 (no usarla).
- **Modelo v3 con señales** (`scripts/ml_v3_signals.py`, `reports/ml_v3_signals_20261106.md`): mejor en
  WF (IC 0.532 vs 0.503, 177 vs 158 USD) pero peor en hold-out de 2 semanas con 4–6 trades → **no se
  exporta**. Re-probar con ≥ 6 meses (`signals_dataset.py --days 200`). Reporte de analistas:
  `reports/analyst_study_20261106.md`. Re-exportar la tabla junto al loop de `ml_v2`.

## Confianza por oportunidad (2026-10-30, rama `feat/opportunity-confidence`)

Problema: en los picks del modelo vigente solo ~43 % llega al APR predicho (54 % pred vs 36 % real) y la
tasa cae a ~la mitad desde el día 1 (reversión a la media). `scripts/confidence_study.py` →
`reports/confidence_20261030.md` (WF mensual + hold-out, 97 picks, todos Alpha):
- **No rankear ni filtrar por probabilidad**: rank por Q10/P(alcanzar)/cota inferior pierde 4–7 pp anual;
  los gates no suman. La P(APR ≥ 5 %) de un clasificador sale ~0.9 en todo y **no discrimina** en WF.
- **Sí sirve el ancho relativo** `(q90 − q10)/max(|q50|, 5)` para dimensionar: tier alta 1.25× / baja 0.75×
  → 30.7 → 32.5 % anual, DD 0.34 → 0.26 %, 3/3 trimestres calibrados. Tier alta: APR real medio 55 %,
  baja 9 %.
- Bandas cuantílicas crudas cubren ~56 % en los picks (sesgo de selección) → CQR sobre picks (q̂ ≈ 46 pp)
  → 0.81. La banda es ancha a propósito.
- Prod: `analysis/ml_confidence.py` (espejo de `ml_scorer`, fallo → None) lee
  `models/confidence_model.joblib` (cabezas HistGB q10/q50/q90/p5, spec **settled_v1**: arbitrage arma esos
  params con `_model_params(..., spec="settled_v1")` aunque el ranking sea estimate_v0). Solo spot_perp con
  pred > 0. Campos: `confidence` (= frecuencia real de APR ≥ 5 % del tier, `tier_reach`), `apr_p10/p90`,
  `confidence_tier`, `size_mult`, `rel_width`. El ranking NO cambia.
- UI: chip "Conf. alta · 82%", stat "Rango APR", orden "Conf.", filtro `user_configs.min_confidence`, nota
  de capital sugerido en el modal (decide el usuario). IA: `conf/rango/tier/cap_sug` en `facts`, veredicto
  igual. Logging: `score_snapshots.confidence`, `entry_confidence`/`entry_apr_p10/p90` en `auto_open`.
- Re-entreno: correr `python -u scripts/confidence_study.py --export` junto al loop de `ml_v2` (exporta
  solo si pasa el gate). Pendiente: probar el basis como feature de confianza (IC 0.17 sobre el residuo)
  en ~ene-2027. Kronos (foundation model OHLCV) evaluado y descartado para funding.

## Auditoría 2026-10-25 — de dónde sale la ganancia

- **El edge está en tokens Alpha** (spot solo on-chain en Binance Alpha/BSC): los 17 trades Binance
  reales lo son. El simulador viejo (`ml_binance.py`, `exit_policy_study.py`) filtraba `has_spot` (spot
  CEX) → daba 3.7 % anual. Con CEX ∪ Alpha (`scripts/attribution_study.py`) da 29.9 % (12 m) y 26.4 %
  en el periodo real vs ROC realizado 32 % (Binance) / 52 % (Bitget). Lista Alpha pública con
  `listingTime` (`cache/binance/alpha_tokens.json`); sesgo de supervivencia (tokens borrados no salen).
- **Modelo** (`scripts/ml_v2.py`, `reports/ml_v2_20261025.md`): en ese universo el vigente rinde 33.2 %
  WF / 14.9 % hold-out; 7 variantes (ventanas, régimen, q25, P(ganancia), E×P) no lo superan de forma
  consistente → no se exportó. Rankear por probabilidad empeora. Mensual a 1x: 1.7–6.7 %, típico ~3 %.
- **Leverage** (`scripts/leverage_study.py`, retirado el 2026-11-10; seguros simulados con velas 1m): Alpha 1x 33 %, **2x
  36–44 %**, 3x 24–28 % (SL en 57 % de entradas); CEX mejor a 3x pero 3–5 %. → `RECOMMENDED_LEV`.
- **Rotación**: ver `rotation_gain_ok` en switch_analyzer (margen 2 % → +18 % vs no rotar).
- **Cross perp** (`scripts/cross_dataset.py` + `scripts/cross_backtest.py`, `reports/cross_vs_spotperp_20261025.md`,
  Binance/Bybit/OKX/Bitget): **no reactivar**. Ninguna config cumple DD ≤ 5 % fuera de muestra; el PnL
  depende de 3 símbolos con funding extremo (sin ellos WF −0.7 % a 1x). Mismo motor: spot_perp CEX ∪ Alpha
  30.7 % anual OOS, `p_prod>0` a 2x. Su riesgo por pierna usa velas 1d (in-sample L3 ≥ L2); con velas 1m
  (`leverage_study.py`) 3x pierde en Alpha → se mantiene `RECOMMENDED_LEV` Alpha 2x.
- **Señales nuevas** (`market_feature_snapshots`, ver sección de tablas): recolección horaria desde este PR.
  Tokens solo-Alpha: `spot_source='alpha'`, spot = VWAP de las 5 velas 1m on-chain (API pública de
  Binance Alpha) que terminan en `ts_hour` contra el VWAP del perp en las mismas velas
  (`market_features.alpha_basis`, idéntica en el backfill); `alpha_liquidity_usd` solo online. El precio
  de la lista Alpha no se usa: se desvía hasta ~3 % de los trades on-chain. Tokens Alpha *offline* no
  se recolectan (tampoco se operan).
- **¿Modelo nuevo con las señales?** (`scripts/new_signals_probe.py`, `reports/new_signals_probe_20261025.md`,
  30 d de backfill, 453 símbolos con 98 Alpha): el **basis** trae información que el modelo no tiene (IC
  sobre su residuo 0.17, t 11), también `log_oi_usd` (0.13) y top long/short (−0.11); ΔOI y taker no.
  Pero un HistGB entrenado con ~1 semana rinde peor que el vigente (IC 0.30 vs 0.43) y mezclar el
  ranking con el basis sube el IC global +0.006 pero **baja el top-5 que se opera** (funding 7 d 0.60 % →
  0.25 % fuera de muestra) → **no se cambia el modelo**. Re-probar con ≥ 3 meses de señales (~ene-2027)
  añadiéndolas a `ml_v2.py`; para usarlas en prod la inferencia tendrá que leer `market_feature_snapshots`.
- **Mercado 2026**: funding BTC 11.9 % (2024) → 5.1 % (2025) → 3.0 % (2026 YTD); BTC/ETH a 10x no
  sirve (≈3–5 % anual sobre capital). 5–10 %/mes sostenido no es realista; 3–4 %/mes en meses buenos.
- **JCT `user_history.id=46`**: registraba `price_pnl=+438` (faltaba la recompra manual del short); real
  +57.5. Fix en el código (ver "Lecciones de JCT #46"); la fila se corrige con
  `scripts/fix_external_buyback.py --hist 46 --apply` (lo corre el usuario tras el merge).

## Auditoría 2026-10-22 — foco Binance spot_perp

**Decisión:** solo Binance + solo spot_perp (`ENABLED_EXCHANGES=binance`, `ARBITRAGE_MODES=spot_perp`,
`DEFI_ENABLED=0`, reversibles por env). Binance = única ejecución automática con seguros, 76 % del PnL
realizado y más pares de carry alto con liquidez. cross/DeFi: 2 trades en 6 meses, IC en vivo −0.15.

**Ejecución (tests `tests/test_exec_safety.py`):** el cierre lee el short ANTES de operar y aborta si
`fetch_positions` falla (`_open_perp_size` → `None`); reconciliación de cierre con signo correcto;
órdenes idempotentes (`_create_idempotent`, búsqueda por `origClientOrderId`); `order_fills` cae al
order si los trades van atrasados; estados de seguros nunca se asumen "cancelado" (`_algo_state`,
`_limit_state`, llenado parcial = disparado); si un seguro no se cancela se aborta el cierre; vigilante
por posición (aunque haya otro job), `NAKED_SPOT` y `LIQUIDATION_RISK`; `submit_exclusive` contra el
doble clic; `entry_time` = inicio del job; la auto-ejecución solo acepta spot_perp.

**Scan (tests `tests/test_scan_quality.py`):** candidatos = todos los perps con spot cubrible y tasa
DIARIA ≥ base (0.03 %/día), prima primero y luego volumen, tope 250 (antes top-20 por tasa cruda);
se eliminó el filtro `net_3d>0` (exigía ~73 % APR → solo picos); `net_3d` con la pierna perp y con
signo; ventana del modelo = 30 liquidaciones con `analysis/ml_features.window_stats` (misma función que
offline); `fee_loader` ya no toma defaults spot como fee del perp. Verificado contra la API pública
(2026-10-22): 149 pares analizados (antes 20), 3 con APR neto esperado > 0 (antes 1) → el mercado está
comprimido, no es un bug.

**Salidas:** `CLOSE_SUGGESTED` = dos settlements seguidos sin cobrar (último pago ≤ 0 y el próximo
también). `reports/exit_policy_20261022.md`: esa regla (B) le gana a salir al primer pago ≤ 0, y
mantener hasta ~30 d con ella es lo mejor (+3.7 % anual simulado vs +1.6 %); hold fijo pierde; un piso
de rendimiento alto NO mejora (deja slots vacíos).

**Dataset y modelo:** `scripts/binance_dataset.py` baja de data.binance.vision + fapi las tasas
LIQUIDADAS desde 2024 (2.25 M filas, 890 símbolos con deslistados) a `cache/binance/fr_binance.csv`.
`scripts/ml_binance.py` entrena con label realista de 14 d, IC diario, walk-forward mensual purgado,
hold-out de 30 d y cartera simulada (`reports/ml_binance_20261022.md`). Resultado: IC 0.54–0.55 pero
uplift vs heurístico +0.02/+0.03 (< 0.05) y el modelo vigente (20261009) rinde igual o mejor →
**no se exportó** modelo nuevo. Prod soporta `feature_spec` en el artefacto (`estimate_v0` vigente;
`settled_v1` = ventana de 30 liquidaciones previas + última liquidada como tasa actual) por si un
modelo del dataset Binance pasa el gate. `--export E0|E0a` exporta.

**Realidad del negocio:** en la simulación sistemática (5 slots, 5.2 k USD, 1x) el edge neto de fees
sobre 13 meses es chico (~3–4 % anual sobre capital), lejos del ~29 % realizado. Para atribuirlo, cada
apertura auto guarda `entry_model_prediction`/`entry_score` en el `auto_open` de `payments_json`.
