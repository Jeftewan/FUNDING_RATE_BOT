---
name: chequeo-quincenal
description: Chequeo quincenal del modelo y de la operación real (dataset Binance, salud del modelo, gate ml_v2, rendimiento real vs predicho). Usar cuando toque el chequeo del calendario de CLAUDE.md o el usuario pida revisar si re-entrenar.
---
# Chequeo quincenal

Correr en background y leer solo las cifras con `ctx_execute` (nunca el log completo):

1. `python scripts/binance_dataset.py` (incremental).
2. `python scripts/ml_health.py --refresh-cache` → `reports/ml_health_YYYYMMDD.md`: IC modelo vs heurístico con
   IC bootstrap, IC semanal, PSI (alerta > 0.25).
3. `python -u scripts/ml_v2.py --refresh` → gate: una variante se exporta solo si gana en WF **y** hold-out.
4. `python scripts/live_performance.py` → predicho vs funding vs precio vs fees por trade y por mes.
5. `python scripts/ops_review.py --fetch db --railway` + `python scripts/gap_study.py --reuse` (si existe) →
   cascada backtest → real.

Resumen al usuario (≤ 10 líneas): IC y uplift, PSI máx., ¿pasa el gate? (sí/no), APR real del mes por
componente, mayor brecha. Registrar la decisión en `CLAUDE.md` (una línea) y el detalle en
`docs/decisiones/historial-estudios.md`. No exportar modelo sin que pase el gate.
