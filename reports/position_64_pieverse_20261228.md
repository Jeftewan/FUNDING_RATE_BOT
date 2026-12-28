# Forense · PIEVERSE #64 (user 5)

- Cierre 2026-12-28 09:37 UTC, motivo `auto`, 32.4 d, capital 998.16 USDT
- **Veredicto: REAL** · tipo **suerte** (precio +26.2 % del capital)
- Neto con el spot vendido a la referencia: +27.82 USDT (+2.8 %); se vendió +41.7 % frente a ella

| Componente | USDT |
|---|---|
| Funding | +25.54 |
| Precio, con el spot a la referencia | +2.84 |
| Venta spot frente a la referencia | +258.40 |
| Fees | -0.56 |
| **Neto registrado** | +286.21 |

| Contraste | Estado | Detalle |
|---|---|---|
| neto = funding + precio − fees | cuadra | registrado 286.2150 · medido 286.2150 USDT |
| precio rehecho (1 tramo/s) | cuadra | registrado 261.2404 · medido 261.2404 USDT |
| venta spot | cuadra | registrado 877.4439 · medido 877.4439 USDT |
| perp en rango de mercado | cuadra | salida 4.51179 · velas 1m 4.5049–4.5224 |
| recompra del perp | cuadra | registrado 613.6036 · medido 613.6036 USDT |
| funding | cuadra | registrado 25.5395 · medido 25.5395 USDT (194 pagos) |

- orden límite Kyber 93895002: filled, 1 llenado(s)
- tx 0x3afae1f2ebcb…: quien la llenó revendió 136.8 tokens en el pool 0xbd90dc39… por 1,439.63 USDT (10.52 c/u)
- antes, bloque -1: compra de 9,297 USDT (tx 0xdc7429e76494…) dejó el pool en 13.64

## Qué pasó (2026-12-28, UTC)

1. Bloque 141960872: una sola compra de 9.297 USDT (`0xdc7429e764…`) sube el pool PIEVERSE/USDT `0xbd90dc39…` de
   ~4,5 a 13,64. El perp siguió en ~4,51: fue una distorsión del pool, no un movimiento del mercado.
2. 09:35:01, bloque siguiente: un bot llena la venta límite Kyber del seguro (136,85 a 6,41178 = 877,44 USDT) y
   revende esos tokens en el pool distorsionado por 1.439,63 USDT. El recibo muestra los 877,44 llegando a la wallet.
3. 09:35:22: el vigilante detecta el llenado y el job 81 recompra el short a 4,5118. El SL (6,444, MARK) no se activó.

La posición rindió ~+27,8 USDT (2,8 % en 32,4 días); los otros ~258,4 son suerte, no repetible.

**Hipótesis sin confirmar:** no quedó el «short suelto» porque su take profit (6,41178 × 0,8 = 5,13) estaba por
encima del mercado y Binance lo habría rechazado; `_start_runner` devuelve False y se recompra ya. Railway no conserva
logs de 09:34–09:38.
