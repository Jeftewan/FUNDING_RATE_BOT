# Pre-registro — rentabilidad v2 (2026-12-13)

Se commitea antes de correr `scripts/engine_v2.py --run/--calibrate` y los estudios B–D.

## A · Motor v2 (universo sin supervivencia + ADL)
- **Universo**: los 117 símbolos Alpha BSC con candidatos del modelo (`ml_v2_rows`, p_prod > 0), incluidos los
  `offline`/`fullyDelisted`. Meses con candidatos + el siguiente, 2025-10 → 2026-11. Costo sin cotización Kyber →
  mediana de `alpha_cost.csv` (como hoy).
- **ADL** (`Pol.adl_drop`, `adl_win` = 240 min):
  - el perp toca ≤ máx(240 min previos)·(1 − D) con el umbral bajo la entrada;
  - el short se cierra al umbral, sin fee;
  - el spot se vende en 4 tramos sin pausa a los 2 min.
  - D base = 0.40; sensibilidad 0.30/0.50.
- **Política**: la de prod (`profit_study --signals` variante 0: 3 pagos ≤ 0, θx 0.00/48 h, 1x, tramos 15 min,
  rebalanceo apagado como en esa variante).
- **Chequeos**:
  1. D = None sobre los 24 tokens viejos y meses ≤ 2026-10 reproduce la base vieja: media por operación ±0.02 pp
     con n igual.
  2. Calibración: replay de los trades auto reales cerrados desde 2026-10-20 (entrada y salida reales). BULLA #67/#68
     (hist 62/63) con D base: su pérdida simulada debe quedar dentro de ±30 % de la real.
     - Si D = 0.40 falla y otro valor del conjunto {0.30, 0.50} acierta, se usa ese. Es calibración y se documenta.
     - Si ninguno acierta, se informa y se sigue con D = 0.40, marcando el motor como "cola subestimada".
  3. Tasa de colas: la fracción de operaciones del motor v2 con neto ≤ −4 % del nocional (equivale a ≤ −2 % del
     capital) se informa junto a la real (7/19, IC Wilson). Es diagnóstico, no gate.

## B · Consenso v2
- **Label**: neto del motor v2 por operación (% del nocional, D calibrado).
- **Analistas**: los vigentes más estos candidatos de riesgo:
  - funding de entrada (`daily`);
  - `rng24`;
  - `vol7`;
  - liquidez (fee + pendiente del costo `a`, `b`);
  - edad del extremo (días seguidos ≥ 0.3 %/día).

  Cortes por terciles en train. Vota si |IC| ≥ 0.03 y el signo es estable en ≥ 75 % de los meses (regla vigente).
  El peso es el IC.
- **Gate**, en la cartera del motor v2 (5k/10k, 6 trayectorias, sizing 1.25×/0.75× por consenso, como prod), v2
  contra v1 en todo esto a la vez:
  - %/mes > v1;
  - p10 ≥ v1 − 0.05 pp;
  - p1 por operación ≥ v1;
  - ≥ 3/4 trimestres completos con media ≥ v1.

  Walk-forward: cortes y pesos estimados con los meses previos (ventana expansiva, mínimo 4 meses).

## C · Monto sugerido por par
Nocional por operación (el capital del cupo es el tope):
- **C1** USD* = clip((f − a)/(2b), 100, cupo), con f = funding esperado del hold en % (p_prod·días/365 a nivel del
  nocional).
- **C2** nocional ≤ 0.015·capital / L, con L = |p1| del neto del motor v2 en la celda (tercil de funding × tercil de
  vol7) estimada en train.
- **C3** = min(C1, C2). **C4** = consenso 1.25×/0.75× (prod). **B0** = monto fijo por cupo.

**Gate** contra B0 y contra C4, a 5k y 10k:
- %/mes mayor;
- p10 ≥ − 0.05 pp;
- p1 de la cartera mensual ≥;
- DD máx. ≤;
- ≥ 3/4 trimestres.

## D · Mercado bajista
- **D1** (diagnóstico): %/mes del motor v2 por quintil de `regime_median_daily`, y la utilización.
- **D2 USDT ocioso**: el valor = capital ocioso medio real (`user_capital_daily`) × APR de Simple Earn flexible
  USDT. Se implementa la sugerencia/automatización solo si aporta ≥ 0.10 pp/mes sobre el capital total.
- **D3** (carry inverso) y **E** (extremos): sesiones aparte, con su propio pre-registro.
