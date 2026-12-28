# Pre-registro — ADL real, castigo ajustado, salidas forzadas, reentrada y acciones v2 (2026-12-28)

Se commitea antes de correr. C = entradas antes de 2026-10-01; Q = desde esa fecha. Datos de `refresh_data.py` del 2026-12-28.

**Lo ya visto** (no es prueba limpia): resultados de `tail_hazard_study_20261228.md`; que BULLA explica la pérdida de Q; el
desglose por tipo de salida; que el castigo ×458 habría bloqueado 14 de 23 operaciones reales. Ninguna variante de las
secciones 2 a 5 se ha simulado.

## Motor corregido (base de todo)
- **Rebalanceo R2 al 60 %**, como producción (`rebal = 0,6`). La base anterior no lo tenía y exageraba los SL.
- **ADL con probabilidad p** en cada desplome ≥ 30 % en 4 h con el short en ganancia: p = 0,22 (2 de 9 posiciones reales).
  Se sortea por evento (token × día), porque Binance lo aplica a todos a la vez. Por evento único serían 1 de 8. Sensibilidad
  p = 0,10 y 0,45.
- 200 repeticiones, arranque `k mod 28`, mismos sorteos en todas las variantes. 5 cupos, 1.000 USD por cupo, 10.000 de capital.

## 1 · Castigo ajustado
- Score = `p_prod` − 0,22 × 40 × 52 × P = `p_prod` − 457,6·P; se entra si > 0. P es la logística de `tail_hazard_study.py`.
- Se activa (decisión del usuario) salvo que: la pérdida media del peor 1 % (C y Q juntos) no baje al menos 25 %, **o** cueste
  más de 0,30 pp/mes en C.

## 2 · Salidas forzadas
- Tras un ADL: **A0** vender ya (actual); **A1** reabrir el short a los 2 min y salir con basis ≥ 0 hasta 48 h; **A1b** igual a
  los 5 min; **A2** reabrir a los 2 min y mantener hasta la salida normal. Comisión de perp, SL y venta límite nuevos. Un
  segundo ADL ocurre con la misma p; entonces se vende ya.
- Tras un SL: **S0** 4 tramos cada 10 min (actual); **S1** todo de una vez; **S2** venta límite a 1,5 % bajo el SL (hoy 0,5 %).
- **Gate:** %/mes > base en C y en Q; también quitando BULLA (≥ base en ambos); IC 95 % de la diferencia semanal en C ∪ Q > 0;
  peor 1 % no peor. Se decide con el castigo activo si la sección 1 lo activa; sin castigo es informativo.
- Las reglas A solo cambian operaciones con ADL: si hay menos de 10 eventos distintos, no pasa por falta de muestra.

## 3 · Concentración y reentrada
- **R1** tras una salida con pérdida ≤ −4 %, SL o ADL, el token queda vetado 7, 14 o 30 d. **R2** máximo 1 o 2 entradas por
  token en 30 d. **R3** medio tamaño desde la segunda entrada en 30 d.
- **Gate:** %/mes ≥ base en C y Q; pérdida del peor 1 % ≥ 25 % menor; ≥ 3/4 de trimestres ≥ base; y %/mes ≥ base − 0,05 pp en C y
  Q sin BULLA. Se decide sobre la base con castigo si está activo.

## 4 · Consenso
- Criterio del encabezado de `scripts/consensus_study.py` (2026-11-26), sin cambios.

## 5 · Acciones tokenizadas v2
- Dividendos neutros: los pagos de funding < −1 % se anulan. 5 y 10 cupos.
- **E1** entra con funding medio de 30 d ≥ 6 % anual, sale con < 1 %. **E2** E1 + entra con basis ≥ percentil 75 de sus 7 d y
  sale con basis ≤ mediana de sus 7 d, espera máxima de 24 h. **E3** E2 con 70 % de ejecución maker: perp 0,02 %, sin medio
  spread; el 30 % restante a mercado.
- Short a 2x, 5x y 10x; comisión spot 0,10 % (decide) y 0 % (informativa).
- **Gate:** el de `prereg_estrategias_20261228.md` §2: ≥ 0,4 %/mes, IC 95 % > 0, caída ≤ 3 %, ≥ 3/4 de trimestres, Q > 0.
