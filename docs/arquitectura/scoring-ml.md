# Scoring heurístico y modelo ML (detalle movido desde CLAUDE.md el 2026-12-13)


## Sistema de scoring v11.0

Puntaje **0–100**. Re-optimizado con Optuna (600 trials) sobre 90 días de
`funding_rate_snapshots` vía `scripts/scoring_optimizer.py`. **Cambio de objetivo
vs v10.6:** el optimizer ahora maximiza **APR-neto (velocidad de capital)** neto de
fees, ajustado a riesgo y predictivo — no la durabilidad. Motivo: v10.6 premiaba la
estabilidad e **invertía el yield** (daba más score a 0.05%/día que a 0.18%/día). En
validación el bucket de score alto pasa de Net APR −10.9 a **+34.3** y el decil top
deja de empatar con el tier 2. Ver `reports/optimizer_20260617.md` y
`reports/profit_{diagnosis,simulation}_20260616.md`.

| Dimensión | Puntos (v10.6→v11.0) | Cambio |
|-----------|--------|-----------------------|
| Consistencia | 46 → **50** | streak/pct_positive (predictor real, ρ≈0.4) |
| Yield | 17 → **30** | **monótono** ahora (más yield = más score) |
| Fee efficiency | 8 → **16** | clave para el neto |
| Estabilidad | 21 → **4** | cv es peso muerto (ρ≈0.05 vs net) |
| Liquidez | 6 → **0** (spot_perp) | sin poder predictivo; cross/defi conservan 6 |
| Tendencia | 1 → **0** | irrelevante |

**Yield monótono con saturación:** `yield_day_pct` → factor creciente
(0.25/0.40/0.60/0.90/1.0) en umbrales 0.025/0.08/0.19/0.44 %/día × peso 30. El
reality-guard ya no es hard-cap sino un **multiplicador suave** (×0.90 si
`current_rate > 4× settlement_avg`).  
**Penalizaciones:** momentum accel −1 / decel −8 / neg −4; z-score (umbrales
3.3/2.6/1.8/1.5/0.9, hasta −23).  
**Hard caps:** z>2.0 → máx 47; streak<3 con percentil≥85 → máx 36 (el reality
hard-cap desaparece, vive en el multiplicador de yield).  
**Thin history** (<5 muestras): defaults neutros **re-escalados** a v11.0
(stability=3, consistency=22) para no sobre-acreditar símbolos nuevos/DeFi.

> v11.0 se re-optimizó solo sobre `spot_perp` (liquidez→0). Para
`cross_exchange`/`defi` se **conserva** la estructura de liquidez de v10.6 (6 pts),
sin re-validar — pendiente de un tuning propio. El optimizador nunca aplica cambios
solo — esta adopción fue manual tras revisar el reporte. `scripts/scoring_optimizer.py:BASELINE_PARAMS`
ya está en v11.0 (evaluado con `parametric_score_candidate`; v10.6 queda como `BASELINE_V106_PARAMS`).

Para **cross_exchange / DeFi**, los indicadores (momentum, z-score, percentile, regime) se calculan sobre `period_diffs` — diferencial por-período emparejado por timestamp — en lugar del `diff_series` diario. Esto garantiza ≥5-15 muestras incluso con pocos días de histórico. Ver `analysis/arbitrage.py:_analyze_differential_history`.

El parámetro `mode` (`spot_perp` / `cross_exchange` / `defi`) ajusta los umbrales de liquidez.

Grades: A ≥85, B ≥70, C ≥55, D <55.

---

## Scoring ML en producción (el modelo manda el ranking)

Desde Etapa 3 (diagnóstico ML, PR #87) se confirmó que un GradientBoosting bate
al heurístico v11.0 de forma **estable y material** (uplift rank-IC +0.115 medio,
σ=0.021, positivo en los 5 folds walk-forward; Δ net_apr top-1% ≈ +24 anualizado).
La adopción (Opción B): **entrenar local, servir en prod**. El modelo **manda el
ranking**; el heurístico v11.0 queda como **fallback** si el modelo no carga o
falla.

**Estimador actual (desde 2026-09-13):** `HistGradientBoostingRegressor` (31 hojas,
300 iter, lr 0.05, `min_samples_leaf=200`) entrenado con **todas** las filas,
reemplazando al GBR 300×depth3 sobre 200k. Elegido en
`reports/ml_experiments_20260913.md` (10 candidatos, mismo walk-forward): uplift IC
+0.126 vs +0.112, Δtop10 +4.9 vs +4.1, ~7× más rápido. Peso por recencia, huber y
GBR más profundo no aportaron. **Calibración** con las predicciones de los últimos
14 d (`CALIB_WINDOW_DAYS`): con todo el train los scores fuera de muestra salían
inflados (mediana ~74, 55% ≥70).

### Riesgo #1 y su solución — PARIDAD de features

El modelo se entrena offline y predice online; si los features difieren, se rompe
en silencio. Solución: un **feature-builder compartido**
(`analysis/ml_features.py:build_feature_vector`) usado por entrenamiento E
inferencia. Garantías de paridad por construcción:

- **Indicadores** (`z`, `momentum`, `percentile`): salen de
  `compute_all_indicators`, que internamente toma `abs()` de todo → el signo del
  rate no afecta; prod y offline dan el mismo valor.
- **`fee_drag`**: NO se toma del orderbook (no reconstruible offline). Se computa
  **determinista** desde `settlement_avg` y `ppd`
  (`fee_drag_deterministic`, hold 30d, fee round-trip 0.30%), idéntico en ambos
  lados. El `fee_drag` real del orderbook que trae prod **se ignora** para el
  modelo.

`FEATURE_NAMES` (orden FIJO, 14): `cv, min_ratio, streak, pct, volume,
settlement_avg, ppd, fee_drag_det, current_rate_abs, reality_ratio, z_value,
mom_points, pctl_percentile, pctl_points`. **No reordenar sin re-entrenar** (el
`.joblib` asume posiciones).

### Componentes

| Archivo | Rol |
|---------|-----|
| `analysis/ml_features.py` | Feature-builder compartido (stdlib, sin sklearn). Única fuente del vector. |
| `analysis/ml_scorer.py` | **Prod**: `load_model()` (singleton al startup), `predict_score(params, indicators) → (score 0–100, pred) | None`. Import perezoso de joblib; cualquier fallo → `None` → heurístico. |
| `scripts/ml_train.py` | **Local**: entrena/valida/exporta. Corre cada ~15 días. |
| `scripts/ml_experiments.py` | **Local**: compara variantes de estimador con el mismo walk-forward (cachea features en `cache/ml_exp_*`). No exporta. |
| `models/scoring_model.joblib` | Artefacto commiteado (`{model, calibration_pcts, feature_names, model_version, train_window, val_metrics}`). Viaja con el deploy (no en `.gitignore`). |

### Flujo en el scan (`analysis/arbitrage.py`)

En `_analyze_spot_perp` y `_analyze_cross_exchange`, tras `opportunity_score`
(que deja los indicadores en `params["_indicators"]`),
`ArbitrageScanner._resolve_score(sc, params)` consulta el modelo **solo si
`mode == "spot_perp"`** (desde 2026-09-13: el modelo se entrena con series de tasa
única y en cross/defi no hay label válido — IC en vivo −0.105; esos modos usan el
heurístico con `model_prediction=None`). Si predice,
`score = model_score` (calibrado 0–100 vía percentiles de las predicciones de los últimos 14 d de train),
`score_heuristic = sc`, `model_prediction = pred`. Si no, los tres caen al
heurístico. El scan ya ordena por `score` → rankea por modelo. `grade`,
filtros `min_score` y todo lo demás operan sobre `score` (sin cambios). Campos
nuevos en los dataclasses `SpotPerpOpportunity`/`CrossExchangeOpportunity`:
`score_heuristic`, `model_prediction` (expuestos en `to_dict`).

### Logging para validación en vivo

`score_snapshots.model_prediction` (FLOAT) + `model_version` (VARCHAR) — escritos
en `scanner/worker.py:_store_score_snapshots` desde `opp["model_prediction"]` y
`ml_scorer.model_version`. Migración en `core/database.py`. Alimentan la
validación de predicciones previas de `ml_train.py`.

### Loop operativo de re-entreno (~cada 15 días, lo corre el usuario)

0. (Desde 2026-10-25) `python scripts/binance_dataset.py` (incremental) + `python -u scripts/ml_v2.py --refresh` (universo **CEX ∪ Alpha**, label H30, fee por venue) → gate = cartera WF **y** hold-out vs modelo vigente. `ml_binance.py`/`exit_policy_study.py` solo miran spot CEX: no usarlos como gate (ver "Auditoría 2026-10-25").

1. `pip install -r requirements-dev.txt` (local).
1b. `python scripts/ml_health.py --refresh-cache` → salud del modelo VIVO fuera de
   muestra (filas posteriores a su train): IC modelo vs heurístico con CI bootstrap,
   label realista (sale tras el primer pago ≤0), IC semanal, PSI, calibración y PnL
   de `user_history`. Read-only → `reports/ml_health_YYYYMMDD.md`. Es la validación
   en vivo confiable: la de `score_snapshots` tiene sesgo de supervivencia (recorte
   a 30 filas/par).
2. `python -u scripts/ml_train.py --refresh-cache` → re-descarga 90d de snapshots,
   valida el modelo vivo contra el net_apr real de sus predicciones de ≥14d atrás
   (IC principal solo `spot_perp`; cross se desglosa aparte porque su label offline
   no aplica), entrena uno nuevo (HistGB sobre 90d), walk-forward vs heurístico
   v11.0, calibra el score, exporta `models/scoring_model.joblib`. Tarda ~15 min.
3. Revisar `reports/ml_train_YYYYMMDD.md`: ¿el IC en vivo se sostuvo? ¿el nuevo
   modelo bate al heurístico en walk-forward (uplift>0 en todos los folds, medio
   ≥0.05, σ≤0.05)?
4. Si convence: `git add models/scoring_model.joblib && commit && push` → Railway
   redeploya. Si no: investigar drift antes de promover.

**Rigor del walk-forward (desde 2026-10-09):** purging de `PURGE_DAYS=14` (el
label mira hasta 14d adelante; `--purge-days 0` reproduce el método viejo) y
series cortadas en huecos de recolección (`scripts/_scoring_data.py:split_on_gaps`).
El scanner es event-driven: **sin posiciones abiertas no escribe snapshots**
(hueco 2026-09-14→09-21), y sin el corte esos saltos se leían como pagos
consecutivos (~22% de filas afectadas). Ver `reports/ml_health_20261009.md`,
`reports/research_funding_ml_20261009.md`, `reports/business_profitability_20261009.md`.

### ⚠️ Pinning crítico de scikit-learn

El `.joblib` **debe cargarse con la MISMA versión** de scikit-learn que lo creó.
`scikit-learn==1.9.0` (+ `numpy==2.4.6`, `joblib==1.5.3`) están pinneados
**idénticos** en `requirements.txt` (prod) y `requirements-dev.txt` (local). Un
mismatch rompe `joblib.load` en Railway → `load_model` devuelve `False` y prod cae
al heurístico (degradación segura, pero se pierde el modelo). Re-pinnear ambos si
se cambia de versión al re-entrenar.

### Guardrails

- Modelo no carga / `predict` lanza → `None` → heurístico v11.0 (degradación
  segura, el scan nunca cae).
- `model_score` clampeado a [0,100] por la calibración por percentiles.
- `score_heuristic` se conserva y loguea → comparar modelo vs heurístico en vivo.
- Sin auto-trading nuevo: el modelo solo cambia el **ranking/score** mostrado;
  ejecutar órdenes sigue siendo decisión del usuario.

## Riesgo de desplome (`analysis/tail_risk.py`, encendido por defecto)

Se apaga con `TAIL_PENALTY=0`. En tokens Alpha con predicción > 0, score = calibración de `model_prediction − 457,6·P`. P es la
probabilidad de una caída ≥ 30 % en 4 h en los próximos 7 días. Coeficientes en `models/tail_risk.json`
(`tail_hazard_study.py --panel` y luego `--export`). `model_prediction` no cambia: lo usan el consenso y la validación en vivo.
Velas de 1 h del perp, una consulta por token y hora; si faltan, no descuenta y marca `risk_missing`. La interfaz ordena por el
APR descontado y avisa al abrir si es ≤ 0; no bloquea. Paridad con el estudio: `tests/test_tail_risk.py`.

## Evaluación y re-optimización del scoring (local, manual)

El scoring se revisa periódicamente porque los pesos óptimos cambian con el
régimen de mercado. Dos herramientas en `scripts/`, **ambas locales** (no corren
en Railway; leen su DB en **solo lectura** vía `DATABASE_URL`). Dependencias en
`requirements-dev.txt` (`optuna`, `pandas`, `sqlalchemy`, `numpy`) — **no** van en
el `requirements.txt` de producción. Capa de datos compartida en
`scripts/_scoring_data.py` (carga + caché de `funding_rate_snapshots`, features
crudos por ventana), reusada por ambos scripts.

| Script | Qué hace |
|--------|----------|
| `scripts/scoring_backtest.py` | **Evalúa** el scoring v10.5 actual: correlación score↔forward returns por componente, decay, mean-reversion z, valor del accel bonus. Importa el `opportunity_score` real (sin duplicar). Output: `reports/backtest_YYYYMMDD.md`. |
| `scripts/scoring_optimizer.py` | **Re-optimiza** los pesos vía Optuna sobre un scoring paramétrico que espeja v10.5. Split train/val temporal, gate de monotonicity, guard de overfitting. **Solo genera candidato + reporte; nunca toca `analysis/scoring.py`.** Alcance v1: spot_perp. Output: `reports/optimizer_YYYYMMDD.md`, `reports/scoring_candidate_YYYYMMDD.py`, `_trials.csv`. |
| `scripts/ml_diagnostic.py` / `scripts/ml_stability.py` | **Diagnóstico** (Etapa 3): ¿el ML supera el techo del heurístico? IC y walk-forward. Soporte de decisión, no producción. |
| `scripts/ml_train.py` | **Entrena/valida/exporta el modelo de producción** (loop de ~15d): valida predicciones previas, entrena HistGB, walk-forward, calibra, exporta `models/scoring_model.joblib`. NO despliega (imprime las instrucciones git). Ver sección "Scoring ML en producción". |
| `scripts/ml_experiments.py` | **Compara estimadores** (GBR/HistGB, hiperparámetros, recencia, loss) con el walk-forward de `ml_train` + diagnóstico de calibración. Output: `reports/ml_experiments_YYYYMMDD.md`. |

**Flujo de adopción:** correr el optimizer → leer el veredicto del reporte
(ADOPTAR / REVISAR / MANTENER) → si convence, copiar a mano la función del
candidato sobre `analysis/scoring.py:opportunity_score`. El optimizer nunca
aplica cambios automáticamente.

Lanzador local: `run_optimizer.ps1` (carga `DATABASE_URL` desde `.env`, valida
deps, reenvía flags al script).
