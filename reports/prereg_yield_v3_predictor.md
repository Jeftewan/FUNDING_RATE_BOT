# Pre-registro Yield v3: predictor que anticipa pools (2026-12-31, 23:00)

**Ya visto:** el selector de nivel no pasó con la regla base; C1 se eligió con este mismo periodo. **No visto:** si un modelo anticipa el cambio y cómo rinde con C1.
Datos y variables: los del selector (27 variables, 118 pools de acciones/oro más cripto para entrenar). Entrenamiento hacia adelante cada 7 días con purga de 7; 4 semanas finales reservadas.

**Prueba A · anticipar.** Solo pool-día que hoy NO son buenos (margen sin picos < 1,3) y elegibles por liquidez y costo ≤ 0,2 %. Objetivo: margen de los 7 días siguientes > 1,5. Logística y HistGB contra
ordenar por el margen de 14 días y por el de 3. **Pasa si**, en las dos partes, AUC ≥ 0,60, supera por ≥ 0,03 al mejor orden simple y el 10 % más alto acierta ≥ 1,5 veces la frecuencia base.

**Prueba B · cartera** (C1, costos medidos, 7 arranques). `predictor`: el margen predicho reemplaza al de la regla para entrar y salir, también en pools que aún no son buenos. `veto`: el menor entre la regla y el
modelo. Ridge y HistGB. **Pasa si**, en las dos partes, el rendimiento no es menor que C1, la peor semana no empeora más de 0,2 puntos y con rival +50 % también iguala o supera a C1.

Si B pasa, el predictor entra en papel junto a C1; si no, queda en sombra. No se ajustan umbrales ni se añaden variables en esta prueba.
