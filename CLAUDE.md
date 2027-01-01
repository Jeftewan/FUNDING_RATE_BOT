# CLAUDE.md — Basyo: hub de inversión (Funding + Yield)

Estado al **2026-12-31** (ramas `feat/profitability-20261213` y `feat/profit-v2-20261213`: brecha backtest → real,
motor v2 con ADL, consenso, monto, mercado bajista y extremos). El detalle de cada estudio y del sistema vive en `docs/` (mapa al final); este archivo
solo guarda lo que hace falta en cada sesión.

## Negocio en una línea
Hub con dos módulos. **Yield** (2026-12-31): LP en Solana cubierto con short, automático (sección propia abajo). **Funding**: carry delta-neutral en **Binance spot_perp**: long spot + short perp. El edge está en **tokens solo-Alpha**
(spot on-chain en BSC vía wallet dedicada, perp en Binance). Ejecución semi-automática (botón) con jobs en background,
seguros SL/venta límite Kyber, rebalanceo spot→margen. Usuarios = inversores (capital propio, keys propias).

## Brecha backtest → real (2026-12-13, `reports/gap_study_20261213.md`)
- Unidad: %/mes sobre el capital desplegado; motor = política de prod a 1x.
- **Motor** +1.35. **Trades normales reales** +0.50: funding −0.10 frente al motor; precio y fees −0.75, por tenencias
  cortas y basis de entrada negativa antes del 20-nov.
- **Colas** −5.37: 7 de 19 trades, −528 USD. **Real total** −4.87 (sin el JCT de suerte). Utilización ponderada 78 %.
- Funding de entrada extremo (≥ 0.10 % por período): 4 trades, 3 colas, −462 USD. El resto: 15 trades, −24 USD.
- Palancas pre-registradas (`reports/prereg_20261213.md` → `tail_filter_study_20261213.md`): **ninguna pasa**.
  Se probaron filtros de funding, vol7 y rng24, tamaño 0.5× y 8 cupos.
- El motor premia el funding extremo: filtrarlo cuesta 0.3–0.5 pp/mes. **No modela ADL** y su universo (24 tokens)
  no incluye BULLA. Sin cambio de código.

## Rentabilidad v2 (2026-12-13, rama `feat/profit-v2-20261213`, pre-registros `prereg_profit_v2_*`, `prereg_extremes_*`)
- **Motor v2** (`engine_v2.py`, 93 tokens Alpha con deslistados, ADL opcional `Pol.adl_drop`): base 1.7–2.3 %/mes,
  util 95 %, colas ≤ −4 % en 1.3–3.5 % de las ops (real 7/19). **No calibra**: reproduce BULLA #67 (−39 vs −34) pero
  no #68 (mejor −14.6 vs −28.5). El motor sigue sin ver la cola real → sus estudios son indicativos.
- **Consenso**: el tramo 8.5–10 rinde más por op (2.4 %) pero tiene el peor p1 (−15 %) y más ADL (8 %). Re-estimado
  con el neto del motor, la vol pasa a votar **en contra** (rng24−, vol7−). v2 ≈ v1 (+0.01/+0.04 pp, menor DD); con
  2 trimestres de test no pasa. Se mantiene v1.
- **Monto sugerido** (C1 costo, C2 presupuesto de cola, C3): no pasa; C2/C3 −0.16 pp/mes.
- **Mercado bajista**: el motor no cae en meses de funding bajo (+1.4–1.7 %/mes); Simple Earn del USDT ocioso
  ≈ 0.03 pp/mes (no pasa). **Carry inverso** (long perp + short spot con margin, CEX): +1.40 %/mes, IC [0.22, 0.47] %
  por op, +1.68 %/mes en meses de funding bajo → **pasa el gate**, pero con interés ×2 pierde (−1.19): frágil;
  préstamo histórico y disponibilidad sin verificar. Siguiente: medir tasas/disponibilidad en vivo 2–4 semanas antes
  de un modo nuevo (otro PR).
- **Extremos direccionales** (long/short en funding ≥ 0.30 %/día): ninguna regla pasa; P(+30 % antes de −15 %) en
  14 d = 19 %; la mediana a 14 d es −6 %. No hay módulo de longs.

## Estrategias (2026-12-28, `reports/prereg_estrategias_20261228.md`)
- Brecha al 2026-12-28 (`gap_study_20261228.md`, sin suerte): motor +1.08, normales reales +0.57, colas −4.45, total −3.88 %/mes.
- **Motor corregido** (`exit_study_20261228.md`): con rebalanceo y ADL en 22 % de las caídas ≥ 30 % (2 de 9 reales), octubre–diciembre
  pasa de −1.12 a **+1.29 %/mes**. Usar `scripts/exit_study.py` como base; `engine_v2` sin rebalanceo exagera SL y ADL. Aún
  subestima: los ADL reales cayeron en desplomes de 67–91 %.
- **Castigo por desplome** (`analysis/tail_risk.py`, `score − 458·P`): baja el peor 1 % un 24.8 % (el gate pedía 25) sin costo en C
  → no pasa, pero **encendido por decisión del usuario** (`TAIL_PENALTY=0` lo apaga). Ordena y avisa; no bloquea. Reabrir el short tras un ADL, vender todo tras el SL y vedas por token no pasan.
- Consenso v1 se mantiene; a igual capital su sizing aporta 0.08 pp por operación (lo demás es apostar más).
- Modelo: **no re-entrenar** (M2–M4 no ganan en cartera); score bien calibrado (31 % de filas ≥ 70).
- No pasan: carry de acciones tokenizadas (con señal de 30 d, +0.13…+0.22 %/mes; gate 0.4) y tendencia (guías, Donchian, momentum).
- **Carry inverso**: +1.67 %/mes con tasas históricas, pero solo 35 % de las señales tenía préstamo. En registro sin órdenes
  (`MARGIN_RECORD=1`); el gate pide ≥ 80 %.
- Capacidad medida: ~1 170 USD por cupo Alpha con impacto ≤ 0.5 %. Solo con Alpha: 1.08 %/mes a ≤ 10 k y 0.21 a ≥ 100 k.
- Datos: `scripts/refresh_data.py [--check]`. Estudios y modelo con **Python 3.12** (el 3.14 del PATH no tiene los pins).

## Yield (2026-12-31, `docs/arquitectura/yield.md`)
- Regla C1 con dinero real y en papel, R6 en papel, predictor en sombra. **Activo sin esperar las 4 semanas de papel, por decisión
  del usuario**: 250 USD por posición, 3 posiciones; −2 % diario o −4 % semanal cierra todo.
- La versión base no pasó la puerta; C1 salió de ajustes posteriores (53 % anual en el estudio, 17 % con rivales): tratar como hipótesis.
- No pasan: predictor de pools como selector (v3), cripto grande, solo vigilante sin short.
- Rango 1,5 · σ14 · √7 confirmado (2027-01-01, `yield_range_20270101.md`). No pasan: soportes y resistencias, 1,0–1,25 (más renta, peor tramo malo),
  1,75–3,0, ancho por costo y margen, σ de 5 días, esperar en el borde.

## Stack
| Capa | Tecnología |
|------|-----------|
| Backend | Python 3 + Flask (API pura, `static_folder=None`), Gunicorn 1 worker × 2 threads, threading stdlib |
| DB | PostgreSQL + flask-sqlalchemy. **SQLAlchemy `<2.1`**, URL forzada a `postgresql+psycopg2://` |
| Migraciones | `core/database.py:_run_migrations()` — `ALTER TABLE ADD COLUMN IF NOT EXISTS` |
| Exchanges | ccxt (Binance; Bybit/OKX/Bitget apagados por env); BSC: `exchanges/onchain_bsc.py` + Kyber/Web3 API |
| ML | scikit-learn **==1.9.0**, numpy==2.4.6, joblib==1.5.3 — **idénticos** en `requirements.txt` y `requirements-dev.txt` |
| IA | Gemini 3.1 Flash-Lite, solo explica veredictos deterministas |
| Notificaciones | Telegram Bot API por usuario (credenciales cifradas Fernet) |
| Frontend | Caddy (`frontend/`), vanilla JS sin React: `hub.js` (marco), `app.js` (Funding), `yield.js`; portada `landing.html`; legales = bundle Vite. Valores visuales solo en `tokens.css` (`DESIGN.md`) |
| Solana | `yieldfarm/` con `solders==0.29.0`, sin SDK ni Node |

## Reglas duras (romperlas ya costó dinero o caídas)
- **Paridad de features**: `analysis/ml_features.py` es la única fuente del vector (train e inferencia).
  `FEATURE_NAMES` en orden fijo; no reordenar sin re-entrenar.
- **Ejecución**: única capa que coloca órdenes = `exchanges/trade_executor.py`. Cierre por cantidades persistidas
  (`spot_qty`/`perp_qty`), nunca `exposure/precio`. Leer el short real ANTES de operar; si `fetch_positions`
  falla → abortar. Estados de seguros nunca se asumen "cancelado". Órdenes idempotentes (`clientOrderId`).
- **On-chain**: swaps normales solo por RPC privado (`allow_public=False`); cantidades por los `Transfer` del recibo
  (`transfer_deltas`), no por diferencia de saldo (la límite Kyber llena hasta ~2 min después de cancelada).
- **PnL**: neto = funding + PnL de precio − fees. Nunca registrar `price_pnl` de una sola pierna (→ `None`).
- **Secretos**: nunca impresos; `.env` gitignored; variables de Railway las pone el usuario.
- **Estudios**: criterio fijado y commiteado **antes** de correr (`reports/prereg_*.md`); motor único
  `scripts/_exec_engine.py`; no repetir variantes descartadas (lista abajo).
- Cambios en prod de dinero real: los prueba el usuario desde la UI con montos mínimos.
- **Antes de mergear a `main`** (redeploya y mata los threads): que no haya filas `running` en `execution_jobs`. Un job
  interrumpido se reconcilia al arrancar, pero no ejecuta los tramos que faltaban (FOLKS, job #84). `armed` no estorba.

## Configuración vigente (decisiones)
- Solo Binance + spot_perp (`ENABLED_EXCHANGES=binance`, `ARBITRAGE_MODES=spot_perp`, `DEFI_ENABLED=0`).
- Modelo ML (HistGB 20261009) manda el ranking; heurístico v11.0 = fallback. **No re-entrenar** (chequeo
  2026-12-28 sano: IC 0.80 vs 0.68). Se promueve solo si pasa el gate de `scripts/ml_v2.py` (WF **y** hold-out).
- Consenso de analistas (`analysis/analysts.py`) dimensiona (1.25×/0.75×); el orden lo da el modelo.
- Entrada: espera basis ≥ 0.25 % hasta 6 h; salida: basis ≥ 0 hasta 48 h (`PATIENT_*`); tramos ≤ 0.15 % impacto
  cada 15 min; `FIRE_BASIS_MARGIN` 0.25. El precio deja `b0 − b1·r`: el diálogo de cierre lo muestra (`exit_rule.close_now`), no decide.
- **Zona favorable** (`ZONE_RULES`, solo BSC; `analysis/exit_rule.py`): cada tramo de compra exige basis ≥ 0.10 % y cada tramo de venta,
  precio total ≥ 0 según la entrada (si b0 ≤ 0, basis ≥ 0); el swap lleva ese precio mínimo. SL, ADL, desnudo y «Ejecutar ya» no esperan.
  La venta del spot en el SL va al precio que deja 0 (acotada −0.5/+1 %). `EXIT_WATCH` avisa a Telegram con botón.
- Salida sugerida (`CLOSE_SUGGESTED`) al **3.er settlement sin cobrar**; tope ~30 d.
- Seguros: SL `STOP_MARKET` MARK al 80 % del camino a liquidación + venta límite Kyber a sl·(1−0.5 %); spot
  desnudo tras SL = 4 tramos cada 10 min; **tras ADL / caída** = venta inmediata sin pausas (`_falling_naked`).
- Rebalanceo spot→margen R2 60 % (`REBALANCE_ENABLED`), latencia real 45 s (job #58). Guarda de basis: no pasa.
- Leverage recomendado Alpha 1x (`RECOMMENDED_LEV`); 2x pendiente de validar con el motor sin supervivencia.
- Botones Telegram opt-in (`tg_actions_enabled`): cerrar y pausar rebalanceo.

## Descartado (no repetir sin hipótesis nueva)
θ adaptativo o por token; tamaño por token; ejecutar ya; umbrales de entrada 0.5–0.75; toma de ganancia por
convergencia; reglas LLM X4/E5 y LLM en prod; guarda de basis del rebalanceo 1–4 %; recalibrar consenso o "APR
esperado"; ranking por probabilidad; cross_exchange/DeFi; recarga de margen; límites pareados; salida antes del SL;
SL sobre LAST; sin límite Kyber; trailing stop; F 0.85/0.9; leverage sin rebalanceo; filtros de vol7/rng24, tamaño
0.5× por riesgo y 8 cupos en el motor actual (2026-12-13); consenso v2 con label neto, monto sugerido C1–C3,
Simple Earn del USDT ocioso, longs/shorts en funding extremo (2026-12-13, motor v2); castigo/bloqueo/tamaño/salida por
riesgo de cola H1–H4, M2–M4, carry de acciones (también v2 y apalancado), tendencia, reapertura del short tras ADL, S1/S2 tras SL,
veda/tope/medio tamaño por token (2026-12-28); salida según la entrada (precio ≥ 0 sin plazo, objetivo con freno, desde el
primer pago ≤ 0) y basis por tramo al vender o comprar (2026-12-29). Detalle y cifras:
`docs/decisiones/historial-estudios.md`.

## Calendario de chequeos pre-registrados
- **2027-01-11**: modelo (el del 2026-12-28 salió sano: IC 0.80 vs 0.68; PSI volumen 0.45) (`binance_dataset.py`, `ml_health.py --refresh-cache`, `ml_v2.py --refresh`,
  `live_performance.py`) → skill `chequeo-quincenal`.
- Consenso en vivo: adelantado al 2026-12-28 (tramo 8–9 cumple 12 %, un solo mes); repetir con el chequeo del modelo.
- **2027-01-15** o ≥ 20 ejecuciones instrumentadas: regla de espera de entrada/salida y `FIRE_BASIS_MARGIN`
  (`ops_review --fetch db` + `execution_decomp.py`). ≥ 10 tramos con ρ medido → pausa entre tramos.
- **2027-01-28** (4 semanas de papel de Yield): peor semana ≥ −2 %, supera a Kamino, comisiones a ±30 % de lo previsto, C1 contra R6.
- 4 semanas después de activar `MARGIN_RECORD`: % de señales del carry inverso con ≥ 1 000 USD prestables (gate 80 %).

## Comandos
```bash
python app.py                                   # desarrollo
pytest -q                                       # tests (~80 s)
python -c "import ast,sys;[ast.parse(open(f,encoding='utf-8').read()) for f in sys.argv[1:]]" <archivos>
python -u scripts/profit_study.py [--reuse]     # cartera simulada con el motor
python scripts/live_performance.py              # real vs predicho
python scripts/ops_review.py --fetch db --railway && python scripts/ops_review_report.py
python scripts/position_forensics.py --pos N --railway [--report]   # ¿PnL real?, ¿suerte o estrategia?
python scripts/settle_position.py --pos N [--with-partials|--fills] --railway [--apply]
railway ... -p 7dc7767e-983c-45a6-afc0-be5210dee632 -e production -s <servicio>
```

## Mapa de docs
| Tema | Archivo |
|---|---|
| Historial de estudios y decisiones (cifras, reportes, causas) | `docs/decisiones/historial-estudios.md` |
| Ejecución, seguros, PnL neto, sync Binance, BSC, lecciones AGT/JCT/AIN/BULLA | `docs/arquitectura/ejecucion.md` |
| Yield: piezas, operación, variables, qué se comprobó | `docs/arquitectura/yield.md` |
| Scoring v11, modelo ML, loop de re-entreno, optimizer | `docs/arquitectura/scoring-ml.md` |
| Estructura, tablas, scanner, Telegram, config, env vars, rutas, Railway, pendientes | `docs/arquitectura/sistema.md` |
| Pautas de código completas | `docs/pautas-codigo.md` |
| Reglas por carpeta (cargan solas) | `.claude/rules/*.md` |

## Pautas de código (resumen; completo en `docs/pautas-codigo.md`)
- Supuestos explícitos; si algo es ambiguo, preguntar. Lo mínimo que resuelve; sin abstracciones especulativas.
- Cambios quirúrgicos: cada línea cambiada responde al pedido; no "mejorar" código vecino.
- Criterio de verificación por paso; tests o syntax check antes de dar algo por hecho.
- Al cerrar un cambio: actualizar el doc del tema. Aquí solo cambian las reglas, la configuración y las decisiones vigentes.
