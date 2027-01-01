# Pre-registro: ancho y colocación del rango en Yield (2027-01-01)

Escrito antes de correr. Regla de partida: C1 (`policy.RULES`), medio rango `1,5 · σ14 · √7`, entre 1,5 % y 35 %.

## Ya visto
- En la regla **base**, anchos 0,75 / 1,0 / 1,5: 51,7 / 43,3 / 32,9 % anual y −4,9 / −4,5 / −1,1 % de caída. R6 (1,5) y C1 (incluye 1,5) en `yield_rules_20261231.md`.
- El examen del 21-jul al 17-ago ya se usó: se informa, no decide.
- Sin ver: cualquier ancho distinto de 1,5 dentro de C1, todo lo de costo y margen, σ de 5 días, niveles y esperar en el borde.

## Casos (cerrados)
| | Medio rango |
|---|---|
| A0 | `1,5 · σ14 · √7` |
| A1 | multiplicador 1,0 · 1,25 · 1,75 · 2,0 · 2,5 · 3,0 |
| A2 | el que maximiza `net_apr` del pool ese día, buscado entre 1,0 y 3,0 · σ14 · √7 |
| A3 | `1,5 · max(σ5, σ14) · √7` |
| A4 | bordes por niveles (abajo), solo si pasa la parte 1 |
| S1 | como A0, pero al tocar el borde espera hasta 24 h a que el precio vuelva; las demás salidas siguen igual |

## Parte 1 · Niveles en acciones
- **Datos:** Yahoo, cierres y volumen por hora desde feb-2024, sesión regular. Activos con perp en el universo, ≥ 120 sesiones y último precio a ≤ 10 % del perp (descarta
  símbolos que no son la misma empresa). Diario de 10 años como confirmación informativa.
- **Niveles en `t`, con datos hasta `t`.** σ = raíz de la media de los 14 últimos rendimientos diarios al cuadrado.
  - **N1:** máximos y mínimos diarios (de cierres por hora) que son el extremo de ±3 sesiones, últimas 60; se juntan los que distan ≤ 0,25 σ y valen los grupos de ≥ 2.
  - **N2:** volumen de 30 sesiones en casillas de 0,25 σ, suavizado a 3; máximos locales con ≥ 1,5 veces la media.
  - **N3:** máximo y mínimo de 20 sesiones.
- **Borde:** nivel + 0,25 σ hacia afuera; se toma el más cercano cuyo borde caiga entre 0,75 y 2,5 · σ · √7. Lado sin nivel: 1,5 · σ · √7. Cuentan las fechas con nivel en algún lado. Una entrada por sesión, al cierre.
- **Control:** en la misma fecha y a la misma distancia el rango falso sería idéntico al real. Por eso los bordes, medidos en σ, se barajan **entre fechas del mismo activo y trimestre**, 200 veces:
  conserva distancias y activo y rompe solo el vínculo con el nivel. Precisa la redacción del plan, que decía «misma fecha».
- **Medida:** horas de bolsa hasta el primer cierre fuera del rango, tope 20 sesiones. Informativa: fracción de toques del nivel que revierte 0,5 σ antes de pasar 0,5 σ.
- **Pasa una definición si** dura ≥ 10 % más que el control, con IC del 96,7 % (90 % corregido por 3) sobre 0 por bloques de mes, y signo igual en las dos mitades del tiempo y de los activos.
  Sigue solo la mejor. Si ninguna pasa, A4 queda descartada.

## Parte 2 · Comparación pareada
- Cada pool-día en que C1 entraría (con 14 días por delante) arranca una cartera de **un solo pool** de 14 días con el simulador `yield_study.run`, costos medidos, 5.000 USD y un cupo de 34 %. Puede salir y volver a entrar con las reglas de C1.
- La entrada, el tamaño y las fechas las decide siempre A0; cambia solo el rango de la posición.
- **Medida:** diferencia contra A0 de la ganancia, anualizada sobre el capital de un cupo. IC 90 %: el más ancho entre remuestrear bloques de 2 semanas y remuestrear activos.

## Parte 3 · Cartera
- C1 completa, 7 arranques, tramos 14–60, 60–105 y 105–150, rival +50 %, mitades de activos. El ancho también entra en la estimación con que se eligen los pools. Informativa: capital de 850 USD (posiciones de ~250).
- Primera pasada con la liquidez guardada. Si algún caso cumple 2 y 3 de forma provisional, se relee la liquidez de los días nuevos de los **dos** con mejor diferencia pareada y se repite; decide la segunda pasada.
- S1 se prueba sobre A0 y, si hay ganador, sobre el ganador.

## Puerta (todo, contra A0)
1. Diferencia pareada con IC 90 % sobre 0.
2. Cartera: anual no menor en todo el periodo ni con rival +50 %, y este último > 4,5 %.
3. Peor semana ≥ −2 %, caída ≤ 5 % y tramo malo no peor.
4. Zona estable: los vecinos no pierden contra A0 ni en la media pareada ni en la cartera. Vecinos: los multiplicadores contiguos; en A2, A3 y A4, el mismo ancho ×0,85 y ×1,15; en S1, 12 y 48 h.
5. Diferencia pareada positiva en las dos mitades de activos.

Empate (el IC pareado entre dos que pasan incluye 0): gana el más ancho. Si nada pasa, se mantiene 1,5.

## Límites conocidos
150 días ya vistos y pocos activos con entradas: sirve para descartar y para ver diferencias grandes. Lo que pase es candidato a confirmar en papel, no una proyección.
