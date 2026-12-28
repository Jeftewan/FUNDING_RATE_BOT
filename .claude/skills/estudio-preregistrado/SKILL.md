---
name: estudio-preregistrado
description: Procedimiento para estudiar una estrategia, filtro, señal o variante del modelo en este repo (pre-registro, datos al día, corrida, gate, registro). Usar cuando se pida probar si una idea mejora la rentabilidad o el riesgo, antes de tocar código de producción.
---
# Estudio pre-registrado

1. **¿Ya se probó?** Buscar en «Descartado» de `CLAUDE.md` y en `docs/decisiones/historial-estudios.md`. Sin hipótesis
   nueva, no se repite.
2. **Pre-registro** `reports/prereg_<tema>_<fecha>.md`: qué se vio ya de los datos, regla exacta, costos, variantes (pocas y
   cerradas), periodo de prueba y gate con números. Commit **antes** de correr.
3. **Datos al día**: `python -u scripts/refresh_data.py --check`. Si falla, `--only <fuente>` y repetir.
4. **Script** `scripts/<tema>_study.py`: reutilizar `_exec_engine` (Alpha), `_bars` (velas 1 h con volumen), `_study`
   (carteras escalonadas y bootstrap semanal). Crudo a `cache/`, resumen a `reports/`. Corridas largas en background.
5. **Trampas ya pagadas**:
   - label que mira 30 d con purga de 16 d (fuga) → entrenar solo con salidas ya ocurridas;
   - descartar operaciones sin salida al final (censura) → cerrarlas a mercado;
   - mes en curso guardado a medias → `_stale`;
   - lista de tokens de hoy (supervivencia) → incluir deslistados;
   - una sola trayectoria de cartera → promediar arranques.
6. **Test** de anticipación: alterar los datos posteriores a `t` no cambia la decisión en `t`.
7. **Gate** tal como se escribió. Si no pasa, no hay código de producción y se dice así.
8. **Registro**: resultado y cifras en el historial; la decisión en `CLAUDE.md` (Descartado o Configuración).
