# Pre-registro — Salida favorable según la entrada (2026-12-29)

Se commitea antes de correr. C = entradas antes de 2026-10-01; Q = desde esa fecha. Datos de `refresh_data.py` (última vela 1m 2026-12-28).

**Hipótesis (usuario):** lo que importa es que, al cerrar, la pierna ganadora supere a la perdedora. Con la misma cantidad en
ambas, `precio = b0 − b1·r` (b = perp/spot − 1; r = precio de salida / entrada). Hoy se sale con basis de venta ≥ 0 sin mirar b0.

**Lo ya visto** (no es prueba limpia): 13 normales reales, precio −52 USD de 127 de funding, 2 de 13 con precio ≥ 0; en el motor,
entradas antes de 2026-07-01: 31,5 % de salidas normales con precio ≥ 0; el nivel se alcanza en 48 h en el 90 % de una muestra de
1 790 (38 tokens); 7 de 10 posiciones reales llegaron a basis ≥ 0 en su primera ventana; del disparo al llenado, mediana −0,21 pp;
un pico de +0,29 pp queda en +0,10 a los 15 min. **Ninguna variante se ha simulado**, ni se ha mirado C desde julio ni Q.
Corrección: el resultado de precio del motor ya descuenta la comisión del perp en ambos lados; «precio ≥ 0» ya las incluye.

**Por qué no repite lo descartado:** la toma de ganancia (X1/X4) cortaba posiciones que aún cobraban; aquí solo se actúa con funding
≤ 0 o con la salida ya decidida. θ adaptativo y por token no usaban el precio de entrada.

## 1 · Calibración de la salida del motor
- Referencia: lecturas por minuto de las esperas de cierre reales (`wait_reads`), sin BULLA (desplome).
- Se elige una suavización del basis on-chain del motor (mediana de 1, 5 o 15 min; la de menor error absoluto mediano) y se resta el
  sesgo mediano. Caída disparo → llenado: costo extra de venta para que la mediana de S0 iguale la real (−0,21 pp); nunca negativo.
- **Calibra si** el error absoluto mediano por lectura es ≤ 0,10 pp **y** la fracción de posiciones que llegan en su primera
  ventana de 48 h, en los mismos tokens y horas, cae en el IC 95 % de Wilson de la real. Si no, el resultado es indicativo y no se
  activa nada automático.

## 2 · Variantes (cerradas)
Base común: política de prod a 1x, rebalanceo 60 %, ADL sorteado p = 0,22, 1 000 USD por cupo, señal de salida al 3.er pago ≤ 0 o a los 30 d.
`x` = basis de venta ejecutable; `V` = resultado de precio acumulado (con rebalanceos, tramos ya vendidos y comisiones), % del nocional.

| | Regla |
|---|---|
| S0 | Primer tramo con x ≥ 0, los demás cada 15 min sin mirar; tres ventanas de 48 h y luego a mercado |
| T1 | S0, pero cada tramo exige x ≥ 0 |
| S1 | Cada tramo exige V ≥ 0; sin plazo (a mercado a los 30 d de la señal, solo para cerrar la cuenta). Referencia, no compite |
| S2 | Cada tramo exige V ≥ min(gas, V con x = p90 de las 72 lecturas horarias previas) − freno; a mercado a los 30 d |
| S3 | S2, y además entre el primer pago ≤ 0 y la señal, mientras el último pago sea ≤ 0, vende si V ≥ gas |
| N1 | S0, y cada tramo de compra después del primero exige basis ≥ 0; lo no comprado en 6 h se descarta |

Freno = funding pagado desde la señal (solo pagos negativos) + 0,04 % por cada día transcurrido con el último pago ≤ 0.

## 3 · Gate (cada variante frente a S0)
1. Δ neto por operación > 0 con IC 95 % por bloques token × semana, y mejor media en ≥ 80 % de los trimestres con ≥ 30 operaciones.
2. Cartera de 5 cupos: %/mes ≥ S0 en C **y** en Q (200 sorteos, mismos arranques).
3. Δp5 ≥ −0,25 pp; media del peor 1 % no peor; SL + ADL ≤ S0 + 0,5 pp de las operaciones.
4. Solo S2 y S3: salidas normales con V ≥ 0 al menos +15 pp, y espera añadida mediana ≤ 2 días.

Informativo: por signo de b0, por r, sin BULLA, y qué habría hecho la regla en cada cierre real.

**Decisión:** pasa a producción solo la variante que cumpla todo; si pasan S2 y S3, la de mayor %/mes en C. T1 y N1 se deciden aparte.
Lo que no pase no se activa: se presentan las cifras y decide el usuario. El aviso informativo al cerrar va en cualquier caso.
