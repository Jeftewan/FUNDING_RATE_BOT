# Módulo Yield: LP cubierto en Solana

Aporta liquidez en rango (Raydium CLMM y Orca Whirlpool) contra USDC, cubre el token con un short en Binance y presta en Kamino lo que no usa.
Solo gana si las comisiones superan el costo del movimiento del precio; el cociente entre ambos es el **margen**.

## Decisiones vigentes (2026-12-31)
- **El usuario decidió activar dinero real sin esperar** las 4 semanas de papel del pre-registro v2, con 250 USD por posición y 3
  posiciones. Papel y registro corren a la vez.
- Manda la regla **C1** (`policy.RULES`); **R6** corre en papel para comparar. El predictor (`models/yield_model.joblib`) queda en sombra: anota
  y se puntúa, no decide.
- Resultados del estudio: C1 53,3 % anual, peor tramo 4,5 %, 16,9 % con más liquidez rival. La primera versión no pasó la puerta. Son
  cifras de estudio sobre pocas semanas, no una previsión.

## Piezas
| Archivo | Qué hace |
|---|---|
| `yieldfarm/solana.py` | Wallet, cuentas, armar, simular y enviar transacciones, leer cambios de saldo |
| `yieldfarm/venues/` | Abrir y cerrar en Raydium y Orca |
| `yieldfarm/defi.py` | Cambios por Jupiter y préstamo en Kamino |
| `yieldfarm/market.py` | Universo, liquidez activa diaria, señales, precios y predicciones en sombra |
| `yieldfarm/series.py`, `decide.py`, `policy.py` | Señal y decisión, compartidas con el estudio |
| `yieldfarm/brokers.py` | `Paper` y `Real`: la misma interfaz para el motor |
| `yieldfarm/engine.py` | Estados `opening → open → closing → closed/failed`, límites y libro |
| `yieldfarm/worker.py` | Hilos rápido (vigilar) y lento (señales), con candado en Postgres |
| `api/yield_routes.py` | Lectura y pedidos; no ejecuta |

## Operación
- **Abrir:** comprar token, short, aportar. Si falla un paso se deshace lo anterior. **Cerrar:** retirar, vender, recomprar el short.
- **Cobertura:** el short sigue la cantidad de token del pool y un `STOP_MARKET` en Binance queda puesto por encima del borde superior.
- **Rango:** ±1,5 · σ de 14 días · √7, entre 1,5 % y 35 %, fijo hasta cerrar. Estudio: `reports/yield_range_20270101.md`.
- **Salidas de inmediato:** 1,3 veces el rango, o token a más de 1,5 % del perp durante 3 minutos. **En la revisión de cada hora:** fuera del borde,
  margen esperado < 1,1, short cerca de su liquidación o ya cerrado en Binance. También el pedido del usuario y los límites de pérdida.
- **No son salidas:** funding en contra y token pausado. Solo se revisan antes de entrar.
- **Frenos:** −2 % en un día o −4 % en una semana del capital asignado cierran todo y pausan.
- **Arranque:** `seed_depth.json` trae 18 días de liquidez (129 pools, hasta 2026-12-30), porque leerlos por el RPC público toma horas. La
  primera evaluación sale unos 5 minutos después de desplegar. Regenerar con `scripts/yield_seed.py`.

## Tablas
`yield_pools`, `yield_pool_snapshots`, `yield_depth`, `yield_accounts` (papel y real), `yield_positions`, `yield_ledger`, `yield_equity`, `yield_predictions`.

## Variables (todas opcionales)
| Variable | Defecto | Uso |
|---|---|---|
| `YIELD_REAL` | `1` | `0` impide operar con dinero real |
| `YIELD_WORKER` | `inline` | `off` apaga los hilos; aparte se corre con `python -m yieldfarm.worker` |
| `YIELD_MIN_TVL` | `50000` | TVL mínimo del universo |
| `SOLANA_RPC_URL`, `SOLANA_RPC_RPS` | RPC público, `0.85` | RPC propio y sus peticiones por segundo |
| `JUPITER_URL` | API pública | Cotizador |

## Comprobado y sin comprobar
- **Simulado en mainnet sin enviar:** abrir y cerrar en Raydium (AAPLx) y Orca (MCDx), prestar y retirar 100 USDC en Kamino, cambio por
  Jupiter. Las transacciones de 27 pools caben (máximo 1.083 de 1.232 bytes).
- **En papel con precios reales:** el ciclo completo hasta abrir y vigilar (MSFTx, SPCX, METAx).
- **Sin comprobar:** ninguna transacción ni orden real se ha enviado, y pools con incentivos no se simularon.

## Riesgos que el short no cubre
Saltos de precio, pausa o congelamiento del emisor (acciones tokenizadas), fallos de contratos, ADL y funding en contra.
