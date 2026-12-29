# Ejecución real, seguros y PnL (detalle movido desde CLAUDE.md el 2026-12-13)


## Metodología de ejecución y seguros on-chain (vigente desde 2026-11-10, PR #120)

Única metodología para tokens solo-Alpha (spot en BSC + short perp Binance), elegida con
`scripts/exec_study.py` → `reports/exec_study_20261110.md`. Motor único `scripts/_exec_engine.py`: velas 1m del perp
(last y MARK) y on-chain Alpha **sin velas planas**, costo por token a + b·USD (comisión del pool + impacto,
`cache/binance/alpha_cost.csv`, cotizaciones Kyber de 400 a 4,200 USD), empuje propio que decae ρ = 0.8/min,
mmr 5 %, funding liquidado. 25 tokens, 2025-10 → 2026-10. Reproduce la base previa ("Esperar" +0.19 % vs +0.18 %
publicado) y el costo spot de 17 swaps reales (error mediano 0.05 pp).

**Criterio** (fijado antes de correr, en los 4 tamaños 1,600/2,100/3,000/4,200 USD): Δ media con IC 95 % por bloques
símbolo × semana sobre cero, Δp5 ≥ −0.25 pp, mejor en ≥ 80 % de los trimestres. Entre las que pasan, mayor Δ media;
a < 0.02 pp se prefiere la pausa más corta.

**Entrada y salida** (`execution/jobs.py`, `exchanges/onchain_bsc.py`):
- Siempre en espera (`armed`): basis ejecutable al tamaño del tramo ≥ 0.25 % para abrir (hasta 6 h,
  `PATIENT_ENTRY_*`) y ≥ 0 % para cerrar (hasta 48 h, `PATIENT_EXIT_*`). Vence → `expired` + Telegram.
  «Ejecutar ya» (`/api/exec/jobs/<id>/fire`) corta la espera. Sin parámetro `execution`.
- Tramos de ≤ 0.15 % de impacto (máx. 6) **cada 15 min** (`SLICE_GAP`; antes 45 s), swap y short pareados.
- Resultado a 2,100 USD: media +0.32 % por ida y vuelta vs +0.12 % con 45 s (fuga del funding 49 % vs 80 %);
  Δ +0.16/+0.20/+0.28/+0.36 pp de 1,600 a 4,200 USD, p5 mejor, 5/5 trimestres. Con ρ 0.9 gana más; con ρ = 1
  (el pool no se recupera nunca) ≈ −0.01 pp.
- **Guarda**: entre tramos no hay seguros (hasta 75 min). `trade_executor.near_liquidation` (cada 60 s): si el mark
  recorre el 70 % del camino a liquidación, la apertura se detiene y guarda lo cubierto, y el cierre vende el resto ya.
- No pasan: ejecutar ya (pierde 0.09–0.31 pp), umbrales fijos distintos, umbral relativo al percentil del propio
  token, ventanas de entrada 2/24 h.

**Zona favorable** (2026-12-29, `analysis/exit_rule.py`, `ZONE_RULES`; 0 = reglas de arriba tal cual). Resultado de precio =
b0 − b1·r − comisiones (b = perp/spot − 1; r = precio de salida / entrada). Solo BSC:
- **Entrada**: dispara igual (≥ 0,25 %), pero cada tramo exige basis ≥ 0,10 % (`ENTRY_FLOOR`; paga las comisiones del perp). La
  guarda de disparo también pasa a 0,10. Un tramo que no cabe reintenta cada minuto hasta 15 min (`limit_slice`); luego se guarda
  lo comprado con sus seguros y el resto (≥ 50 USD) queda como job nuevo `topup_of` con el mismo vencimiento.
- **Salida**: si se entró con el perp por encima del spot (`applies`), la espera y cada tramo exigen precio **total** ≥ 0, con lo ya
  realizado. Si la zona se va: parcial, seguros repuestos y resto en espera. Entrada con basis ≤ 0: regla anterior (basis ≥ 0).
- **Precio mínimo del swap**: `BscSpotLeg.limit_fn` fija el mínimo recibido con el perp del momento (máx. 0,2 % de tolerancia). Si el
  pool no lo da, no se envía nada (`limit_hit`). No son órdenes límite Kyber: esas pierden (`paired_limit_study_20261110.md`).
- **Sin límite**: SL, ADL, spot desnudo, cerca de liquidación (`near_liquidation`), «Ejecutar ya» y «Cerrar ya».
- **SL**: mismo nivel; la venta del spot va al precio que deja la operación en 0 si el SL llena 0,5 % peor (`sl_spot`, acotado entre
  −0,5 % y +1 % del SL). Los seguros ya puestos no cambian hasta que se reponen.
- **Vence la espera de un cierre**: aviso con lo que deja cerrar ya y botones «Seguir esperando» / «Cerrar ya».
- **Vigilante** (`execution/exit_watch.py`, `EXIT_WATCH=1`): por posición BSC sin ejecución en curso, cotiza cada minuto y avisa
  (`EXIT_ZONE`) tras 3 lecturas seguidas en zona. Verde: además se agotó el funding; amarillo: aún puede pagar (máx. 1 al día).

**Seguros** (sin cambios salvo el spot desnudo y el precio de arriba): SL `STOP_MARKET` sobre MARK al 80 % del camino a liquidación, venta
límite Kyber a sl·(1 − 0.5 %), caso B con short suelto (TP −20 % / 1 h).
- Spot desnudo tras el SL: **siempre 4 tramos cada 10 min** (`EXIT_SLICES`, `EXIT_SLICE_GAP`; antes 4 seguidos con
  10 s): +0.05/+0.07 pp a 1x y 2x, también en estrés (SL llena 1.5 % sobre el trigger y el swap paga 1 % extra).
- No pasan: sin límite Kyber (−0.23 pp), SL sobre LAST (−0.24 pp), recomprar ya en caso B, δ 0/0.25/1/2 %, F 0.7/0.75.
- F 0.85/0.9 pasan en algunos escenarios pero **no se adoptan**: acercan el SL a la liquidación y el motor de 1 min
  no ve una liquidación dentro del minuto (≈ 9.5 % del nocional). Re-evaluar con aggTrades de 1 s en las ventanas de
  disparo.

**Descartado y eliminado del código**: piloto de orden límite on-chain (`BscLimitLeg`), límites pareados
(`reports/paired_limit_study_20261110.md`), salida anticipada antes del SL (`reports/sl_exit_study_20261110_bsc.md`),
recarga de margen (`reports/margin_topup_study_20261110_bsc.md`), ejecución automática `cross_exchange`. Sus scripts
(`execution_study`, `tranche_study`, `paired_limit_study`, `sl_exit_study`, `margin_topup_study`, `protection_study`,
`leverage_study`) se retiraron; los reportes quedan como historia.

**Re-evaluar** (`python -u scripts/exec_study.py --refresh-cost`, `--fetch`, luego sin flags; `--real` compara con
`cache/real_exec.pkl`, que se extrae en solo lectura de prod): cuando haya ≥ 10 ejecuciones con tramos de 15 min,
medir ρ real con `scripts/execution_decomp.py`. Si ρ ≈ 1, volver a 45 s.

### BULLA #61: SL + fills tardíos de la límite Kyber (2026-11-26, rama `claude/caoviedor-positions-bulla-558b3d`)
- SL (trigger 0.06153 sobre MARK) llenó 16:42:53 UTC a 0.06304 (+2.46 %) en un pico (+76 % en 18 h, 1x). La
  liquidación (0.06799) no se tocó: MARK máx. 0.06416. La venta límite Kyber llenó 13,073 de 14,191 BULLA a 0.06122
  **después** de que el cierre la cancelara (Kyber llena hasta `operatorSignatureExpiredAt`, ~2 min). Real: precio
  −23.51, funding +6.41, fees 0.76 → neto −17.86. basyo registró −337.73 y 12,256 BULLA fantasma.
- Salida por SL = pérdida estructural δ + slippage del SL: la límite Kyber llena exacto al precio (la mejora es del
  taker) y el SL a mercado paga el pico. La palanca es el margen (rebalanceo spot→margen, PR #126), no δ.
- Fixes: `onchain_bsc.transfer_deltas` (swap medido por los Transfer del recibo; la diferencia de saldo mezclaba los
  fills de la límite), salida desnuda sin saldo = fin sin error, `trade_executor._bsc_final_fills` (relee la límite
  al final del cierre, espera a que venza la firma ≤ 180 s) y completitud por saldo real de la wallet.
- `scripts/settle_position.py --with-partials`: liquida una posición con cierres parciales mal medidos (rehace las
  piernas desde `auto_open`: límite Kyber + swaps por recibo; reemplaza `realized_price_pnl`/`exit_fees_real`).
  Tests: `tests/test_exec_safety.py` (`transfer_deltas`, `late_kyber`).

### BULLA #60: apertura parcial y «Completar apertura» (2026-11-23, rama `fix/bulla-partial-topup`)
- Job #43 (1,205 USD, 1x, 3 tramos): tramo 1 OK (201 USDT → 7,645.5 BULLA + short 7,645); en el tramo 2
  `eth_estimateGas` simuló `Return amount is not enough` (precio movido > 0.2 % de slippage). Era `RuntimeError`, no
  `SwapReverted` → `_swap_retry` no recotizó y la apertura quedó en 33 % (`filled_ratio` 0.3345). Sin gas ni exposición.
- Fix: `onchain_bsc._gas_limit` convierte un revert simulado en `SwapReverted` (se recotiza 2 veces).
- **Completar apertura**: `/api/positions` expone `topup_capital` (capital pedido del job − `capital_used`, si
  falta ≥ max(10 USD, 5 %)); botón en la tarjeta → `/api/execute_open` con `position_id` (mismo leverage, salta
  el guard de "una posición por símbolo", misma espera de basis). `jobs._finish_topup` suma piernas/fees/capital,
  promedia precios de entrada por cantidad (`payments_json` kind `topup`), cancela los seguros y los re-coloca
  sobre el total (si alguno se llenó durante la ejecución, no los re-coloca y alerta). Un top-up en BSC
  interrumpido por un reinicio también se reconcilia; en CEX no. `_pos_to_dict` ahora incluye `job_id` (el fallback de `position_token` lo usaba).
  Tests: `tests/test_topup.py`.

### BULLA #60 y FIGHT #53 (user 2): SL con la límite Kyber ya llenada (2026-11-30, rama `fix/bulla60-fight53`)
- Las dos salieron por SL y la venta límite Kyber vendió el 100 % del spot. **BULLA #60** (job #50, 26-nov, antes del
  PR #129): Kyber llenó 3 s antes de que corriera el job, pero su API aún decía `spot_filled 0` → `user_history` #57
  registró solo la pierna perp (precio −146.71, neto −142.71). Lo real: precio −2.23, neto **+1.76**.
- **FIGHT #53** (job #54, 29-nov): la límite llenaba mientras el bot vendía el remanente que aún veía en la wallet; el
  swap revirtió (`Return amount is not enough`), la relectura tardía dejó el cierre `complete`, pero el error pasó a
  `partial_note` → job `failed` y la posición quedó `active` con cantidades 0. Real: precio −3.64, neto **+1.68**.
- Fix: `trade_executor._close_spot_perp` ignora el error del swap si los fills tardíos de la límite dejaron la wallet
  en polvo (`exec.ignored_spot_error`). `settle_position.py --hist N` corrige una fila ya cerrada (re-mide SL, límite
  Kyber y funding hasta el SL) y el funding de `settle` se corta en el SL. Aplicar: `--pos 53 --with-partials` y
  `--hist 57`, con `--railway` y luego `--apply`.

### ARIA #56: token Alpha offline y leverage Alpha 1x (2026-11-10)
- SL disparado (trigger 0.21011, llenó +0.33 %) y venta Kyber llenada; el cierre del vigilante falló porque ARIA pasó a
  `offline`. Liquidada con `scripts/settle_position.py --pos N --railway [--apply]` → `user_history` #52: funding
  +22.84, precio −24.68, fees 3.32, **neto −5.16 USD**. Sin el SL habría sobrevivido (mark máx. 0.21737 vs liq 0.22354).
- Fix: `onchain_bsc.alpha_token(sym, for_exit=True)` acepta tokens offline; `jobs.position_token(pos)` cae al token del
  job de apertura.
- **Leverage Alpha 1x** (`RECOMMENDED_LEV`): la liq real implica mmr ≈ 5 %. A 14 d, mismo capital: 2x 14.4 % anual vs
  1x 18.1 % vs 1.5x 18.6 %. La recarga de margen se descartó: el capital está 100 % invertido.

### Costo on-chain: antecedentes (2026-11-08)
- ZEST #52: el swap de entrada pagó 0.93 % (sándwich + impacto). `scripts/swap_audit.py`: 4/11 swaps con sándwich antes
  de `BSC_PRIVATE_RPC_URL`, 0/4 después. `DEFAULT_SLIPPAGE` 0.2 %; `_sign_and_send(allow_public=False)` en swaps
  normales (solo `naked_exit`/`unwind` pueden salir por la mempool pública).
- `dry_run` on-chain devuelve `execution_cost` (`rt_cost_pct`, `payback_days`); el modal siempre simula primero.
- El volumen 24 h on-chain y la `liquidity` de la lista Alpha predicen poco el costo; decide la cotización a tamaño
  completo (impacto casi lineal). La palanca más fuerte sigue siendo el tamaño.

## PnL neto real (posiciones auto)

**Neto = funding + PnL de precio − fees.** Antes `net_earned = funding − fees` e ignoraba el resultado de precio de las dos piernas (basis de entrada/salida, slippage, comisión del DEX). Caso #43 AGT: registrado −0.0325, real −0.0244 (precio +0.0081: basis entrada +0.2195 %, salida −0.1899 %).
- **Entrada** (`trade_executor._open_result`): `spot_avg_price_gross` = costo / cantidad **bruta** (la comisión cobrada en base ya va en `entry_fees_usd`, no se cuenta dos veces) → `user_positions.spot_entry_price`; `entry_price` = precio medio perp. `basis_pct` usa el bruto. `ref_mids` = mids al iniciar (`_ref_mids`; BSC: mid de cotizaciones chicas compra/venta, `BscSpotLeg.mid_price`) → `entry_slippage {spot, perp, total}` (USD, positivo = peor que el mid) → `entry_slippage_usd`.
- **Cierre** (`_close_pnl`): `price_pnl = (proceeds_spot − spot_entry·qty_spot) + (perp_entry·qty_perp − costo_recompra)`, incluyendo los fills de los seguros (SL / venta límite). Sin precio de entrada (manual/importada) → `None` (fallback de `spot_entry` al audit `auto_open`). `exec` = precios entrada/salida, `exit_basis_pct`, `exit_slippage`.
- **Persistencia**: parciales acumulan en `user_positions.realized_price_pnl`; `jobs.real_net_breakdown` suma todo → `user_history.price_pnl`, `slippage_usd` (entrada+salida, diagnóstico: ya está dentro del precio, no se resta aparte), `exec_json`. La edición manual (`PATCH /api/history/<id>/earnings`) recalcula con `price_pnl`. KPIs (`aggregate_daily_earnings`): `price_pnl` por día de cierre y en `all_time.net`.
- **Activas**: `/api/positions` expone `entry_basis_usd` (basis capturado) y suma `realized_price_pnl` al neto; el PnL de precio total se realiza al cerrar.
- **Backfill**: `python scripts/backfill_price_pnl.py [--user N]` (dry-run; `--apply` escribe, solo con las columnas ya migradas) reconstruye desde `execution_jobs`.

## Edición manual de earnings

**Semántica: valor absoluto reseteable.** El usuario fija un total; el scanner sigue sumando los próximos settlements encima de ese valor. Sin flag de "freeze".

**Posiciones activas** (`PATCH /api/positions/<id>/earnings`, body `{earned}`):
- Setea `earned_real = nuevo_total`, `last_earn_update = now()`. 
- `_count_payments_since` ya usa `last_earn_update` como cota inferior, así que los próximos pagos solo cuentan settlements posteriores al ajuste manual — **cero cambios en `_record_earnings`**.
- Audita appendeando una entrada a `payments_json` con `kind:"manual_adjust"`, `earned=delta`, `cumulative=nuevo_total`. El renderer del chart cumulativo la filtra; el scoring lo ignora (no es una tasa de funding).

**Posiciones cerradas** (`PATCH /api/history/<id>/earnings`, body `{earned?, fees?}`):
- Edita `earned`/`fees` directamente en `user_history`, recalcula `net_earned = earned - fees`.
- Cada edición se appendea a `user_history.notes` con timestamp para auditoría.
- En el UI, las filas editadas muestran un mark `✎`.

UI: `editPosEarnings(posId)` / `editHistEarnings(histId)` en `frontend/site/static/app.js`, mirror del patrón existente `editPosFees`.

---

## Binance en vivo: sync de cuenta + auto-ejecución (CEX y spot on-chain BSC)

Coloca y ejecuta las órdenes reales de ambas piernas con las API keys del usuario, y sincroniza saldos, posiciones y funding **reales**. **Trigger por botón** (semi-automático); la ejecución corre en **jobs en background**. Margen **aislado** en todas las posiciones; el **leverage lo elige el usuario** por posición (basyo solo valida el máximo del símbolo).

### Hallazgos de la documentación de Binance (oct-2026)
- **Alpha API = solo market data** (`/bapi/defi/v1/public/alpha-trade/*`, token list pública). No existe API para operar Alpha ni la Web3 Wallet MPC del usuario; ccxt no soporta Alpha.
- **Binance Wallet Web3 API** (`https://web3.binance.com/build`): agregador DEX para wallets self-custody (quote → swap → firmar local → broadcast). HMAC base64 sobre `ts + METHOD + "/build" + path?query + body`. ⚠ **Bloquea por región del servidor** (US, CA, NL, GB…, `40301`): con el bot en Railway US/Ámsterdam no funciona → mover el servicio a **asia-southeast (Singapur)** o usar `DEX_AGGREGATOR=0x`. El SDK Python v8.0.0 manda los POST como query (bug); aquí se usa body JSON.
- Multi-Assets solo admite cruzado; Portfolio Margin usa `papi` (no soportado → bloqueado con guía).
- ccxt dejó el sandbox de futuros de Binance: `TRADE_SANDBOX=1` usa **demo trading** (`enable_demo_trading`), sin sapi.

### Metodología (`exchanges/trade_executor.py`)
- **spot_perp pareado, delta-neutral en todo momento**: pierna spot **maker** (`LIMIT_MAKER` al mejor bid, re-precio solo si el libro se mueve) y **perp taker cubierto por cada fill** (`PerpHedger`) sobre la cantidad **neta** recibida (descuenta comisión en base; BNB no reduce la base). Taker fallback solo si `spot_ask ≤ perp_bid·(1+0.05%)` (apertura); en cierre el taker es incondicional.
- **TWAP pareado propio** (`twap={slices, duration_s}`): N tramos con la misma rutina; nunca dos TWAP nativos independientes (se desincronizan). Sugerencia automática en la simulación si nocional > 25% de la profundidad ±0.2% o > 5.000 USDT.
- **Fees reales** desde `fetch_my_trades(orderId)` convertidas a USD (USDT, BNB y base a mercado).
- **Cierre por cantidades persistidas** (`spot_qty`/`perp_qty`), nunca `exposure/precio`; capado por saldo libre y short real. Posiciones sin cantidades → no se cierran en auto.
- **Preflight Binance**: Multi-Assets → `code=MULTI_ASSETS`; leverage > máximo (`leverageBracket`) → error; aislado + leverage verificados con `/fapi/v1/symbolConfig` (funciona sin posición). Hedge mode: ccxt traduce `hedged` → `positionSide`.
- **Idempotencia**: `clientOrderId = bsy{job}-{leg}{n}`. `reconcile_spot_perp` recalcula lo ejecutado desde el exchange y re-cubre el perp hasta igualar el spot.
- **Reinicio a mitad de un job con spot en BSC** (`reconcile_onchain`, `jobs._reconcile_onchain`; FOLKS, job #84,
  2026-12-28: el deploy del PR #137 lo mató en el tramo 4 de 6 y las piernas quedaron sin posición ni seguros). Un swap
  no tiene `clientOrderId`: su hash se guarda en `progress_json.spot_txs` al transmitirlo, antes del recibo. Al arrancar
  se suman los `Transfer` de esos recibos y las órdenes `bsy{job}-`, y se contrasta con el saldo de la wallet y el short
  real (tolerancia 0.5 %); si no cuadra o una lectura falla (3 intentos), no opera y alerta. Después cubre el delta,
  registra apertura / top-up / cierre y coloca los seguros. No ejecuta los tramos que faltaban: «Completar apertura».
  Un cierre con el short ya ausente (SL, ADL) nunca abre short; su PnL queda `price_pnl_unknown`. Un job sin hashes usa
  la cantidad de su progreso y un costo estimado (la nota lo dice). Las aperturas «NO reconciliado» de los últimos
  7 días se reintentan en cada arranque. Tests: `tests/test_reconcile_bsc.py`.
- `cross_exchange`: límites en ambas piernas con polling **conjunto**; el exceso de la pierna más llena se deshace (posición = cantidad emparejada).
- Liquidación estimada short aislado: `entry·(1 + 1/L − mmr)`; advertencia (no bloqueo) si distancia < 33%.

### Jobs en background (`execution/jobs.py`, tabla `execution_jobs`)
`POST /api/execute_open|close` (no dry-run) crea un job y devuelve `job_id`; un thread por job ejecuta y guarda la posición con fills reales (`source='auto'`, `job_id`, `spot_qty`, `perp_qty`, `spot_venue`, `entry_basis_pct`, `entry_mode`). Máx. 1 job activo por usuario; cancelable (`/api/exec/jobs/<id>/cancel` → termina cubriendo). Al arrancar, los jobs `running` se **reconcilian** (CEX y BSC) y quedan `interrupted` con alerta; no se reanuda un TWAP a ciegas. Fallos con piernas llenas → alerta `EXEC_FAILURE`; éxito → `EXEC_DONE`.

### Sync de cuenta real (`execution/account_sync.py`, `exchanges/binance_account.py`)
Cada 5 min (y bajo demanda) por usuario con keys de Binance → `user_account_snapshots`:
- permisos de la key (`apiRestrictions`): **se rechazan keys con retiros habilitados** al guardar; avisos si falta IP whitelist/permisos.
- modo de cuenta (PM, Multi-Assets, hedge), saldos spot/USDⓈ-M, posiciones con **liquidación real**, **importables** y **drift** (alerta `POSITION_DRIFT`, dedup diaria).
- **Funding real**: posiciones Binance `auto`/`imported` toman `earned_real` del income `FUNDING_FEE` (`earnings_source='real'`); el monitor deja de estimarlas.
- **Capital real**: con snapshot, `total = USDT libre (spot + futuros disponible + wallet BSC) + capital en posiciones`; el campo manual se oculta/ignora (sin cuenta conectada sigue el manual).
- Una posición basyo por símbolo en Binance. Transfer automático spot↔futuros opcional (`user_configs.auto_transfer`, requiere "Universal Transfer").

### Spot on-chain BSC (`exchanges/onchain_bsc.py`, `exchanges/dex_aggregator.py`)
Para tokens cuyo spot solo existe en Alpha (detectado con la token list pública, chainId 56, liquidez ≥ $200k). Wallet **dedicada** del usuario (`user_wallets`, private key cifrada fail-closed). `BscSpotLeg`: quote → guardas (impacto ≤ 1%, precio ≤ perp_bid·1.005) → approve acotado → swap (tx tipo 2/legacy firmada con eth-account; **gas = máx(eth_estimateGas×1.3, gas del agregador)** — el del agregador se quedó corto en rutas multi-hop y el swap revirtió por out-of-gas el 2026-10-18; la estimación simula y aborta antes de transmitir si revertiría) → broadcast (MEV protection) → receipt → cantidad real = delta de `balanceOf` → hedge perp. Flag `ONCHAIN_ENABLED=1`. Reconciliación automática tras reinicio: **no** (on-chain queda `interrupted` para revisión).

**Agregador con fallback** (`exchanges/dex_aggregator.py:build_aggregator`): `FallbackAggregator([primario, KyberSwap])`. Si el primario (Binance Web3) responde bloqueo de región/compliance (`40301/40302/40304`) pasa a **KyberSwap Aggregator** (sin API key, `aggregator-api.kyberswap.com/bsc`) y recuerda el bloqueo 1 h; Kyber no tiene broadcast propio → la tx sale por el RPC BSC. Sin keys Web3 → Kyber directo. `DEX_AGGREGATOR=kyber` lo fuerza. Motivo: con el bot en Amsterdam, el cierre de la posición #43 (AGT) falló con `Web3 API 40304: Service not available due to compliance restriction` (job #4, 2026-10-18). Un cierre que no ejecuta nada ahora queda `failed` + alerta (antes `done` silencioso).

### Seguros automáticos spot_perp (SL + venta límite)
Al abrir por API (`jobs._run_open` → `trade_executor.place_protection`), solo Binance:
- **Precio**: `sl = entry + 0.80·(liq − entry)` (`PROTECTION_LIQ_FRACTION`, desde 2026-10-25; antes 0.75); la venta spot va a `sl·(1−δ)` con `PROTECTION_SPOT_OFFSET` δ = 0.5 % (`protection_json.spot_price`); `liq` = `liquidationPrice` real de `fetch_positions`, fallback `liquidation_estimate`.
- **Perp**: `STOP_MARKET` buy `closePosition=true`, `workingType=MARK_PRICE` (hedge: `positionSide=SHORT`). ccxt 4.5.85 lo enruta a la **Algo Order API** (`/fapi/v1/algoOrder`); consultar/cancelar con `params={"trigger": True}`; al dispararse `info.actualOrderId` = orden de mercado real.
- **Spot CEX**: `LIMIT` sell GTC por `spot_qty` a `spot_price` (bloquea la base libre).
- **Spot BSC**: orden límite **KyberSwap Limit Order** (`exchanges/kyber_limit_order.py`): sign-message → approve del contrato DSLO → firma EIP-712 local → `POST /write/api/v1/orders`; expira a **7 días**, cancelación gasless.
- Persistido en `user_positions.protection_json` (`status`, `sl_price`, `liq_price`, `perp{id,status}`, `spot{venue,id,status,qty,expires_at}`, `errors`). Fallo → la posición queda abierta + alerta CRITICAL "Seguros NO colocados" (`status=failed`, badge "SIN SEGUROS").
- **Cierre**: `_close_spot_perp` cancela los seguros ANTES de leer el saldo libre; lo que ya llenaron suma a `exit_fees_usd` (`protection_filled`). Si el cierre falla/parcial, `jobs._restore_protection` los vuelve a poner sobre lo que queda.
- **Lecciones de AGT #44 (2026-10-23)**: el SL cerró el short en un pico y el job del vigilante no vendió el spot BSC porque Kyber marcaba un impacto de 9.86 % (sale de su oráculo USD, no del pool; el real era ~0 %). El reintento abortó al intentar cancelar una venta límite que ya estaba cancelada. Cambios:
  - (a) `_cancel_bsc_limit` es idempotente: lee el estado primero; `cancelled`/`expired`/`cancelling` no cuentan como vivas, y cuenta los llenados parciales.
  - (b) `BscSpotLeg._impact_vs_mid` compara el precio efectivo contra el mid on-chain (cotizaciones chicas); Kyber `swap_tx` ya no aborta por su oráculo.
  - (c) Con el short ya cerrado (spot desnudo), el límite de impacto de la venta sube a `MAX_PRICE_IMPACT_EXIT` = 5 %.
  - (d) Si el cierre falla, `_apply_partial_close` igual registra lo que llenaron los seguros (cantidades, `realized_price_pnl`, fees) y marca esas piernas `filled`/`canceled` en `protection_json`.
- **Lecciones de JCT #46 (2026-10-24)**: el usuario canceló el SL de basyo en la web, se llenó la venta límite BSC (+438 USD de pierna spot) y el reintento del cierre falló vendiendo 1e-11 de remanente ("Return amount is not enough") → el short quedó abierto y sin SL; el usuario lo recompró a mano (−380.9) y el cierre siguiente ("Short real 0") registró solo la pierna spot (`price_pnl` +438 vs real +57.5). Cambios:
  - (a) Un short que falta sin explicarlo los seguros (`perp_qty − short real − SL llenado` > 1 %) se busca en los fills reales (`external_perp_buyback`: userTrades del perp desde la apertura, compras más recientes, ventanas de 7 d) y entra al `price_pnl` y a las fees (`perp_external`). Si no se encuentra → `price_pnl_unknown`, alerta WARNING y el `price_pnl` total del historial queda `None` (nunca de una sola pierna; el flag persiste en `payments_json`).
  - (b) Un remanente spot de polvo se descarta ANTES de vender: el perp se recompra igual.
  - Corrección de filas viejas: `python scripts/fix_external_buyback.py --hist 46 [--apply]` (dry-run por defecto).
- **Lecciones de AIN #51 (2026-10-31)**: SL a 0.24639 (1x) disparado en una mecha (02:17 UTC); el vigilante cerró a los 45 s vendiendo el spot BSC con un solo swap. `price_pnl` −16.64 (neto −13.0): basis de entrada +1.71, fill del SL sobre el trigger −5.80 (+1.39 %), trigger vs mid on-chain al vender −6.57, swap vs mid −6.00 (−1.46 %, **sándwich**: bloque 130775700, tx idx 1 vende y idx 3 recompra alrededor del nuestro; con el bot en Amsterdam el fallback Kyber transmite por el RPC público). El SL era necesario (el mark llegó a 0.2876 > liq 0.2722 a las 04:41). Cambios:
  - (a) Spot desnudo (`BscSpotLeg.naked_exit`): venta en 4 tramos (`EXIT_SLICES`; desde exec_study_20261110 siempre 4 y cada 5 min), slippage `EXIT_SLIPPAGE`=0.3 % (un tramo revertido reintenta con 0.5 %); el 5 % de impacto queda como tope. Tramos en `exec_json.exit_swaps`.
  - (b) `BSC_PRIVATE_RPC_URL`: sin broadcast protegido del agregador la tx va por ese RPC anti-MEV (fallback al público).
  - (c) **Esperar en vez de vender ya NO se adoptó** (`reports/naked_spot_exit_20261031_bsc.md`, 20 tokens Alpha, 12 meses): venta límite a `sp` o al precio de recompra del perp con stop/tiempo máximo mejora la media del caso A ~1.5–2.5 pp de la entrada pero empeora el p5 de ≈ −7 % a −9/−15 % (ninguna de 60 políticas cumple media ≥ y p5 ≥ −0.5 pp en 1/2/3x). En AIN habría ganado (on-chain ≥ 0.24982 a las 02:40 y a 0.30 después), pero es un evento en tendencia. El fill del SL vs trigger en BSC: mediana 0–0.5 %, p90 hasta ~1.8 % (AIN en la cola); con velas 1m no se puede evaluar `priceProtect`/`CONTRACT_PRICE`.
- **Vigilante** (`execution/protection.py`, cada 60 s, lo arranca `JobRunner.start`): si se llenó el SL o la venta → lanza un job de cierre normal (`trigger:"protection"`) que cierra la otra pierna; orden BSC a <12 h de expirar → la renueva + Telegram `PROTECTION_RENEWED`; seguro cancelado fuera de basyo → `PROTECTION_CANCELED`. Con el mark a < 2 % del SL (`HOT_PCT`) el loop baja a 10 s.
- **Llenados asimétricos (2026-10-25, `scripts/protection_study.py`, retirado; su motor vive en `scripts/_exec_engine.py`)** — velas 1m, 12 meses: CEX = 20 alts con spot Binance (`reports/protection_study_20261025.md`); BSC = 20 tokens solo-Alpha con el precio on-chain de la API pública de Binance Alpha (`/bapi/defi/v1/public/alpha-trade/klines`, `--venue bsc`, `reports/protection_study_20261025_bsc.md`):
  - **Caso A** (dispara el SL, el spot no se vende → spot desnudo): es la cola peligrosa y **on-chain es frecuente** (2x: 1117 eventos en 6022 entradas vs 25 en CEX; el precio on-chain va detrás del perp). δ = 0.5 % la reduce (BSC 1117 → 408, CEX 25 → 7) y es el mejor esperado en ambos. En BSC el esperado neto por evento de seguro es negativo (≈ −0.25 % de la entrada a 2–3x) vs positivo en CEX. El cierre vende el spot **taker directo** (sin ventana maker) cuando el short ya no existe.
  - **Caso B** (se vende el spot, el SL no): en media se gana (el spot hace mecha sobre el perp). **Short suelto** (`protection_json.status = "runner"`): si la venta spot se llenó **completa**, el vigilante registra la venta (`_apply_partial_close`, spot_qty → 0, `realized_price_pnl`) y deja el short con el SL duro + `TAKE_PROFIT_MARKET` closePosition a −caída del precio de venta (`place_runner_tp`, pierna `tp`); si no toca en el tiempo máximo → cierre normal (`triggered_by: runner_timeout`). Regla por venue (`RUNNER_RULES`): **CEX −5 % / 15 min**, **BSC −20 % / 1 h** (2x: +2.56 vs +1.89 recomprar ya; en CEX esa regla rinde peor). Verificado sin enviar órdenes: ccxt manda el TP a `/fapi/v1/algoOrder` (`TAKE_PROFIT_MARKET`, `closePosition`, `CONDITIONAL`) igual que el SL. Llenado parcial o fallo al poner el TP → cierre inmediato como antes. Alerta `SPOT_TP_RUNNER`; badge "SHORT SUELTO".
  - Descartado: trailing stop (peor en CEX, neutro en BSC). En CEX la mejora del runner es marginal (+0.1–0.2 pp por evento B).
- Solo posiciones nuevas (las previas al cambio no tienen seguros).

### Rutas
`/api/execute_open` (`{opportunity_id, capital, leverage, dry_run?, twap?}`; en BSC siempre espera basis), `/api/execute_close` (`{position_id, dry_run?, twap?}`, solo `auto`/`imported`), `/api/exec/jobs/<id>`, `/api/exec/jobs/active`, `/api/exec/jobs/<id>/cancel`, `/api/account/binance` (snapshot), `/api/account/binance/sync`, `/api/account/binance/multi_assets_off` (`{confirm:true}`), `/api/account/binance/import` (`{symbol}`), `/api/account/settings` (`{auto_transfer}`), `/api/account/wallet` (GET/POST `{private_key, accept_risk:true}`/DELETE).

### Frontend
Modal de ejecución con TWAP, simulación con leverage/liquidación/basis/fondos por wallet/sugerencia TWAP, progreso del job en vivo (reanuda al recargar). Posiciones: badges AUTO/IMPORTADA/BSC/FUNDING REAL, short/liq real, drift. Cuenta: panel Binance (saldos, modo, desactivar Multi-Assets, importar, transfer automático, sincronizar) y wallet BSC.

### Verificación
- `pytest tests/` (exchange y agregador simulados + jobs sobre SQLite).
- `python scripts/binance_sync_check.py` — chequeo **solo lectura** con `BINANCE_USER_API_KEY/SECRET` en `.env`.
- Dinero real: lo ejecuta el usuario desde la UI con montos mínimos.
