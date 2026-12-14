---
paths:
  - "execution/**"
  - "exchanges/**"
  - "portfolio/**"
  - "scripts/settle_position.py"
---
# Ejecución real (dinero en juego)

Detalle completo: `docs/arquitectura/ejecucion.md`.

- `exchanges/trade_executor.py` es la única capa que coloca órdenes CEX; `exchanges/onchain_bsc.py` la pierna BSC.
- spot_perp pareado y delta-neutral en todo momento; el perp cubre cada fill sobre la cantidad **neta** recibida.
- Cierre por `spot_qty`/`perp_qty` persistidos; leer el short real antes de operar (`_open_perp_size`; `None` → abortar).
- Seguros: cancelar antes de leer el saldo libre; estados con `_algo_state`/`_limit_state`; parcial = disparado;
  si un seguro no se cancela, abortar el cierre; si el cierre falla, `_restore_protection`.
- BSC: swaps por RPC privado (`allow_public=False`, salvo `naked_exit`/`unwind`); cantidades por `transfer_deltas`;
  revert simulado → `SwapReverted` (se recotiza); la límite Kyber puede llenar ~2 min tras cancelarse
  (`_bsc_final_fills`).
- `price_pnl` nunca de una sola pierna: faltante sin explicar → `price_pnl_unknown` y `None`.
- Tests obligatorios al tocar esto: `tests/test_exec_safety.py`, `tests/test_rebalance.py`, `tests/test_topup.py`.
