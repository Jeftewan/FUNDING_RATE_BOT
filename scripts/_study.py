#!/usr/bin/env python3
"""Evaluación común de los estudios: carteras con arranques escalonados y bootstrap de semanas — LOCAL.

Una operación = dict/fila con sym, t_ms (decisión), out_ms (salida), net (% del nocional) y, opcional, size (0–1).
"""
import numpy as np
import pandas as pd

DAY = 86_400_000
WEEK = 7 * DAY
Q0 = int(pd.Timestamp("2026-10-01", tz="UTC").value // 1_000_000)      # trimestre reciente
OFFSETS = 28


def book(sym, t, out, size, slots, start):
    """Índices tomados: orden ya dado (tiempo, prioridad); un token a la vez; el cupo se ocupa hasta la salida."""
    busy, taken = [], []
    for i in range(int(np.searchsorted(t, start)), len(t)):
        if busy and min(b[0] for b in busy) <= t[i]:
            busy = [b for b in busy if b[0] > t[i]]
        if len(busy) >= slots or size[i] <= 0 or any(b[1] == sym[i] for b in busy):
            continue
        busy.append((out[i], sym[i]))
        taken.append(i)
    return taken


def simulate(df: pd.DataFrame, score: str, slots=5, cap_frac=None, t0=None, t1=None, offsets=OFFSETS):
    """Cartera promedio de `offsets` arranques diarios. `cap_frac` = nocional por cupo / capital (1x: 1/slots/2).
    → dict con la serie semanal (% del capital, por semana de salida), curva diaria, %/mes, caída y operaciones."""
    d = df.sort_values(["t_ms", score], ascending=[True, False])
    t0, t1 = t0 if t0 is not None else int(d.t_ms.min()), t1 if t1 is not None else int(d.t_ms.max()) + 1
    d = d[(d.t_ms >= t0) & (d.t_ms < t1)]
    cap_frac = cap_frac if cap_frac is not None else 1 / slots / 2
    sym, t, out, net = d.sym.to_numpy(), d.t_ms.to_numpy(np.int64), d.out_ms.to_numpy(np.int64), d.net.to_numpy(float)
    size = d["size"].to_numpy(float) if "size" in d else np.ones(len(d))
    end = max(int(out.max()) if len(out) else t1, t1)
    days = pd.RangeIndex(t0 // DAY, end // DAY + 1)
    curves, taken_all, dds = [], [], []
    for k in range(offsets):
        tk = book(sym, t, out, size, slots, t0 + k * DAY)
        pnl = pd.Series(net[tk] * size[tk] * cap_frac, index=out[tk] // DAY).groupby(level=0).sum()
        pnl = pnl.reindex(days, fill_value=0.0)
        eq = 100 + pnl.cumsum()
        dds.append(float(((eq.cummax() - eq) / eq.cummax()).max() * 100))
        curves.append(pnl)
        taken_all.append(np.array(tk, dtype=int))
    daily = pd.concat(curves, axis=1).mean(axis=1)
    idx = np.concatenate(taken_all) if taken_all else np.array([], int)
    ops = net[idx]
    n_days = max(1, (end - t0) / DAY - (offsets - 1) / 2)
    worst = np.sort(ops)[: max(1, int(np.ceil(len(ops) * 0.01)))] if len(ops) else np.array([0.0])
    return {"daily": daily, "weekly": daily.groupby(daily.index // 7).sum(), "month": float(daily.sum() / n_days * 30),
            "dd": float(np.mean(dds)), "ops": len(idx) / offsets, "mean_op": float(ops.mean()) if len(ops) else 0.0,
            "es1": float(worst.mean()), "taken": d.iloc[idx]}


def boot_ci(x, n=2000, seed=7, scale=30 / 7):
    """IC 95 % de la media semanal (reescalada a %/mes) por bootstrap de semanas."""
    x = np.asarray(x, float)
    if len(x) < 4:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    m = x[rng.integers(0, len(x), (n, len(x)))].mean(1) * scale
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def diff_ci(a: pd.Series, b: pd.Series, **k):
    j = pd.concat([a, b], axis=1).fillna(0.0)
    d = j.iloc[:, 0] - j.iloc[:, 1]
    return (float(d.mean() * 30 / 7), *boot_ci(d, **k))


def quarters(daily: pd.Series, min_days=45) -> pd.Series:
    """%/mes por trimestre natural, solo trimestres con ≥ `min_days` días."""
    q = pd.PeriodIndex(pd.to_datetime(daily.index.to_numpy() * DAY, unit="ms"), freq="Q")
    g = daily.groupby(q)
    r = g.sum() / g.size() * 30
    return r[g.size() >= min_days]


def auc(x, y) -> float:
    x, y = pd.Series(np.asarray(x, float)), pd.Series(np.asarray(y, int))
    ok = x.notna()
    r, y = x[ok].rank(), y[ok]
    n1, n0 = int(y.sum()), int(len(y) - y.sum())
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else float("nan")


def md(df: pd.DataFrame, nd=2) -> str:
    def f(v):
        if isinstance(v, (float, np.floating)):
            return "—" if np.isnan(v) else f"{v:.{nd}f}"
        return str(v)
    head = "| " + " | ".join(map(str, df.columns)) + " |"
    return "\n".join([head, "|" + "---|" * len(df.columns), *("| " + " | ".join(f(v) for v in r) + " |"
                                                             for r in df.itertuples(index=False))])
