# Pre-registro — LP cubierto en Solana y selector de pools (2026-12-31)

Se commitea antes de correr `scripts/yield_study.py` y `scripts/yield_ml.py`. Rama `feat/hub-yield`.

## 0 · Qué se vio ya de los datos (exploración, no cuenta como prueba)
- Margen (comisiones del LP ÷ LVR) con la liquidez **de hoy**: 16 de 37 pools de acciones/oro > 1 a 30 días; cripto grande 0,24–0,70.
- Simulación de 7 activos y 130 días con margen constante y encogido: cubierto +30 %/año (caída −1,3 %), solo vigilante +36 % (−7,2 %).
- Selector en 64 pools de Meteora (densidad = 4 × TVL de hoy): ridge MAE 0,552 contra 0,639 de la regla; ventaja en dinero sin demostrar.
- Se vieron precios y volúmenes de este mismo periodo. **La liquidez histórica real no se ha visto**: es lo que decide.

## 1 · Datos
- **Universo:** todos los pools CLMM de Raydium y Whirlpools de Orca, contra USDC/USDT, cuyo token tiene perp TradFi en Binance. Se listan por mint
  (incluye pools hoy vacíos). Meteora queda fuera: sus eventos no traen liquidez y aproximarla con el TVL de hoy ya produjo un error grave.
- **Periodo:** últimos 150 días completos; los primeros 14 son calentamiento.
- **Liquidez activa** `D` (USD por unidad de log-precio): eventos de swap por RPC, hasta 3 por día tomados al cierre de la sesión de EE. UU. (21:00 UTC);
  mediana diaria. En `t` solo se usan días ya cerrados. Hueco > 3 días → pool no elegible.
- **Comisiones:** volumen horario de GeckoTerminal × tasa × parte del LP, contrastado con la comisión del evento.
- **Precios:** LP con el precio del pool, short con el del perp (así entra el riesgo de separación); funding real.

## 2 · Regla base
- Elegible en `t`: 14 días de historia, `D ≥ 300.000 USD`, separación pool–perp ≤ 1 %.
- `m14` = comisiones de 14 días / (Σ D·σ²/2) en los mismos días. Margen esperado `1 + 0,6·(m14 − 1)`, diluido por `D/(D + D_nuestro)`.
- Entra si el margen esperado > 1,3 y el neto anual estimado sobre el capital > piso + 5 puntos. Ordena por neto estimado.
- Rango `±σ14·√7` (mínimo 1,5 %, máximo 35 %). Capital de 5.000 USD, 3 cupos de hasta 34 %, un cupo por activo.
- Short = token del LP; se corrige si se desvía > 10 % del valor del LP. Apalancamiento `min(5, 1/(rango + peor subida 24 h previa + 2,5 %))`.
- Sale al cierre horario que toca un borde, o si el margen esperado cae bajo 1,1. Por abajo espera 24 h.
- Ocioso: 4,5 % anual (mercado de USDC de Kamino; las bóvedas de 7–8 % son crédito privado y no se usan).

## 3 · Costos
Swap por lado: medido hoy en Jupiter × 1,5 (METAx 0,28 %, QQQx 0,17 %, MSFTx 0,13 %, GOOGLx 0,11 %; resto 0,05 %; sin medir 0,15 %). Perp 0,07 % por lado
(taker + medio spread). Gas 0,02 USD por transacción.

## 4 · Variantes, una a la vez
V1 medio short · V2 solo vigilante · V3 short fijo 50 % · V4 ancho 0,75 · V5 ancho 1,5 · V6 forma Curve · V7 forma Bid-Ask · V8 fuera del pool en fin de semana ·
V9 solo cripto (SOL, BTC, ETH, ZEC, HYPE en Raydium y Orca). Son informativas: ninguna reemplaza a la base sin otro pre-registro.

## 5 · Puerta de la estrategia
Promedio de 7 arranques, neto y sobre todo el capital. Pasa si cumple **todo**:
1. rendimiento anual ≥ piso + 5 puntos (9,5 %);
2. límite inferior del IC 90 % (bootstrap semanal) > piso;
3. peor semana ≥ −2 % y caída máxima ≤ 5 %;
4. ningún activo aporta más del 50 % de la ganancia sobre el piso;
5. con 50 % más de liquidez rival, rendimiento > piso.

Objetivo del usuario, aparte: ≥ 20 %. Se informa también a 25.000 y 100.000 USD.

## 6 · Puerta del selector
- Objetivo: log-margen de los 7 días siguientes. Regla, ridge y HistGB con las mismas variables; reentreno semanal con purga de 7 días.
- Validación hacia adelante hasta 4 semanas antes del final; las 4 últimas quedan reservadas y se miran una vez.
- El modelo manda si, en ambas: error ≥ 5 % menor que la regla y neto de cartera no menor, sin empeorar la peor semana. Si no, sombra.

## 7 · Antes de aceptar un resultado
Test de anticipación (alterar datos posteriores a `t` no cambia la decisión en `t`), revisión contraria de los tres mejores pools y explicación de cualquier
rendimiento > 60 % anual antes de reportarlo.

## 8 · Adenda del 2026-12-31, 12:20 (antes de correr los estudios)
- Pasaron el filtro de volumen 137 pools (129 de acciones/oro). El RPC admite ~1 consulta por segundo y método, así que la liquidez se lee en dos pasadas:
  una lectura cada 6 días de todos y, después, diaria en los que alguna vez tuvieron `D ≥ 100.000 USD` (1 lectura) o `≥ 200.000` (hasta 3). El mínimo para
  operar sigue en 300.000. Los demás quedan fuera del estudio y del entrenamiento del selector.
- Cripto (V9): los 8 pools de más volumen.
- Verificado: la liquidez del evento de Raydium coincide (1,000) con la deducida de monto y cambio de precio entre swaps consecutivos.
- La separación pool–perp se mide contra la mediana de los 14 días previos (el multiplicador del token cambia con los dividendos).
- **Segunda adenda (14:00, antes de correr los estudios).** El barrido dejó 127 de 137 pools sobre 100.000 USD: el corte casi no descarta. Con hasta 3
  lecturas por día serían ~10 h, y en pools activos las tres caen con minutos de diferencia. Se lee **una vez al día** en esos 127 (se omiten los días con
  < 5.000 USD de volumen). El umbral de 200.000 deja de usarse; reglas, costos y puertas no cambian.
- Control de la hora (12 pools de más volumen, 3 días, 6 horas; 36 pares): densidad de las 21:00 UTC frente a la de la sesión (15, 18 y 20 h): mediana 1,003; media
  geométrica 0,92, IC 90 % [0,69; 1,14]. No se detecta sesgo, pero una lectura suelta tiene mucho ruido (desviación 0,84 en log), sobre todo en pools
  delgados. La señal promedia 14 días y lo cobrado usa lecturas de otros días.
- **Tercera adenda (18:50, DESPUÉS de una primera corrida; se declara).** Con una lectura diaria la base dio 59,7 % anual (IC 90 % 30,9–82,9), 22,8 % con rival +50 %. La
  revisión contraria la rechazó como cifra final: 10 pool-día aportan el 31 % de las comisiones y, si ninguna lectura puede ser menor que la mediana de los
  días vecinos, el resultado cae de 69 % a 24 % (compuesto). Valorar al precio del perp o quitar horas con precio absurdo no lo reduce.
- Corrección, fijada antes de verla: en **todos** los pool-día en posición (base, rival, 25.000 y 100.000 USD), 4 lecturas en los cuantiles 12,5/37,5/62,5/87,5 de
  la comisión horaria; la parte propia es el promedio de `propio/(D+propio)`. Las señales no cambian (siguen con la lectura diaria previa). **La puerta se juzga con esta
  versión**, sea mejor o peor. Reglas, costos y umbrales no cambian.
- **Cuarta adenda (18:55, después de la primera corrida y antes de la versión corregida).** El costo de 0,15 % por lado de los activos «sin medir» era optimista: cotizados en Jupiter
  a 750 USD (`scripts/yield_costs.py`), SQQQ cuesta 0,53 %, AMC 0,42 %, IBM 0,33 %, HIMS 1,2 % y RDDT 1,2 % (DELL 1,65 %); NVDAx, SPYx, TTWO y AAPLx, 0,01–0,05 %. Es una
  cotización de una noche festiva con la bolsa cerrada. **Para pasar, la base debe cumplir la puerta con los costos del pre-registro y también con los medidos.**
