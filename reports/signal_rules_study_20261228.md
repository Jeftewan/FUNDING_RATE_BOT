# Reglas deterministas del piloto LLM — 20261228

Candidatos del modelo (`p_prod` > 0) en 92 tokens solo-Alpha con velas 1m, 2025-10-08 → 2026-10-21. Base = política de producción (salida al 3er pago ≤ 0, salida paciente θx 0.00 / 48 h, θe 0.25 / 6 h, tramos cada 15 min, 1x). Reglas en `analysis/signals.py` (piso del funding 0.03 %/día + 0.005).

**Criterio (fijado antes de correr):** X4 (salida) pasa si (a) `gate()` por operación a 1,000 y 2,100 USD (IC 95 % símbolo×semana > 0, Δp5 ≥ −0.25 pp, ≥ 80 % trimestres) o (b) cartera de 5 cupos a 5k y 10k USD (6 trayectorias): %/mes medio > base, p10 mensual ≥ base − 0.05 pp, utilización ≥ base − 1 pp, y (b) se sostiene sin operaciones > +20 %. E5 (filtro de entrada) se evalúa con (b).

## 1. Salida: por operación

| política | USD | n | media | mediana | p5 | salida | días | Δ media [IC 95 %] | Δp5 | trim. | pasa (a) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P0 prod (3 pagos ≤ 0, θx 0.00/48 h) | 1,000 | 90820 | +1.33 | +1.49 | -1.27 | -0.45 | +30.0 | — | — | — | base |
| P0 prod (3 pagos ≤ 0, θx 0.00/48 h) | 2,100 | 90822 | +1.20 | +1.43 | -1.27 | -0.50 | +30.0 | — | — | — | base |
| X4 basis venta ≥ +0.2 y funding en el piso (1 pago) | 1,000 | 91436 | +0.17 | +0.03 | -0.85 | -0.40 | +1.9 | -1.15 [-1.26, -1.05] | +0.43 | 0/5 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (1 pago) | 2,100 | 91436 | +0.12 | -0.05 | -0.89 | -0.46 | +2.1 | -1.08 [-1.18, -0.98] | +0.38 | 0/5 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (3 pagos) | 1,000 | 91373 | +0.41 | +0.22 | -0.86 | -0.38 | +3.7 | -0.91 [-1.02, -0.81] | +0.42 | 0/5 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (3 pagos) | 2,100 | 91366 | +0.34 | +0.14 | -0.90 | -0.45 | +3.9 | -0.86 [-0.96, -0.76] | +0.38 | 0/5 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (1 pago) | 1,000 | 91401 | +0.26 | +0.10 | -0.86 | -0.39 | +2.6 | -1.07 [-1.17, -0.96] | +0.42 | 0/5 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (1 pago) | 2,100 | 91397 | +0.19 | +0.03 | -0.90 | -0.46 | +2.8 | -1.01 [-1.11, -0.91] | +0.38 | 0/5 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (3 pagos) | 1,000 | 91357 | +0.55 | +0.30 | -0.88 | -0.30 | +4.6 | -0.77 [-0.85, -0.70] | +0.41 | 0/5 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (3 pagos) | 2,100 | 91358 | +0.47 | +0.23 | -0.93 | -0.37 | +4.9 | -0.73 [-0.80, -0.65] | +0.36 | 0/5 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (1 pago) | 1,000 | 91381 | +0.48 | +0.28 | -0.89 | -0.30 | +4.3 | -0.84 [-0.92, -0.76] | +0.40 | 0/5 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (1 pago) | 2,100 | 91341 | +0.40 | +0.21 | -0.90 | -0.37 | +4.6 | -0.79 [-0.86, -0.71] | +0.38 | 0/5 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (3 pagos) | 1,000 | 91338 | +0.72 | +0.51 | -0.91 | -0.28 | +6.8 | -0.59 [-0.67, -0.52] | +0.38 | 0/5 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (3 pagos) | 2,100 | 91318 | +0.64 | +0.44 | -0.94 | -0.36 | +7.3 | -0.56 [-0.63, -0.48] | +0.34 | 0/5 | no |

## 2. Salida: cartera (5 cupos, 1x, media de 6 trayectorias)

| política | capital | sin > +20 % | ops | %/mes | p10 mes | utilización | DD % | vs base |
|---|---|---|---|---|---|---|---|---|
| P0 prod (3 pagos ≤ 0, θx 0.00/48 h) | 5,000 | no | 75 | +1.76 % | +0.01 % | 95 % | 0.7 | base |
| P0 prod (3 pagos ≤ 0, θx 0.00/48 h) | 5,000 | sí | 76 | +1.55 % | +0.01 % | 95 % | 0.7 | base |
| P0 prod (3 pagos ≤ 0, θx 0.00/48 h) | 10,000 | no | 75 | +1.55 % | -0.21 % | 96 % | 1.3 | base |
| P0 prod (3 pagos ≤ 0, θx 0.00/48 h) | 10,000 | sí | 75 | +1.43 % | +0.00 % | 96 % | 1.3 | base |
| X4 basis venta ≥ +0.2 y funding en el piso (1 pago) | 5,000 | no | 431 | +1.85 % | +0.48 % | 89 % | 3.1 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (1 pago) | 5,000 | sí | 431 | +1.65 % | +0.48 % | 89 % | 3.1 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (1 pago) | 10,000 | no | 388 | +1.14 % | -0.53 % | 88 % | 3.1 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (1 pago) | 10,000 | sí | 388 | +1.14 % | -0.53 % | 88 % | 3.1 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (3 pagos) | 5,000 | no | 215 | +2.58 % | +0.76 % | 93 % | 0.8 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (3 pagos) | 5,000 | sí | 214 | +2.18 % | +0.76 % | 93 % | 0.8 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (3 pagos) | 10,000 | no | 201 | +2.06 % | -0.04 % | 92 % | 1.2 | no |
| X4 basis venta ≥ +0.2 y funding en el piso (3 pagos) | 10,000 | sí | 202 | +1.68 % | -0.04 % | 92 % | 1.2 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (1 pago) | 5,000 | no | 345 | +2.46 % | +1.03 % | 89 % | 1.0 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (1 pago) | 5,000 | sí | 345 | +2.25 % | +1.03 % | 89 % | 1.0 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (1 pago) | 10,000 | no | 315 | +1.92 % | -0.34 % | 89 % | 2.0 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (1 pago) | 10,000 | sí | 314 | +1.65 % | -0.34 % | 89 % | 2.0 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (3 pagos) | 5,000 | no | 183 | +2.60 % | +0.98 % | 93 % | 0.8 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (3 pagos) | 5,000 | sí | 185 | +2.01 % | +0.83 % | 93 % | 0.8 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (3 pagos) | 10,000 | no | 180 | +2.19 % | +0.24 % | 92 % | 1.2 | no |
| X4 basis venta ≥ +0.3 y funding en el piso (3 pagos) | 10,000 | sí | 184 | +1.81 % | +0.24 % | 93 % | 1.2 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (1 pago) | 5,000 | no | 231 | +2.63 % | +0.85 % | 91 % | 1.1 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (1 pago) | 5,000 | sí | 229 | +2.05 % | +0.84 % | 91 % | 1.1 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (1 pago) | 10,000 | no | 226 | +2.16 % | +0.13 % | 91 % | 1.9 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (1 pago) | 10,000 | sí | 231 | +1.62 % | +0.13 % | 91 % | 1.9 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (3 pagos) | 5,000 | no | 150 | +2.55 % | +1.13 % | 94 % | 0.8 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (3 pagos) | 5,000 | sí | 152 | +2.14 % | +1.11 % | 94 % | 0.8 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (3 pagos) | 10,000 | no | 146 | +2.06 % | -0.26 % | 94 % | 1.6 | no |
| X4 basis venta ≥ +0.5 y funding en el piso (3 pagos) | 10,000 | sí | 148 | +1.64 % | -0.26 % | 93 % | 1.6 | no |

## 3. Entrada: filtro por fracción de las 24 h con basis ≥ θ (sobre P0 prod)

Paridad muestreo horario (prod) vs velas 1m: ρ Spearman 0.86 (n 84552).

| filtro | medición | % candidatos | entra % (kept) | entra % (excl.) | media kept | media excl. |
|---|---|---|---|---|---|---|
| ≥ 30% | horaria | 35 | 96 | 65 | +1.97 | +0.98 |
| ≥ 50% | horaria | 24 | 96 | 69 | +1.98 | +1.12 |
| ≥ 70% | horaria | 12 | 96 | 73 | +2.22 | +1.20 |
| ≥ 30% | 1m | 39 | 95 | 63 | +1.95 | +0.92 |
| ≥ 50% | 1m | 22 | 96 | 70 | +2.06 | +1.12 |
| ≥ 70% | 1m | 9 | 96 | 74 | +2.49 | +1.21 |

| filtro (horaria) | capital | sin > +20 % | ops | %/mes | p10 mes | utilización | DD % | vs base |
|---|---|---|---|---|---|---|---|---|
| E5 fill ≥ 30% | 5,000 | no | 70 | +1.77 % | +0.08 % | 98 % | 0.9 | ok |
| E5 fill ≥ 30% | 5,000 | sí | 71 | +1.56 % | +0.03 % | 98 % | 0.9 | ok |
| E5 fill ≥ 30% | 10,000 | no | 68 | +1.98 % | +0.56 % | 98 % | 1.2 | ok |
| E5 fill ≥ 30% | 10,000 | sí | 69 | +1.55 % | +0.27 % | 98 % | 1.2 | ok |
| E5 fill ≥ 50% | 5,000 | no | 69 | +1.99 % | +0.44 % | 99 % | 1.2 | ok |
| E5 fill ≥ 50% | 5,000 | sí | 69 | +1.55 % | +0.25 % | 99 % | 1.2 | no |
| E5 fill ≥ 50% | 10,000 | no | 70 | +1.75 % | +0.62 % | 98 % | 2.1 | ok |
| E5 fill ≥ 50% | 10,000 | sí | 71 | +1.27 % | +0.21 % | 99 % | 3.5 | no |
| E5 fill ≥ 70% | 5,000 | no | 70 | +1.51 % | +0.20 % | 98 % | 2.1 | no |
| E5 fill ≥ 70% | 5,000 | sí | 70 | +1.16 % | +0.09 % | 98 % | 2.2 | no |
| E5 fill ≥ 70% | 10,000 | no | 64 | +1.82 % | +0.62 % | 96 % | 1.0 | ok |
| E5 fill ≥ 70% | 10,000 | sí | 63 | +1.20 % | +0.32 % | 95 % | 1.0 | no |

## 5. Veredicto

- X4 basis venta ≥ +0.2 y funding en el piso (1 pago): **no pasa**
- X4 basis venta ≥ +0.2 y funding en el piso (3 pagos): **no pasa**
- X4 basis venta ≥ +0.3 y funding en el piso (1 pago): **no pasa**
- X4 basis venta ≥ +0.3 y funding en el piso (3 pagos): **no pasa**
- X4 basis venta ≥ +0.5 y funding en el piso (1 pago): **no pasa**
- X4 basis venta ≥ +0.5 y funding en el piso (3 pagos): **no pasa**
- E5 fill ≥ 30% (horaria): **pasa**
- E5 fill ≥ 50% (horaria): **no pasa**
- E5 fill ≥ 70% (horaria): **no pasa**
