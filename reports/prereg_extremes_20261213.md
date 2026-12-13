# Pre-registro — funding extremo (módulo direccional) y carry inverso (2026-12-13)

Se commitea antes de correr `scripts/extremes_study.py` y `scripts/reverse_carry_study.py`.

## E · Funding extremo (event study)
- **Eventos**: días UTC con funding medio diario ≥ 0.30 %/día (rate·24/intervalo·100) por perp de Binance, desde
  2024-01, sobre `cache/binance/fr_binance.csv` (incluye deslistados).
  - Racha = días consecutivos extremos; día k de la racha = k.
  - Entrada a las 00:00 UTC del día siguiente al día k (open 1h).
- **Precios**: velas 1h del perp (data.binance.vision, mensuales).
- **Costos**: 0.05 % de fee taker + 0.10 % de slippage por lado en el perp. El long perp paga el funding liquidado
  entre entrada y salida; el short lo cobra. Si en una misma vela tocan el stop y el take, se asume el stop.
- **Reglas** (fijas):

  | id | regla |
  |---|---|
  | L1 | long perp, día 1 de la racha, stop −15 %, take +30 %, tope 14 d |
  | L2 | long perp, día 1, stop −10 %, take +30 %, tope 7 d |
  | L3 | long "spot" (sin funding, costo 0.5 % por lado), día 1, stop −15 %, take +30 %, tope 14 d |
  | S1 | short perp, día 3 de la racha, stop +15 %, take −30 %, tope 14 d |
  | S2 | short perp, día 3, stop +30 %, take −50 %, tope 14 d |
  | S3 | short perp, día 1, stop +15 %, take −30 %, tope 14 d |

- **Gate** (todo en test = 2026; train = 2024–2025 debe tener media > 0):
  - media neta por evento > 0 con IC 95 % bootstrap por bloques símbolo×semana > 0;
  - ≥ 3/4 trimestres de 2026 con ≥ 30 eventos y media > 0;
  - se informa p5 por evento y la cartera de tamaño fijo (1 % del capital por evento, máx. 10 simultáneos): %/mes
    y DD.
- Pasar habilita solo paper trading (≥ 4 semanas). No hay órdenes reales.

## D3 · Carry inverso (funding negativo, CEX con spot)
- **Señal**: perps con `has_spot = 1` y los 3 últimos pagos liquidados ≤ −0.01 % por período.
  - Entrada en el pago siguiente: long perp + short spot con préstamo de margin.
  - Salida al 3.er pago ≥ 0 o tope 30 d (espejo de la regla vigente).
- **PnL** (% del nocional):
  - −Σ funding (se cobra cuando es negativo);
  - − interés del préstamo (tasa diaria de margin del activo);
  - − fees 0.30 % ida y vuelta (spot 0.10 % ×2 + perp 0.05 % ×2);
  - + cambio de basis (cierres 1h spot y perp de data.binance.vision a la entrada y a la salida).
- **Tasa de préstamo**: la vigente pública de margin por activo (VIP 0). Si el activo no se puede tomar prestado,
  queda fuera. Como la tasa histórica no está, se usa la actual: la limitación se informa.
- **Gate**, en cartera de 5 cupos a 5k/10k:
  - %/mes > 0 con IC 95 % por bloques símbolo×semana;
  - ≥ 3/4 trimestres positivos;
  - además se informa el aporte en los meses del quintil inferior de la mediana del funding del mercado.
- Si pasa: modo nuevo en otro PR. Aquí solo el estudio.
