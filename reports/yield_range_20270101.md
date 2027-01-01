# Yield: ancho y colocación del rango (2027-01-01)

Pre-registro: `reports/prereg_yield_range_20270101.md`. Código: `scripts/yield_levels.py`, `scripts/yield_range_study.py`.

## Resultado
**Ningún rango pasa la puerta: C1 sigue con 1,5 · σ14 · √7.** El más angosto (1,0) gana más en promedio, pero empeora el tramo malo y su vecino rinde menos que el actual.
**Soportes y resistencias no alargan la estancia en el rango:** quedan descartados.

## 1 · Soportes y resistencias
41 activos, velas por hora desde feb-2024 y diarias de 10 años. Duración hasta salir, contra los mismos bordes (en σ) barajados entre fechas del mismo activo y trimestre. Hacía falta ≥ +10 %.

| Nivel | Entradas | Por hora, 33 meses (IC 96,7 %) | Diario, 118 meses | Rebote al tocarlo, hora: real / control |
|---|---|---|---|---|
| N1 máximos y mínimos locales | 14.053 | −0,3 % (−1,2 a +0,7) | +0,4 % | 25,2 / 27,7 % |
| N2 zonas de volumen | 16.892 | −0,9 % (−2,0 a +0,1) | −0,5 % | 25,9 / 27,8 % |
| N3 máximo y mínimo de 20 sesiones | 18.022 | +2,2 % (+1,3 a +3,0) | +1,1 % | 27,0 / 26,9 % |

N3 tiene un efecto estable pero mínimo. Control de la prueba: en azar no da ventaja; con rebotes puestos a propósito la encuentra.

## 2 y 3 · Anchos en los pools
Pareada: 379 entradas, 16 activos, 14 días cada una, puntos anuales contra el actual sobre el capital de un cupo. Cartera: C1, 5.000 USD, 7 arranques, costos medidos, % anual.

| Caso | Pareada (IC 90 %) | Todo | 14–60 | 60–105 | 105–150 (malo) | Rival +50 % | Peor semana | Caída | Operaciones |
|---|---|---|---|---|---|---|---|---|---|
| **1,5 (actual)** | — | **53,3** | 89,0 | 21,9 | **4,5** | 16,9 | 0,06 | −1,27 | 23 |
| 1,0 | +7,4 (+3,8 a +13,0) | 67,2 | 190,7 | 29,4 | 1,2 | 24,4 | −0,39 | −1,47 | 41 |
| 1,25 | +2,2 (+0,0 a +5,5) | 46,7 | 96,0 | 15,7 | 3,6 | 15,8 | 0,01 | −1,22 | 21 |
| 1,75 | −2,6 (−4,4 a −0,6) | 36,8 | 73,9 | 15,2 | 5,2 | 13,4 | −0,39 | −1,36 | 17 |
| 2,0 | −5,1 (−8,2 a −1,7) | 28,3 | 64,0 | 12,7 | 4,1 | 11,6 | −0,73 | −1,20 | 14 |
| 2,5 | −8,4 (−14,0 a −3,2) | 31,8 | 77,9 | 12,5 | 4,4 | 10,7 | −0,54 | −0,90 | 10 |
| 3,0 | −12,7 (−19,3 a −6,7) | 24,6 | 61,8 | 10,6 | 2,3 | 12,6 | −0,56 | −0,85 | 9 |
| A2 costo y margen | +7,6 (+4,0 a +13,1) | 67,1 | 190,7 | 29,2 | 1,2 | 24,5 | −0,39 | −1,47 | 41 |
| A3 σ reciente | −1,1 (−2,3 a +0,2) | 47,3 | 92,9 | 22,1 | 4,4 | 13,6 | −0,24 | −1,15 | 17 |
| S1 esperar 24 h en el borde | −0,8 (−4,6 a +2,0) | 33,1 | 80,6 | 20,4 | 5,7 | 11,6 | −0,12 | −0,90 | 12 |

Vecinos: A2 ×0,85 / ×1,15 → 68,3 / 46,9; A3 → 34,6 / 38,6; S1 con 12 / 48 h → 29,1 / 43,1.

## Puerta
| Caso | 1 pareada | 2 cartera y rival | 3 riesgo y tramo malo | 4 vecinos | 5 mitades |
|---|---|---|---|---|---|
| 1,0 | ✓ | ✓ | ✗ 1,2 < 4,5 | ✗ 1,25 da 46,7 | ✓ |
| A2 | ✓ | ✓ | ✗ 1,2 < 4,5 | ✗ ×1,15 da 46,9 | ✓ |
| 1,25 | ✓ justo (IC desde +0,04) | ✗ 46,7 < 53,3 | ✗ 3,6 < 4,5 | ✓ | ✓ |
| 1,75 a 3,0, A3, S1 | ✗ | ✗ | — | — | ✗ |

Ningún caso cumplió 2 y 3 en la primera pasada, así que no se releyó liquidez, como estaba escrito.

## Lectura
- **Más ancho no es más seguro.** De 1,75 en adelante baja el rendimiento y el tramo malo casi no cambia. El 1,5 no estaba corto.
- **Más angosto cobra más y opera casi el doble** (41 contra 23). La ventaja se concentra en la época buena: +12,8 puntos pareados en los días 14–60 y +1,1 en los 60–105. En el tramo malo la pareada da +7,0, pero con 22 entradas
  y signo contrario al de la cartera: no concluye.
- **A2 es 1,0 con otro nombre:** en el 98,7 % de las entradas la fórmula pide el mínimo permitido. Confía en que el margen esperado se cumpla, y ese margen es lo que peor se predice.
- **Esperar en el borde no ahorra:** pierde tiempo sin cobrar.
- **La cartera es ruidosa:** que 1,25 quede por debajo de 1,0 y de 1,5 muestra que 10 puntos pueden venir de qué pools tocaron. La pareada es más fiable y dice que angostar ayuda en promedio.

Julio–agosto (informativo, 2 operaciones): 1,0 15,6 %, 1,25 14,0 %, actual 12,9 %, 1,75 12,2 %, 2,0 10,5 %.

## Límites
- Los mismos 150 días de los estudios anteriores; 9 bloques de dos semanas y 16 activos.
- Los días que solo ocupan los rangos nuevos usan una lectura de liquidez, no varias.
- Con nada aprobado no hay cambio en producción. **1,0 es el único candidato que merece papel**, no dinero real.
