# Yield v2: reglas contra el apagón de nov–dic (2026-12-31)

Pre-registro: `reports/prereg_yield_v2_20261231.md`. Código: `scripts/yield_rules.py`, `yieldfarm/policy.py`. Costos medidos, 5.000 USD, 7 arranques, liquidez releída en 990 de 999 pool-día.

## Resultado
**La combinación C1 arregla la mayor parte del problema, con datos ya vistos.** Todo el periodo 53,3 %, tramo malo 4,5 % (la base −16,2 %), 0 semanas negativas de 18, caída −1,3 %, rival +50 % 16,9 %.
El desempate pre-registrado eligió **R6** (solo rango más ancho). R6 y C1 aprobaron el examen, que pesa poco. **Habilita papel, no dinero real.**

## Por qué se apagó
1. **Entraba en el pico.** Margen mediano 3,2 en los 3 días previos a entrar y 1,8–2,0 después. El pool no se daña porque entremos: se elige en su mejor momento y vuelve a lo normal.
2. **Bajó toda la clase:** margen mediano de los pools grandes 1,49 → 1,09 → 1,06.
3. **Fricciones:** de 0,4 % a ~1 % por operación (tokens caros, ajustes, separación pool–perp).

La base no rotaba: esperaba un borde o que el margen de 14 días bajara de 1,1.

## Reglas
| Caso | Todo | 14–60 | 60–105 | 105–150 | Rival +50 % |
|---|---|---|---|---|---|
| Base | 45,8 | 102,9 | 55,9 | −16,2 | 2,9 |
| R1 sin picos | 54,9 | 135,6 | 45,4 | 2,1 | 13,2 |
| R2 costo ≤ 0,2 % | 45,0 | 112,4 | 32,6 | −19,6 | 13,2 |
| R3 sin sobreprecio | 50,9 | 118,7 | 53,5 | −0,4 | 10,2 |
| R4 salida rápida | 28,0 | 121,3 | 26,0 | −52,3 | 3,4 |
| R5 rotar | 33,3 | 103,9 | 36,0 | −14,4 | −7,1 |
| R6 ancho 1,5 | 33,0 | 73,5 | 26,4 | 2,8 | 11,0 |
| R7 freno de mercado | 27,8 | 76,7 | 41,9 | −7,4 | 7,9 |
| **C1 = R1+R2+R3+R6** | **53,3** | 89,0 | 21,9 | **4,5** | **16,9** |
| C2 = C1+rotar | 41,2 | 116,2 | 18,0 | 2,8 | 16,5 |
| C3 = C1+R4+R7 | 36,6 | 86,7 | 18,1 | 3,5 | 9,2 |
| C4 = todas | 38,3 | 85,9 | 20,7 | 3,5 | 13,1 |

% anualizado. Tramos de 45 días: importa la dirección. En el tramo malo C1 gana lo mismo que Kamino porque casi no entra (38 % de uso): evita perder, no gana.

**Rotar y salir rápido empeoran:** las ventanas de 3 días predicen peor (IC 0,45) que la de 14 (0,56); rotar duplicó las operaciones (40 → 78) persiguiendo picos.

## Robustez
| | C1 | R6 |
|---|---|---|
| IC 90 % | 32–73 % | 17–51 % |
| 25.000 USD | 30,1 % | 23,8 % |
| 100.000 USD | 22,8 % | 7,2 % |
| Rival ×2 | 9,3 % | −0,2 % |
| Sin el activo que más aporta | 37,9 % | 30,6 % |
| Mitades de activos (antes de releer) | 31,8 / 35,5 % | 30,6 / 32,0 % |

## Examen, 21-jul a 17-ago (una vez)
| | Anualizado | Peor semana | Caída | Operaciones |
|---|---|---|---|---|
| Base | 73,8 % | 0,1 % | −0,7 % | 4,3 |
| R6 | 51,2 % | 0,1 % | −0,4 % | 3,3 |
| C1 | 12,9 % | 0,1 % | −0,4 % | 2,0 |

Ambas cumplen. Evidencia débil: unas 3 semanas, época buena, casi toda la ganancia de SPCX.

## Límites
- Las reglas nacieron de mirar este periodo y se probaron 12 casos: el 53 % está inflado por esa elección. No es una proyección.
- Ningún dato nuevo prueba otra época mala. Siguen los límites del primer estudio (costos de una noche festiva, precios por hora, sin congelaciones ni ADL).
- El 16,9 % de C1 con rival +50 % viene de agosto y septiembre; desde el 28-sep da −1,1 y −2,2 % (`yield_predictor_20261231.md`).

## Propuesta
Papel con C1 y R6 en paralelo, mismos pools y misma hora, ≥ 4 semanas y con pre-registro propio. El ejecutor puede construirse apagado; el dinero real espera al papel.
