---
paths:
  - "yieldfarm/**"
  - "api/yield_routes.py"
  - "scripts/yield_*.py"
  - "tests/test_yield_*.py"
  - "frontend/site/static/yield.js"
---
# Módulo Yield (LP cubierto en Solana)

Detalle: `docs/arquitectura/yield.md`. Estudios: `reports/*yield*`.

- **Un solo escritor.** La API cambia `config`/`status`/pedidos en la DB; solo el motor (`engine.py`) ejecuta y escribe `acc.state`.
- **Paridad estudio y vivo:** `series.py`, `decide.py` y `policy.py` son compartidos. Cambiar uno cambia el estudio: repetir C1
  (53,312 %), base (45,75) y C4 (38,316) antes de commitear.
- **Cada paso se guarda en `steps` antes de enviarse** y se reconcilia al retomar. `status()` de Solana distingue `'unknown'` (el RPC no
  responde) de `None` (no existe): con `'unknown'` no se reintenta. `hedge_find` lanza si Binance no responde.
- **Órdenes de Binance solo por `trade_executor.hedge_*`.** En futuros, ccxt ignora `test: True` en `create_order` y envía una orden
  REAL; la prueba va por `fapiPrivatePostOrderTest`.
- **Toda transacción de Solana se simula antes de firmar**, con mínimos de salida propios. SDK npm `raydium-clmm-sdk` roba llaves: no usar.
- Un símbolo de perp es de Funding o de Yield, nunca de los dos.
- El PnL sale del libro (`yield_ledger`), no de saldos.
- Python 3.12 para pruebas y estudios.
