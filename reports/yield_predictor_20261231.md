# Yield v3: ¿se pueden anticipar los mejores pools? (2026-12-31)

Pre-registro: `reports/prereg_yield_v3_predictor.md`. Código: `scripts/yield_predict.py`. Costos medidos. «Adelante» = 28-sep a 2-dic; «reservado» = 3-dic a 30-dic.

## Resultado
**Hoy no pasa: queda en sombra.** Hay señal para anticipar, pero el margen de 14 días la captura casi igual, y en cartera el predictor rinde menos que C1.

## A · Anticipar (pools operables que hoy no son buenos → margen > 1,5 en los 7 días siguientes)
| | AUC adelante | AUC reservado | Acierto del 10 % más alto, adelante / reservado |
|---|---|---|---|
| Frecuencia base | — | — | 16,8 / 20,8 % |
| Orden por margen de 14 días | **0,783** | 0,642 | 47,7 / 30,4 % |
| Orden por margen de 3 días | 0,679 | 0,613 | 43,1 / 26,1 % |
| Logística | 0,772 | 0,652 | 39,9 / 30,4 % |
| HistGB | 0,741 | **0,685** | 45,8 / 43,5 % |

Se pedía superar por 0,03 al mejor orden simple en las dos partes. HistGB lo logra solo en la reservada (+0,043).

## B · Cartera (anualizado, rival normal / rival +50 %)
| | Adelante | Reservado |
|---|---|---|
| **C1, solo reglas** | **35,1** / −1,1 % | 3,4 / −2,2 % |
| Predictor ridge | 10,0 / 3,9 % | −6,0 / −2,2 % |
| Predictor HistGB | 18,7 / 2,9 % | −13,5 / 2,1 % |
| Veto ridge | 12,2 / 2,3 % | 4,0 / 4,5 % |
| Veto HistGB | 15,4 / 2,2 % | 3,8 / 4,5 % |

El veto casi no opera con más rivales: su 4,5 % es Kamino. En la primera corrida los casos con rival descontaban la competencia dos veces; se corrigió y los demás no cambiaron.

## Aviso sobre C1
El 16,9 % de C1 con rival +50 % viene de agosto y septiembre. Desde el 28-sep, con esa competencia, da −1,1 % y −2,2 %: más liquidez rival en los pools lo deja por debajo de Kamino.

## Qué le falta al predictor
Aprende de 150 días y de variables que ya reflejan el volumen pasado. Para anticipar hacen falta causas: fechas de resultados, noticias, volumen e interés abierto del perp antes que el pool, incentivos
nuevos y entrada o salida de liquidez cada hora. Ninguna se probó; el registro en vivo puede guardarlas. Nueva prueba con ≥ 8 semanas registradas.
