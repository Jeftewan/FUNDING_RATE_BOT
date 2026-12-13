---
paths:
  - "analysis/ml_*.py"
  - "analysis/analysts.py"
  - "analysis/signal_features.py"
  - "scripts/ml_*.py"
  - "scripts/_scoring_data.py"
  - "scripts/_exec_engine.py"
  - "scripts/profit_study.py"
  - "models/**"
---
# Modelo y estudios

Detalle completo: `docs/arquitectura/scoring-ml.md` y `docs/decisiones/historial-estudios.md`.

- Paridad: `analysis/ml_features.py:build_feature_vector` y `window_stats` se usan offline y online; `fee_drag`
  determinista; `FEATURE_NAMES` orden fijo (14).
- `.joblib` se carga con la misma versión de scikit-learn que lo creó (pins idénticos en ambos requirements).
- Gate de promoción: `scripts/ml_v2.py` (universo CEX ∪ Alpha, label H30): cartera WF **y** hold-out mejores que el
  vigente. `ml_binance.py`/`exit_policy_study.py` no sirven de gate (solo spot CEX).
- Estudios: criterio pre-registrado y commiteado antes de correr; motor único `_exec_engine.py`; IC por bloques
  símbolo × semana, p5/p10, ≥ 80 % de trimestres. El label del último mes está censurado (solo salidas ocurridas).
- El universo Alpha de `cache/binance/alpha_tokens.json` es la lista de hoy (sesgo de supervivencia).
