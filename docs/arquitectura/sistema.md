# Sistema: estructura, DB, scanner, rutas, despliegue (detalle movido desde CLAUDE.md el 2026-12-13)


## Estructura de directorios

```
app.py                  # Entry point Flask, wire de todos los componentes
config.py               # Variables de entorno → Config object
scanner/
  worker.py             # Monitor de fondo (threading), trigger event-driven
analysis/
  arbitrage.py          # Detección spot-perp y cross-exchange
  scoring.py            # Heurístico v11.0 (0–100) — fallback del modelo ML
  ml_features.py        # Feature-builder compartido (paridad train/inferencia)
  ml_scorer.py          # Prod: carga el .joblib y rankea (modelo manda)
  ml_confidence.py      # Prod: confianza/rango p10–p90 (no cambia el ranking)
  analysts.py           # Panel de analistas: votos, consenso 1–10, calibración, rachas, sizing
  opportunity_analysis.py # Modal "Análisis": series para gráficas + panel (caché por settlement)
  signal_features.py    # Features diarios de señales horarias (paridad offline/prod)
  indicators.py         # Momentum, z-score, percentil, régimen
  fees.py               # Estimación fees (CCXT + orderbook + fallback)
  ai_analyzer.py        # Prompts Gemini, parse JSON, COMPRAR/MANTENER/EVITAR
  switch_analyzer.py    # Evalúa conveniencia de cambiar posición
  funding.py            # FundingAggregator: acumulados 3d, APR, ingreso diario
exchanges/
  manager.py            # ExchangeManager CEX (CCXT), historial, spot check
  defi_manager.py       # DefiExchangeManager, historial desde snapshots DB
  trade_executor.py     # ÚNICA capa que coloca órdenes CEX (spot_perp pareado, TWAP, cross, reconcile)
  binance_account.py    # Cuenta Binance del usuario: permisos, modo, saldos, posiciones, income
  onchain_bsc.py        # Pierna spot on-chain BSC (wallet dedicada, tokens Alpha)
  dex_aggregator.py     # Binance Web3 API (HMAC) / 0x / KyberSwap (fallback por región) para swaps BSC
  kyber_limit_order.py  # Órdenes límite on-chain BSC (seguro de la pierna spot, 7 días)
execution/
  jobs.py               # Jobs de ejecución real en background + reconciliación
  account_sync.py       # Sync periódico de cuentas reales (snapshots, funding real, drift)
  protection.py         # Vigilante de seguros (SL/venta límite): cierra la otra pierna, renueva BSC
tests/                  # pytest: executor, jobs (SQLite), on-chain (mocks)
core/
  db_models.py          # Modelos SQLAlchemy (8 tablas)
  db_persistence.py     # CRUD sobre los modelos
  database.py           # init_db(), _run_migrations()
  state.py              # StateManager thread-safe (datos volátiles del scan)
  encryption.py         # encrypt_value / decrypt_value (Fernet)
  models.py             # Dataclasses: FundingRate, FundingHistory, SpotPerpOpportunity, CrossExchangeOpportunity
  persistence.py        # JSONPersistence (fallback sin DB)
api/
  routes.py             # Todas las rutas Flask (/api/*)
auth/
  routes.py             # Register, login, logout
portfolio/
  manager.py            # Capital summary, abrir/cerrar posiciones, PnL
  actions.py            # Detalles de acción para UI
notifications/
  email.py              # EmailNotifier (nombre legacy) → Telegram Bot API
frontend/               # Servicio Railway "web" (rootDirectory=/frontend)
  Caddyfile             # Estáticos + proxy /api /auth /health → $BACKEND_URL
  Dockerfile            # caddy:2.10-alpine
  site/
    index.html          # Landing pública (ruta /, /terms, /privacy) — dist/index.html de basyo
    app.html            # Dashboard (ruta /app). HTML estático: email y gate de login vía GET /auth/me en app.js
    static/
      app.js            # SPA frontend
      style.css         # Responsive mobile-first
      landing/          # Assets Vite de la landing (dist/assets/) — generados, no editar a mano
```

---

## Base de datos — Tablas

| Tabla | Propósito |
|-------|-----------|
| `users` | Cuentas de usuario (email, password_hash, terms_accepted_at) |
| `user_configs` | Config por usuario (capital, thresholds, Telegram encrypted) |
| `user_positions` | Posiciones abiertas con earnings y historial de pagos; `spot_qty`/`perp_qty`, `spot_venue`, `source` (manual/auto/imported), `earnings_source` (estimated/real), `job_id` |
| `user_history` | Posiciones cerradas para PnL histórico (columna `notes` para auditoría de ediciones manuales) |
| `user_exchange_keys` | API keys de exchanges cifradas (Fernet, **fail-closed**); usadas por sync y auto-ejecución |
| `user_account_snapshots` | Último estado real por (user, exchange): `binance` (saldos, posiciones, permisos, modo, importables, drift) y `bsc_wallet` |
| `execution_jobs` | Jobs de órdenes reales en background (open/close, TWAP), progreso y resultado |
| `user_wallets` | Wallet BSC dedicada del usuario (address + private key cifrada) |
| `scan_cache` | Último resultado del scan (opportunities_json, defi_json) |
| `funding_rate_snapshots` | 90 días de tasas históricas, dedup por (symbol, exchange, funding_ts) |
| `score_snapshots` | Evolución del score por oportunidad (ventana rolling 30 entradas) |
| `market_feature_snapshots` | Señales horarias por par Binance spot_perp (clave única symbol, exchange, `ts_hour` = inicio de la hora UTC en epoch s): tasa estimada del próximo pago, mark/index, basis spot–perp (mids del book; tokens Alpha: VWAP 1m on-chain), `spot_source`, `alpha_liquidity_usd`, OI y Δ1h, taker buy/sell, top long/short (posición), intervalo y cap/floor, volatilidad 7 d. Retención 120 d. Ver "Señales de mercado horarias" |
| `margin_inventory_snapshots` | USD prestables y tasa VIP 0 por hora en activos con funding ≤ 0 (`exchanges/margin_recorder.py`, `MARGIN_RECORD=1`). 180 d |

Las migraciones se aplican automáticamente al arrancar vía `_run_migrations()`. Para agregar columnas a tablas existentes, añadir `ALTER TABLE ADD COLUMN IF NOT EXISTS` al array `migrations` en `core/database.py`.

---

## Arquitectura del scanner (event-driven, no polling)

El scanner **no usa un intervalo configurable**. Funciona por eventos de pago de funding:

1. `ScannerWorker._monitor_loop()` corre cada 30s — zero llamadas API
2. Compara `next_funding_ts` de posiciones activas contra el tiempo actual
3. Triggers definidos en `scanner/worker.py:22-30` (2 triggers, consolidados de 3):
   - **Pre-pago** (`PRE_PAYMENT_SCAN_MINS = 10`): verifica que la tasa siga favorable, genera alertas
   - **Post-settlement** (`POST_SETTLEMENT_DELAY_SECS = 180`): se dispara cuando el settlement ocurrió hace ≥3 min. En ese momento el exchange ya expone la tasa exacta en `fetch_funding_rate_history` y `nextFundingTime` ya apunta al siguiente período. Un solo scan captura la tasa real del pago y refresca `next_funding_ts` (reemplaza el antiguo POST de 1 min + REFRESH de 5 min).
   - **Force scan**: botón "Escanear" en UI o `POST /api/force`
4. Para **cross_exchange**, cada pierna (long y short) se evalúa independientemente para PRE y POST según su propio `next_funding_ts` e intervalo.

   - **Scan horario** (`PERIODIC_SCAN_SECS`, a :04 UTC tras los settlements): corre aunque no haya posiciones (desde 2026-10-22). Antes, sin posiciones el bot quedaba mudo y no escribía snapshots.

### Señales de mercado horarias (Fase 2, `exchanges/market_features.py`)

Binance guarda solo ~30 d de OI y ratios por API → se recolectan ya para entrenar el modelo de la Fase 3.
- **Cuándo**: al final de `_run_scan_inner`, la **primera vez que escanea en cada hora UTC** (el scan horario
  garantiza ≥1 scan por hora; si el primero es un scan por evento, ese cuenta). Hilo en background; si no
  guarda nada o falla, se reintenta en el siguiente scan. Solo candidatos Binance de `spot_perp_opps`.
- **Costo**: 4 llamadas de todos-los-símbolos (`/fapi/v1/premiumIndex`, `/fapi/v1/fundingInfo`, bookTicker spot
  y perp) + 3 por símbolo en `/futures/data` (`openInterestHist`, `takerlongshortRatio`,
  `topLongShortPositionRatio`; 1000 req/5 min por IP → paceadas a `DATA_MIN_INTERVAL` = 0.32 s, ~4 min con
  250 pares) + klines 1d del perp una vez por símbolo y día (vol 7 d). Mismo cliente ccxt/proxy que
  `exchanges/manager.py`. 5 errores seguidos en `/futures/data` → se omite OI/ratios del resto.
- **Tolerancia**: una fuente caída deja NULL en sus columnas; el upsert (`upsert_rows`, Postgres/SQLite) usa
  `COALESCE` → un NULL no pisa un valor ya guardado en la misma hora. Purga diaria > 120 d (`purge_old`).
- **Definiciones** (compartidas con el backfill): `basis_pct = (perp_mid − spot_mid)/spot_mid × 100`;
  `oi_change_1h_pct` del par de puntos 1h; `taker_buy_sell_ratio` = última hora cerrada; `volatility_7d` =
  desvío de 7 log-retornos de los últimos 8 cierres diarios completos; `funding_interval_hours` = 8 si el
  símbolo no aparece en `fundingInfo`.
- **Backfill offline**: `python scripts/market_features_backfill.py [--days 30] [--symbols BTC,ETH]` → 
  `cache/binance/market_features.csv` (fusiona con el CSV previo: correrlo cada <30 d acumula historia).
  Basis desde cierres de velas 1h (no mids); sin tasa estimada/intervalo/cap (no hay historia por API).
- **Historia larga**: data.binance.vision publica `futures/um/daily/metrics/<SYM>` (OI, top trader
  long/short, taker vol ratio cada 5 min) **desde 2020** → para la Fase 3 no hace falta esperar a acumular.
- Tests: `tests/test_market_features.py`.

El historial de funding por candidato se cachea hasta el próximo settlement del par (máx. 1 h, `exchanges/manager.py:fetch_funding_history`) → el scan horario casi no gasta llamadas. Los intervalos de funding de Binance se refrescan cada 15 min (`FUNDING_INTERVALS_TTL`).

### Captura exacta de la tasa al pago

Antes del cambio, `_record_earnings` grababa `cfr` (la tasa "vigente" al scan) y `time.time()` (el momento del scan) con un desfase de 5-15 s respecto al settlement real. Ahora:

- `_resolve_settlement_rate(exchange, symbol, settlement_ts, fallback)` en `scanner/worker.py` obtiene la tasa histórica del exchange para el timestamp exacto del settlement:
  - **CEX**: `ExchangeManager.fetch_settlement_rate()` → CCXT `fetch_funding_rate_history`, busca la entrada más cercana dentro de `SETTLEMENT_RATE_TOLERANCE_SECS = 120s`.
  - **DeFi**: `DefiExchangeManager.fetch_settlement_rate()` → query sobre `funding_rate_snapshots` filtrando por `funding_ts` dentro de tolerancia.
  - Si no hay match, usa `fallback=cfr` con un `log.warning`.
- `_record_earnings` acepta `payment_ts` (float, segundos) y lo usa como `ts` del payment record en `payments_json`. `last_earn_update` sigue siendo `now` (es la cota para `_count_payments_since`).
- El log `Settled <sym>@<ex> ts=...: cfr=X% historic=Y%` permite observar la divergencia corregida en producción.

## Tipos de oportunidad

| Modo | Estrategia | Archivo clave |
|------|-----------|--------------|
| `spot_perp` | Long spot + Short perp, mismo exchange | `analysis/arbitrage.py:_analyze_spot_perp()` |
| `cross_exchange` | Long perp exchange A + Short perp exchange B | `analysis/arbitrage.py:_analyze_cross_exchange()` |
| `defi` | Short perp en DeFi (sin hedge spot) | `exchanges/defi_manager.py` + cross_exchange path |

El historial DeFi se construye desde `funding_rate_snapshots` (no hay API histórica en DeFi). Ver `exchanges/defi_manager.py:fetch_funding_history()`.

**Posiciones CEX+DeFi**: `api/routes.py:/api/positions` y `/api/positions/ai` combinan `all_data + defi_data` para resolver ambas piernas. `current_fr = short_fr − long_fr` con tasas vigentes de ambos exchanges; `mins_next = min(next_payment_CEX, next_payment_DeFi)`. La actualización de earnings en `_monitor_tick` ya usaba `combined` desde antes.

---

## Dashboard de earnings (Posiciones tab)

Encima del listado de posiciones, la tab "Posiciones" muestra:

- **Capital bar** (existente): Total, En uso, Disponible, Ganancia, contador de posiciones, botón IA.
- **KPI widgets** (`#earnings-kpis`): Hoy (con delta vs ayer), 7 días (con APR realizado), 30 días, Total (activas + cerradas all-time). Verde/rojo según signo. `frontend/site/static/app.js:loadDailyEarnings()` y `renderEarningsKpis()`.
- **Gráfica con toggle** (`#earnings-chart`): 
  - **Cumulativo activas** (default): líneas multi-color por posición sobre `payments_json[].cumulative`, ignora entries con `kind:"manual_adjust"` para no romper la curva. 
  - **Diario total**: bar chart sobre `series[]` del endpoint, una barra por día (verde si neto≥0, rojo si <0). Incluye cerradas.

Datos provistos por `GET /api/earnings/daily?days=30` → `DBPersistence.aggregate_daily_earnings()` en `core/db_persistence.py`. Bucketing por día local del servidor. Limitación documentada: `realized_apr_7d` usa `capital_in_use` actual como aproximación (no series histórica de capital).

## Notificaciones Telegram

**Cada usuario** gestiona sus propias credenciales (modelo self-service):

1. Crear bot con `@BotFather` → obtener Bot Token
2. Enviar `/start` al bot → obtener Chat ID via `@userinfobot`
3. Pegar ambos en Config del dashboard → "Prueba Telegram"

**Flujo de envío:**
- `scanner/worker.py:_dispatch_alerts_per_user()` — agrupa alertas por `user_id`, carga credenciales de cada usuario desde DB y las pasa **explícitamente** a `email_notifier.send_alerts(alerts, chat_id=..., token=...)`. No muta el estado compartido (elimina carrera entre usuarios concurrentes). Alertas huérfanas (sin `user_id`) se descartan con `log.warning` en vez de routearse al último chat en memoria.
- `scanner/worker.py:_broadcast_alerts_all_users()` — oportunidades excepcionales → todos los usuarios con notificaciones activas (mismo mecanismo de credenciales explícitas).
- `notifications/email.py:_send_telegram(text, chat_id, token)` — POST JSON a `api.telegram.org/bot{TOKEN}/sendMessage`. Acepta credenciales por parámetro; cae a las del state como fallback (path de test).
- `notifications/email.py:build_alert_dedup_key(alert)` — única fuente de verdad para la dedup_key: `f"{type}:{user_id}:{symbol}:{exchange}:{bucket}"` donde `bucket` es `funding_ts` (ms o s) para alertas window-bound, o `_exc_bucket` (`YYYYMMDD`) para broadcasts diarios.
- `notifications/email.py:valid_telegram_creds(chat_id, token)` — validación de formato barata antes de golpear la API (chat_id numérico ≥5 chars, token con `:` y ≥20 chars). Si falla, log único por usuario y skip.

**Tipos de alerta:** `CLOSE_SUGGESTED` (dos settlements seguidos sin cobrar: último pago ≤0 y el próximo también), `RATE_REVERSAL` (informativa, una vez por posición), `NAKED_SPOT` (crítica: short desaparecido con spot en manos), `LIQUIDATION_RISK` (short a <20% de liquidación), `PRE_PAYMENT_UNFAVORABLE`, `SL_TP_REVIEW`, `EXCEPTIONAL_OPPORTUNITY`, `SWITCH_OPPORTUNITY`, `POSITION_CLOSED`, `SPOT_TP_RUNNER` (venta spot llenada: short suelto con TP; CEX −5 %/15 min, BSC −20 %/1 h), `EXCHANGE_GEOBLOCKED` (crítica, diaria por usuario: el sync de Binance recibe 451 geográfico), `REBALANCED` /
`REBALANCE_FAILED` (rebalanceo spot→margen hecho / incompleto con USDT por mover a mano); con botón Pausar/Reanudar). Con `tg_actions_enabled`, `CLOSE_SUGGESTED` y `EXIT_ZONE` (vigilante de salida) llevan botón "Cerrar", y `EXEC_WAIT_EXPIRED` de un cierre, "Seguir esperando" / "Cerrar ya".

---

## Config de usuario (campos activos)

| Campo | Efecto real |
|-------|-------------|
| `total_capital` | Valida capital disponible al abrir posición (`portfolio/manager.py:43`) |
| `max_positions` | Bloquea abrir más posiciones (`portfolio/manager.py:68`) |
| `min_volume` | **Filtro de display** (panel Filtros, client-side). Persistido para recordarlo entre sesiones; ya **no** gatea el scan. El scan usa un piso bajo y fijo `SCAN_MIN_VOLUME` (`scanner/worker.py`). |
| `min_apr` | **Filtro de display** (panel Filtros, client-side). Ya no se filtra en `/api/opportunities`. |
| `min_score` | **Filtro de display** (panel Filtros, client-side). Ya no se filtra en `/api/opportunities`. |
| `min_stability_days` | **Filtro de display** (panel Filtros, client-side, sobre `estimated_hold_days`). Ya no se filtra en `/api/opportunities`. |
| `allowed_exchanges` | **Filtro de display** (panel Filtros, client-side): CSV de exchanges a mostrar; `""` = todos. Matchea `exchange`/`long_exchange`/`short_exchange`. |
| `alert_minutes_before` | Dispara `PRE_PAYMENT_UNFAVORABLE` N minutos antes del pago |
| `email_enabled` | Master switch de notificaciones Telegram |
| `tg_chat_id` / `tg_bot_token` | Credenciales Telegram (token cifrado con Fernet) |

`scan_interval` existe en la tabla DB pero **no se usa** — el scanner es event-driven.

### Filtros unificados de oportunidades (panel Filtros)

Todos los filtros de la lista viven en **un solo panel "Filtros"** en la pestaña
Oportunidades (`frontend/site/app.html`, `frontend/site/static/app.js`), aplicados **en vivo
client-side** sobre la lista completa que devuelve el backend, válidos tanto para
CEX como DeFi. Antes estaban dispersos: los inputs APR/Score del toolbar estaban
muertos (disparaban un reload pero su valor nunca se leía) y los reales vivían en
la pestaña Config filtrando server-side.

- `frontend/site/static/app.js:sortAndFilter()` filtra por `apr` / `score` / `estimated_hold_days`
  / `volume_24h` / exchange + búsqueda por símbolo. El volumen `0`/desconocido
  (DeFi) **no oculta** la oportunidad.
- Los valores se persisten en `user_configs` vía `/api/config` (debounced) y se
  cargan con `loadFilters()` al iniciar. La pestaña Config solo conserva
  `total_capital`, `max_positions`, `alert_minutes_before` y Telegram.
- `/api/opportunities` y `/api/defi_opportunities` devuelven la lista **completa**
  (sin filtrar para display); el panel es la única fuente de verdad.
- El scan corre con `SCAN_MIN_VOLUME` (piso bajo fijo) para un universo amplio; en
  el gate cross-exchange, `volume_24h == 0` (desconocido en DeFi) **pasa** en vez
  de excluir la pierna (`analysis/arbitrage.py`).

---

## Estimación de fees (v2)

`analysis/fees.py` calcula entry + exit fees por separado:

1. **CCXT real-time**: carga fees del exchange via `fee_loader.py` (lazy, cacheado)
2. **Orderbook slippage**: VWAP estimado para el tamaño de la posición
3. **Fallback**: tabla hardcoded por exchange si CCXT falla

El usuario puede sobreescribir fees con valores reales una vez que la posición está abierta (campo `entry_fees_real` / `exit_fees_real` en `user_positions`).

---

## IA / Análisis LLM

**Bajo demanda** (desde 2026-10-25; antes corría en cada scan sobre el top-5). Botón "Analizar con IA"
por oportunidad y por posición. **El veredicto es determinista; Gemini 3.1 Flash-Lite solo lo explica**
(`gemini-3.1-flash-lite`, `google-genai`). Motivo: las reglas fijas del prompt viejo (`z>=2 → EVITAR`)
contradecían al modelo — los picos Alpha rentables tienen z alto — y casi siempre salía EVITAR.

- **Oportunidad** (`POST /api/opportunities/<id>/ai`, body `{capital}`, caché 30 min por settlement):
  `opportunity_verdict` → `ENTRAR` (Net APR predicho ≥ `ENTER_NAPR`=5), `ESPERAR` (0–5), `NO ENTRAR`
  (≤0), `SIN MODELO`. Devuelve `facts` con tabla por leverage 1/2/3x (`roc` sobre capital = napr·L/(L+1),
  `usd_d`, `liq`) y `lev_rec` (Alpha 2x, CEX 3x, `RECOMMENDED_LEV`); Gemini agrega `analysis`, `risks`,
  `watch`, `leverage`.
- **Posición** (`POST /api/positions/ai`, body opcional `{position_id}`): `position_verdict` → `CERRAR`
  (dos pagos seguidos ≤0 o `switch_analyzer` = SWITCH), `VIGILAR` (último pago ≤0 o >30 d), `MANTENER`.
  El LLM no puede cambiar la señal (se sobrescribe tras parsear).
- Sin API key o ante 429/timeout se devuelve el veredicto con su razón (nunca vacío). 3 keys rotadas
  (`GEMINI_API_KEY_1/2/3`).

---

## Variables de entorno requeridas

```bash
DATABASE_URL          # PostgreSQL URI (Railway: PGSQL_URL)
SECRET_KEY            # Flask session secret
FERNET_KEY            # Cifrado Fernet (generar: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
GEMINI_API_KEY_1      # Gemini 3.1 Flash-Lite (gratuito en aistudio.google.com)
GEMINI_API_KEY_2      # (opcional, rotación)
GEMINI_API_KEY_3      # (opcional, rotación)

# CEX API keys (opcional — sin ellas funciona con datos públicos)
BINANCE_API_KEY / BINANCE_API_SECRET
BYBIT_API_KEY / BYBIT_API_SECRET
OKX_API_KEY / OKX_API_SECRET / OKX_PASSPHRASE
BITGET_API_KEY / BITGET_API_SECRET

# Opcionales
COINGLASS_API_KEY     # Datos adicionales de mercado
ENABLED_EXCHANGES     # Default: binance (foco Binance desde 2026-10-22; otros CEX por env)
ARBITRAGE_MODES       # Default: spot_perp (cross_exchange por env; su auto-ejecución está bloqueada)
DEFI_ENABLED          # =1 → reactiva el scan DeFi (default apagado)
MAX_LEVERAGE          # tope de leverage de /api/execute_open (default 3; decisión 2026-10-25)
AUTO_UNWIND_ON_LIQ    # =1 → si el short desaparece (liquidado) el vigilante vende el spot (default: solo alerta CRITICAL)
TRADE_SANDBOX         # =1 → auto-ejecución en test (Binance: demo trading; resto: set_sandbox_mode)
ONCHAIN_ENABLED       # =1 → habilita la pierna spot on-chain BSC (tokens solo-Alpha)
DEX_AGGREGATOR        # binance (default, Web3 API, fallback auto a KyberSwap) | 0x | kyber
BINANCE_WEB3_API_KEY / BINANCE_WEB3_API_SECRET   # web3.binance.com/en/dev-portal (permisos Trading + Transaction)
ZEROX_API_KEY         # si DEX_AGGREGATOR=0x
BSC_RPC_URL           # default https://bsc-dataseed.bnbchain.org
BSC_LOGS_RPC_URL      # solo local (scripts/ops_review.py --fetch chain): RPC con eth_getLogs histórico
BSC_MEV_PROTECTION    # default 1 (broadcast por mempool privada)
BSC_PRIVATE_RPC_URL   # RPC anti-MEV de BSC para transmitir cuando el agregador no tiene broadcast (Kyber); vacío = RPC público
EXCHANGE_PROXY_URL    # socks5h://user:pass@ip:puerto — salida a exchanges vía VPS (geobloqueo); vacío = directo
REBALANCE_ENABLED     # =1 → el vigilante dispara el rebalanceo spot→margen (default apagado)
TAIL_PENALTY          # el score de los tokens Alpha usa el APR descontado por riesgo de desplome (analysis/tail_risk.py; default 1, 0 lo apaga)
ZONE_RULES            # entrada, salida y venta del spot en el SL dentro de la zona favorable (analysis/exit_rule.py; default 1, 0 = reglas anteriores)
EXIT_WATCH            # vigilante de salida por posición BSC con aviso a Telegram (execution/exit_watch.py; default 1)
MARGIN_RECORD         # =1 → registra cada hora préstamo y tasa de margin de activos con funding ≤ 0 (sin órdenes; default 0)
REBALANCE_FRACTION    # fracción del camino ancla→SL que dispara el rebalanceo (default 0.6)
PUBLIC_BASE_URL       # URL pública (https) para el webhook de botones de Telegram (default https://basyo.app)
```

> Nota: las API keys globales de CEX (arriba) son para datos públicos del scanner. La **auto-ejecución** usa las keys *por usuario* guardadas en `user_exchange_keys` (tab Cuenta), no estas.

---

## Gestión de memoria (proceso long-running en Railway)

El proceso corre indefinidamente — varias estructuras in-memory fueron acotadas para evitar crecimiento continuo:

| Estructura | Archivo | Límite aplicado |
|---|---|---|
| `_notified_alerts` (set) | `scanner/worker.py` | Reset cuando supera 500 entradas (`_cleanup_events`) |
| `_sl_tp_review_sent` (dict) | `scanner/worker.py` | Purga entradas con >24h (`_cleanup_events`) |
| `_switch_results` (dict) | `scanner/worker.py` | Descarta posiciones cerradas al final de `run_switch_analysis` |
| `_sent_cache` (dict) | `notifications/email.py` | Purga entradas con TTL vencido (×10 del cooldown) en cada `send_alert` |
| `_hist_stats_cache` (module dict) | `core/db_persistence.py` | Cap de 300 entradas; elimina la mitad más antigua cuando se supera |

`_scanned_events` ya tenía su propio reset a 200 entradas desde antes.

---

## switch_analyzer.py — notas de implementación

`analysis/switch_analyzer.py` compara la posición actual contra las top 15 oportunidades del último scan. Aspectos importantes para futuras ediciones:

- **Clave de identificación mode-aware**: para `spot_perp` la clave es `symbol_exchange`; para `cross_exchange`/`defi` es `symbol_longExchange_shortExchange`. El helper interno `_opp_key(opp)` construye esta clave. Usar siempre este helper al comparar oportunidades contra la posición actual.
- **Campo de tasa según mode**: `spot_perp` → `funding_rate`; `cross_exchange`/`defi` → `rate_differential`. El mismo patrón aplica a `candidate_risk_factor` para el fallback de `settlement_avg`.
- **`current_market_rate` para cross-exchange**: se recomputa desde las dos piernas (`short_fr − long_fr`) en lugar de buscar por un único campo `"fr"`.
- **`avg_rate` zero-safe**: la comparación usa `if avg_rate is not None and avg_rate != 0` en lugar de `or` para preservar valores legítimamente iguales a cero.
- **Switch analysis es on-demand**: se llama desde `/api/positions/ai`, no desde el loop del monitor.
- **Gate de rotación con modelo** (`rotation_gain_ok`, desde 2026-10-25): SWITCH solo si
  (napr_alt − napr_actual_ajustado)·14 d > fee de entrada de la alternativa + 2 % del nocional
  (`ROTATION_MARGIN`). Backtest `reports/rotation_policy_20261025.md`: margen 0 → 28.0 % anual (pierde
  por fees), sin rotar 29.3 %, margen 2 % → 34.6 %. Con modelo no aplica el atajo por `health_score < 30`.

---

## Arquitectura de rutas

| URL | Auth | Template / handler |
|-----|------|--------------------|
| `GET /` | Pública | **web (Caddy)** → `frontend/site/index.html` (landing + modal login/registro) |
| `GET /app` | Pública (gate en cliente) | **web (Caddy)** → `frontend/site/app.html`; `app.js:loadMe()` llama `/auth/me` y si 401 → `/?login=1` |
| `GET /terms`, `/privacy`, `/<otra-ruta-SPA>` | Pública | **web (Caddy)** `try_files {path} /index.html` — react-router monta la página en cliente |
| `POST /auth/login` | Pública | JSON `{ok, msg}` — Flask-Login cookie |
| `POST /auth/register` | Pública | JSON — requiere `terms_accepted: true` en body; setea `users.terms_accepted_at` |
| `POST /auth/logout` | Autenticado | JSON — redirigir a `/` tras logout |
| `GET /auth/me` | Autenticado | JSON `{ok, user}` — devuelve 401 JSON si no auth |
| `GET /auth/page` | Pública | `301 → /?login=1` (compat deep-links) |
| `GET /health` | Pública | JSON (healthcheck Railway). **503** si `USE_DB` y la DB no inicializó → Railway no promueve el deploy |
| `GET /api/*` | `@auth_required` | JSON — 401 JSON si no auth |
| `GET /api/opportunities` | `@auth_required` | Lista **completa** (sin filtrar para display); los filtros se aplican client-side en el panel Filtros. Recalcula `mins_to_next` y enriquece con `score_trend`. |
| `GET /api/earnings/daily?days=N` | `@auth_required` | Rollup diario combinando activas + cerradas: `{today, yesterday, last_7d, last_30d, all_time, realized_apr_7d, series:[{date, earned, fees, net}]}` |
| `PATCH /api/positions/<id>/earnings` | `@auth_required` | Body `{earned: float}` — override absoluto reseteable: setea `earned_real` + `last_earn_update=now`, agrega entry `kind:"manual_adjust"` a `payments_json`. Próximos settlements se acumulan encima. |
| `PATCH /api/history/<id>/earnings` | `@auth_required` | Body `{earned?, fees?}` — edita posición cerrada, recalcula `net_earned`, registra en `notes`. |
| `POST /api/account/exchange_keys/test` | `@auth_required` | Body `{exchange}` — valida las API keys guardadas vía `fetch_balance`. Devuelve `{ok, msg, usdt_balance?}`. |
| `POST /api/execute_open` | `@auth_required` | Body `{opportunity_id, capital, leverage?, dry_run?}` — coloca las órdenes reales (CEX only) vía `trade_executor`, guarda la posición con `auto_executed=True` y fills reales. `dry_run:true` simula sin enviar. |
| `POST /api/execute_close` | `@auth_required` | Body `{position_id, dry_run?}` — coloca las órdenes inversas a market y cierra con `exit_fees_real` reales. |

**Flujo unauthenticated:** `GET /app` (estático) → `loadMe()` recibe 401 de `/auth/me` → `location = '/?login=1'` → landing abre modal login.  
**Flujo logout:** `POST /auth/logout` → `window.location = '/'` (en `frontend/site/static/app.js:doLogout`).  
**Flujo delete-account:** `DELETE /api/account` → éxito → `window.location = '/'`.

### Páginas legales (Términos y Privacidad)

`/terms` y `/privacy` son rutas del SPA React (no de Flask). Caddy las atrapa con `try_files {path} /index.html` y sirve la landing; react-router monta `<TermsOfService />` o `<PrivacyPolicy />` desde `src/pages/`. El layout legal compartido vive en `src/components/legal/LegalLayout.tsx`.

El registro en `/auth/register` exige `terms_accepted: true` en el body o devuelve 400. Persistimos la marca de tiempo en `users.terms_accepted_at` para auditoría legal. El frontend muestra un checkbox en `AuthModal.tsx` (tab Registro) con links a `/terms` y `/privacy` en `target="_blank"`.

Para editar los textos legales: modificar `src/pages/TermsOfService.tsx` y `src/pages/PrivacyPolicy.tsx` en basyo, recompilar.

### Cómo editar la landing

El `frontend/site/index.html` es un shell de 28 líneas — solo meta tags y el `<div id="root">`. El contenido visible está en el bundle JS (`frontend/site/static/landing/assets/index-*.js`).

**Cambios editables directamente:**
- Meta tags SEO (título, description, og:image) → `frontend/site/index.html`
- Favicon → reemplazar `frontend/site/static/landing/favicon.png`

**Cambios de contenido (textos, secciones, colores, CTAs)** requieren recompilar el source React:
1. El source está en `/home/user/basyo` (clonado en el sandbox, rama `claude/integrate-landing-auth`).
2. Editar los `.tsx` correspondientes.
3. `cd /home/user/basyo && npm run build`
4. Copiar output:
   - `dist/index.html` → `frontend/site/index.html`
   - `dist/assets/*` → `frontend/site/static/landing/assets/`
5. Commit + push en `funding_rate_bot` → Railway redeploya `web` (y el bot).

El repo [`Jeftewan/basyo`](https://github.com/Jeftewan/basyo) en GitHub está **deprecado** — ya no se usa para deploy. El source de referencia vive en el sandbox.

---

## Despliegue Railway (proyecto `practical-magic`)

| Servicio | Fuente | Rol |
|---|---|---|
| `FUNDING_RATE_BOT` | repo raíz, Railpack + `Procfile` | API Flask + scanner. Healthcheck `/health`. Sin dominio público necesario (lo consume `web` por red privada). |
| `web` | `rootDirectory=/frontend`, `Dockerfile` | Caddy en `basyo.app`. Healthcheck `/`. Var `BACKEND_URL=http://${{FUNDING_RATE_BOT.RAILWAY_PRIVATE_DOMAIN}}:${{FUNDING_RATE_BOT.PORT}}`. |
| `Postgres` | plugin | `DATABASE_URL` |

- Healthcheck y root dir viven en la **configuración del servicio** (no en `railway.json`: Railway deprecó Config as Code el 2026-12-01).
- **Sin watch paths**: con ellos Railway marcó el merge del PR #98 como `SKIPPED` ("No changes to watched files") en ambos servicios. Todo push a `main` redeploya los dos (Caddy tarda segundos).
- Bot: `PORT=8080` (lo referencia `web`) y `MALLOC_ARENA_MAX=2` (glibc + threads fragmenta; RAM base era ~0.78 GB).
- **Salida a exchanges (proxy)**: desde el deploy del 2026-10-18 01:05 UTC (PR #102, coincidencia: el código no influye) la IP de salida de Railway (asia-southeast1) recibe **451** de Binance ("restricted location") y **403 CloudFront** de Bybit. **Causa raíz:** desde ese deploy la región Singapur sale por el bloque propio de Railway `152.55.188.0/22` (AS400940), que ipinfo/ip-api geolocalizan en **San Francisco, US** (mal geolocalizado); el último deploy OK fue el de PR #101. Geolocalización de los prefijos de AS400940 (muestreo 2026-10-18): `208.77.246.0/23` → SG, `152.55.184.0/22` y `208.77.244.0/23` → **NL**, `152.55.176.0/22`/`152.55.180.0/22`/resto → US. **Estado actual: el bot corre en EU West (Amsterdam)** (`railway scale eu-west=1 southeast-asia=0`): sale por `152.55.184.x` (NL) y Binance/Bybit responden 200 (scan 3017 pares). Postgres y `web` están en us-west2, así que la latencia a DB no empeora. ⚠ La Binance **Web3 API** (on-chain BSC, `ONCHAIN_ENABLED=1` en prod) bloquea NL → en Amsterdam el spot on-chain no funciona hasta volver a SG o usar `DEX_AGGREGATOR=0x`. Ticket abierto a Railway para corregir el geofeed de `152.55.188.0/22`: https://station.railway.com/questions/southeast-asia-egress-ips-152-55-188-0-5c5acecd (el bloque NL tuvo el mismo error hace ~5 meses y lo corrigieron). Cuando ipinfo muestre SG para `152.55.188.x`, se puede volver a `southeast-asia=1` y verificar el log `Egress exchanges`. IPv6 no aplica (Binance/Bybit sin AAAA). Static Outbound IPs (plan Pro) solo sirven si sus IPs geolocalizan fuera de US — verificarlo antes de redeployar. Detección: `exchanges/net.py` (`is_geoblock_error`, `geoblocked()`), `log.error` si el país de salida está en `BLOCKED_COUNTRIES`, `/health → egress {country, proxy, geoblocked}` y alerta `EXCHANGE_GEOBLOCKED` desde el sync. Solución: proxy SOCKS5 propio (`gost`) en un VPS de país permitido (`scripts/proxy_vps_setup.sh`) + `EXCHANGE_PROXY_URL`. `exchanges/net.py` lo aplica **solo** a ccxt (`manager.py`, `trade_executor._build_client` → también `binance_account`), Web3 API/0x y la token list Alpha; Postgres/Telegram/Gemini/DeFi/RPC BSC salen directo (no usar `HTTPS_PROXY` global). Al arrancar se loguea `Egress exchanges: <país> <ip> via ...`. Diagnóstico: `python scripts/egress_check.py` (con/sin proxy). La IP del VPS es la de la whitelist de las API keys.
- RAM ccxt: las instancias de solo lectura de `exchanges/manager.py` cargan solo spot + linear/swap y descartan `market['info']` (`_ensure_markets`); el spot check reusa esos mercados. `trade_executor` usa clientes propios, no afectados.
- CLI: `railway ... -p 7dc7767e-983c-45a6-afc0-be5210dee632 -e production -s <servicio>` (el repo no está linkeado).

---

## Pendiente / Lo que falta

### Funcionalidad incompleta (infraestructura lista, falta conectar)

- **Auto-trading CEX**: ✅ implementado (ver sección "Binance en vivo"). Botón "Ejecutar" por oportunidad + "Cerrar (auto)" por posición colocan órdenes reales vía las API keys del usuario. Spot de tokens solo-Alpha vía wallet BSC dedicada (`ONCHAIN_ENABLED`). **Pendiente**: auto-trading DeFi (Hyperliquid/GMX/Aster/Lighter/Extended) y Bitget Onchain — siguen en flujo manual.
- **Coinglass**: cliente existe en `coinglass/client.py`, no integrado en el flujo principal.

### Mejoras identificadas

- **Binance en vivo — pendientes**: (1) Web3 API bloquea regiones US/NL/GB → hoy el bot está en Amsterdam (NL) por el geobloqueo de Singapur: on-chain requiere volver a SG cuando Railway corrija `152.55.188.0/22` o usar 0x (validar con un swap mínimo); (2) actualizar Términos/Privacidad (custodia de la wallet dedicada) en el source React de la landing; (3) reconciliación automática de jobs on-chain interrumpidos; (4) Portfolio Margin (`papi`) no soportado; (5) IP fija de salida → resuelta con el VPS proxy (`EXCHANGE_PROXY_URL`); (6) la ejecución automática `cross_exchange` se eliminó (2026-11-10): solo flujo manual.

- **DeFi history fiabilidad**: `fetch_funding_history` en `defi_manager.py` depende de que los snapshots existan en DB. En deploys nuevos o símbolos nuevos, thin-history (<5 muestras) da scoring neutro — correcto pero subóptimo para toma de decisiones. Nota: GMX, Aster, Lighter y Extended reportan `volume_24h=0`; el gate de volumen del scan trata ese `0` (desconocido) como **pasa**, así que estos pares ya no quedan excluidos (el filtro de volumen real es de display, client-side).
- **Scoring DeFi bajo (pendiente)**: los modos `cross_exchange`/`defi` puntúan bajo de forma estructural — consistency (46) + stability (21) = 67% del score se calculan sobre el *diferencial* (`period_diffs`), que cambia de signo mucho más que una tasa única → streak/consistencia bajos, CV alto. A esto se suma thin-history y `volume_24h=0`. **Pendiente** (otro plan): `defi_opportunity_score()` separado con umbrales heurísticos, tras verificar cuántos snapshots/muestras hay acumulados.
- **Alertas sin posiciones activas**: el scanner solo corre cuando hay posiciones abiertas o se fuerza manualmente. Si no hay posiciones, las oportunidades excepcionales no se escanean automáticamente.
- **Tests**: suite pytest solo para ejecución/sync (`tests/`); el resto depende del syntax check via `python -c "import ast; ast.parse(...)"`.
- **Rate limits DeFi**: los adaptadores DeFi no tienen retry exponencial ante errores HTTP 429/503.
- **Legacy columns**: `user_configs` tiene `wa_phone`, `wa_apikey_encrypted`, `scan_interval` — columnas de versiones anteriores. No se usan, pueden limpiarse con una migración DROP COLUMN cuando sea conveniente.

### Deuda técnica menor

- `notifications/email.py` se llama `EmailNotifier` por compatibilidad histórica (era CallMeBot WhatsApp). Sin urgencia de renombrar ya que el nombre interno no afecta al usuario.
- `scripts/migrate_json_to_db.py` referencia campos legacy (`wa_phone`, `scan_interval`). No afecta producción.
- `portfolio/actions.py` tiene lógica de display parcialmente duplicada con `portfolio/manager.py`.

## Últimos commits relevantes

| Hash | Cambio |
|------|--------|
| `29cfc04` | feat(filters): unificar filtros de oportunidades en un panel (APR/score/días/volumen + filtro por exchange) aplicado en vivo client-side; `/api/opportunities` deja de filtrar para display; scan con piso `SCAN_MIN_VOLUME`; DeFi `volume_24h=0` ya no se excluye; nueva columna `user_configs.allowed_exchanges` |
| `pending` | feat(positions): minidashboard de earnings (KPIs hoy/7d/30d/total + chart toggle cumulativo/diario), edición manual de earnings en activas y cerradas, limpieza flujo Telegram (credenciales explícitas sin mutar state, dedup_key consolidada, validación de formato, drop orphan alerts, fix logs legacy WhatsApp) |
| `ec872cd` | feat(routing): landing pública en `/`, dashboard SPA en `/app`, login modal en landing |
| `85b4f6a` | Fix timing captura tasa al pago: fetch_settlement_rate CEX/DeFi, triggers 3→2 |
| `f410ecb` | RAM: acotar caches in-memory; fix switch_analyzer cross-exchange (opp_rate, current_score, market_rate) |
| `f6ae4a7` | Fix min_volume por pierna en DeFi/CEX+DeFi, indicadores cross, current_fr en posiciones |
| `a344317` | Quitar campo `scan_interval` (muerto) del frontend y API |
| `310bbca` | Migrar notificaciones de CallMeBot WhatsApp a Telegram Bot API |
| `7d853dd` | Scoring v10.5: normalizar a 100, mode-aware, historial DeFi desde snapshots |
| `0f5229a` | Fix hora del último scan (epoch → HH:MM:SS local) + auditoría prompt IA |
| `b6a69cc` | Scoring v10.4 + rebalanceo prompt IA (evitar sesgo hacia EVITAR) |
| `d760348` | Estimación de fees realista + edición de fees reales por posición |
| `7ecf2dd` | Fix observabilidad rate snapshots + guards timestamps stale |

## Comandos útiles

```bash
# Arrancar en desarrollo
python app.py

# Arrancar en producción (Railway usa Procfile)
gunicorn app:app --bind 0.0.0.0:$PORT

# Verificar sintaxis de archivos Python
python -c "import ast, sys; [ast.parse(open(f).read()) for f in sys.argv[1:]]" **/*.py

# Generar FERNET_KEY
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# Force scan manual
curl -X POST http://localhost:5000/api/force

# Evaluar el scoring actual (local, read-only sobre la DB)
pip install -r requirements-dev.txt
python scripts/scoring_backtest.py

# Re-optimizar pesos del scoring (genera candidato + reporte, no aplica)
.\run_optimizer.ps1 --trials 20          # prueba rápida
.\run_optimizer.ps1                       # run completo (600 trials)
python scripts/scoring_optimizer.py --trials 20   # equivalente sin wrapper
```

