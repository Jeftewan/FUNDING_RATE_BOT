---
name: forense-posicion
description: Forense de una posición spot_perp cerrada (¿la ganancia o pérdida es real?, ¿por qué?, ¿suerte, cola o estrategia?). Usar cuando el usuario pregunte qué pasó con una posición concreta de un usuario o un PnL se vea raro.
---

# Forense de una posición

1. Si solo hay símbolo y usuario, buscar el `position_id` en `user_history` (SELECT en transacción `READ ONLY`).
2. Correr con Python 3.12 (el `python` 3.14 por defecto no tiene las dependencias):
   ```bash
   py -3.12 scripts/position_forensics.py --pos N --railway            # ~30 líneas
   py -3.12 scripts/position_forensics.py --pos N --railway --report   # además reports/position_N_*.md
   ```
3. Leer el resultado:
   - **REAL**: todo lo registrado coincide con BSC y Binance. **NO CUADRA**: el registro está mal; ver qué contraste
     falla antes de corregir con `scripts/settle_position.py` (dry-run primero).
   - **sin verificar**: falta el dato; decirlo así, no suponerlo. Un ADL o un cierre manual sale así en
     «recompra del perp», porque no hay orden del bot.
   - **suerte / cola / normal**: PnL de precio ≥ +20 %, ≤ −2 % del capital (o cierre por SL/externo), o el resto.
   - «Venta spot frente a la referencia»: en una venta de un golpe es precio fuera de mercado; por tramos incluye lo
     que se movió el precio durante la venta.
4. Solo si el veredicto no explica la causa: `execution_jobs`, `protection_json` y `railway logs --filter SIMBOLO`
   (los logs tienen huecos). El código de seguros está en `execution/protection.py`.
5. Responder primero cuánto fue real y cuánto fue estrategia. Sin emails, keys ni wallets completas en informes.
