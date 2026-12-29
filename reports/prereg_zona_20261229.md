# Pre-registro: reglas de zona favorable en entrada, salida y SL (2026-12-29)

## Qué se vio ya (no es una prueba a ciegas)
- `exit_target_study_20261229.md`: ninguna regla de salida según la entrada pasó el criterio (T1 +0,06 pp por operación, cartera −0,17).
- Exploración posterior con 1 de cada 3 señales (mismo motor): el paquete lleva el precio ≥ 0 del 28 % al 86 % de las operaciones, el neto por
  operación de 2,49 a 3,04 %, y deja el %/mes casi igual (1,52/1,88 → 1,62/1,72). Sin transferir margen, el SL sube de 2 a 27 %.
- El motor no calibra la salida (error 0,113 pp) y supone que el swap con precio mínimo llena al precio visto.

Por eso el resultado es **confirmación sobre los mismos datos**, no evidencia nueva. La adopción es decisión del usuario.

## Regla exacta
`resultado = b0 − b1·r − comisiones` sobre las cantidades reales, con parciales y rebalanceos.
- **Entrada**: se espera basis ≥ 0,25 % hasta 6 h; cada tramo se compra solo a basis ≥ 0,10 %. Lo no comprado al vencer se descarta.
- **Salida**: al tercer settlement sin cobrar, cada tramo se vende solo si el precio total queda ≥ 0. Ventana de 48 h, renovable; el
  motor fuerza la venta tras 3 ventanas (en producción avisa y decide el usuario).
- **SL**: mismo nivel (80 % del camino a liquidación). La venta del spot va al precio que deja el resultado en 0 si el SL llena 0,5 % peor,
  acotado entre −0,5 % y +1 % del SL.
- Transferencia de margen al 60 % igual que hoy (decisión del usuario).

## Variantes
Actual · entrada · entrada + salida · **paquete** (las tres) · paquete sin transferir margen (referencia) · paquete saliendo desde el primer
pago ≤ 0 (lo que haría quien cierre con cada aviso amarillo).

## Qué decide
El paquete queda apagado por defecto (`ZONE_RULES=0`), a la espera del usuario, si ocurre algo de esto frente a la regla actual:
- el %/mes baja más de 0,2 pp en los dos periodos (antes y después del 2026-10-01), o
- el peor 1 % de la cartera, con los dos periodos juntos, empeora más de 2 pp.

Datos: las mismas señales y periodos de `exit_target_study.py`, todas las señales, ADL sorteado con p = 0,22, 200 repeticiones, con y sin BULLA.
