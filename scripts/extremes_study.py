#!/usr/bin/env python3
"""Funding extremo: event study y reglas direccionales — LOCAL, read-only.

Pre-registro: reports/prereg_extremes_20261213.md (commit previo). Eventos = días con funding ≥ 0.30 %/día en
perps de Binance desde 2024 (`fr_binance.csv`, con deslistados); precios = velas 1h de data.binance.vision.

    python -u scripts/extremes_study.py --fetch     # velas 1h perp de los meses con eventos (+1)
    python -u scripts/extremes_study.py             # → reports/extremes_study_YYYYMMDD.md
"""
import argparse
import io
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from binance_dataset import OUT_CSV, VISION, _get  # noqa: E402

KL = ROOT / "cache" / "extremes" / "kl1h"
TH = 0.30                 # %/día
LAST_MONTH = "2026-11"    # último mes con velas mensuales publicadas
FEE = 0.05 + 0.10         # % por lado (taker + slippage)
SPOT_FEE = 0.50
HORIZONS = (1, 3, 7, 14)
RULES = {  # id: (lado, día de la racha, stop %, take %, días, venue)
    "L1": (1, 1, 15, 30, 14, "perp"),
    "L2": (1, 1, 10, 30, 7, "perp"),
    "L3": (1, 1, 15, 30, 14, "spot"),
    "S1": (-1, 3, 15, 30, 14, "perp"),
    "S2": (-1, 3, 30, 50, 14, "perp"),
    "S3": (-1, 1, 15, 30, 14, "perp"),
}


def klines(pair: str, month: str, market: str = "futures/um", fetch: bool = False):
    """Velas 1h [ts, o, h, l, c] cacheadas; None si no hay."""
    sub = "perp" if market == "futures/um" else "spot"
    path = KL / sub / f"{pair}-{month}.npy"
    if path.exists():
        a = np.load(path)
        return a if a.size else None
    if not fetch:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    r = _get(f"{VISION}/data/{market}/monthly/klines/{pair}/1h/{pair}-1h-{month}.zip", timeout=60)
    a = np.empty((0, 5))
    if r is not None:
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            raw = zf.read(zf.namelist()[0]).decode()
        a = np.array([ln.split(",")[:5] for ln in raw.splitlines() if ln and ln[0].isdigit()], dtype=float)
        if len(a) and a[0, 0] > 1e14:          # spot 2025+ viene en µs
            a[:, 0] //= 1000
    np.save(path, a)
    return a if a.size else None


def funding_daily() -> pd.DataFrame:
    fr = pd.read_csv(OUT_CSV, usecols=["symbol", "rate", "interval_hours", "funding_ts"])
    fr["daily"] = fr.rate * 24 / fr.interval_hours * 100
    fr["day"] = pd.to_datetime(fr.funding_ts, unit="ms").dt.floor("D")
    return fr


def events(fr: pd.DataFrame) -> pd.DataFrame:
    d = fr.groupby(["symbol", "day"]).daily.mean().reset_index().sort_values(["symbol", "day"])
    d["ext"] = d.daily >= TH
    prev = d.groupby("symbol").day.shift(1)
    new = ~(d.ext & d.groupby("symbol").ext.shift(1, fill_value=False) & (d.day - prev == pd.Timedelta(days=1)))
    d["run"] = (new | ~d.ext).groupby(d.symbol).cumsum()
    d["k"] = d[d.ext].groupby(["symbol", "run"]).cumcount() + 1
    e = d[d.ext & (d.day >= "2024-01-01")].copy()
    e["entry_ms"] = (e.day + pd.Timedelta(days=1)).astype("datetime64[ms]").astype(np.int64)
    return e[["symbol", "day", "daily", "k", "entry_ms"]]


def months_for(e: pd.DataFrame) -> set:
    out = set()
    for s, day in zip(e.symbol, e.day):
        p = pd.Period(day, "M")
        for m in (p - 1, p, p + 1):
            if str(m) <= LAST_MONTH:
                out.add((s, str(m)))
    return out


def series(sym: str, months) -> np.ndarray:
    arrs = [a for a in (klines(f"{sym}USDT", m) for m in sorted(months)) if a is not None]
    if not arrs:
        return None
    a = np.vstack(arrs)
    a = a[np.argsort(a[:, 0], kind="stable")]
    return a[np.r_[True, np.diff(a[:, 0]) > 0]]


def simulate(bars: np.ndarray, i0: int, side: int, stop: float, take: float, days: int):
    """Desde la vela i0 (open): (retorno bruto %, vela de salida, motivo). Stop antes que take en la misma vela."""
    p0 = bars[i0, 1]
    end = min(i0 + days * 24, len(bars)) - 1
    for i in range(i0, end + 1):
        hi, lo = bars[i, 2] / p0 - 1, bars[i, 3] / p0 - 1
        adverse = -lo if side > 0 else hi
        fav = hi if side > 0 else -lo
        if adverse * 100 >= stop:
            return -stop, i, "stop"
        if fav * 100 >= take:
            return take, i, "take"
    return side * (bars[end, 4] / p0 - 1) * 100, end, "tiempo"


def funding_paid(fr_sym: pd.DataFrame, t0: int, t1: int) -> float:
    """Σ rate % entre t0 y t1 (lo que paga el long)."""
    m = (fr_sym.funding_ts > t0) & (fr_sym.funding_ts <= t1)
    return float(fr_sym.rate[m].sum() * 100)


def block_ci(df: pd.DataFrame, col: str, seed: int = 7):
    week = pd.to_datetime(df.entry_ms, unit="ms").dt.isocalendar().week.astype(str) + \
        pd.to_datetime(df.entry_ms, unit="ms").dt.year.astype(str)
    b = df.assign(b=df.symbol + "_" + week).groupby("b")[col].agg(["sum", "size"])
    s, n = b["sum"].to_numpy(), b["size"].to_numpy(float)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(s), (2000, len(s)))
    boots = s[pick].sum(1) / n[pick].sum(1)
    return float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))


def run_rules(e: pd.DataFrame, fr: pd.DataFrame) -> pd.DataFrame:
    rows = []
    frs = {s: g.sort_values("funding_ts") for s, g in fr.groupby("symbol")}
    for sym, g in e.groupby("symbol"):
        bars = series(sym, {m for s, m in months_for(g) if s == sym})
        if bars is None:
            continue
        ts = bars[:, 0].astype(np.int64)
        for ev in g.itertuples():
            i0 = int(np.searchsorted(ts, ev.entry_ms))
            if i0 >= len(ts) or ts[i0] - ev.entry_ms > 3_600_000 or i0 + 14 * 24 >= len(ts):
                continue
            p0 = bars[i0, 1]
            base = {"symbol": sym, "entry_ms": ev.entry_ms, "k": ev.k, "daily": ev.daily,
                    "pre7": (p0 / bars[max(0, i0 - 168), 1] - 1) * 100}
            for h in HORIZONS:
                j = min(i0 + h * 24, len(bars) - 1)
                seg = bars[i0:j + 1]
                base[f"r{h}"] = (bars[j, 4] / p0 - 1) * 100
                base[f"mfe{h}"] = (seg[:, 2].max() / p0 - 1) * 100
                base[f"mae{h}"] = (seg[:, 3].min() / p0 - 1) * 100
            for rid, (side, k, stop, take, days, venue) in RULES.items():
                if ev.k != k:
                    continue
                gross, j, why = simulate(bars, i0, side, stop, take, days)
                fund = funding_paid(frs[sym], int(ts[i0]), int(ts[j]))
                if venue == "spot":
                    net = gross - 2 * SPOT_FEE
                else:
                    net = gross - 2 * FEE - side * fund
                rows.append({**base, "rule": rid, "gross": gross, "fund_paid": side * fund, "net": net,
                             "why": why, "days": (ts[j] - ts[i0]) / 86_400_000})
            if ev.k in (1, 3):
                rows.append({**base, "rule": f"evento_k{int(ev.k)}"})
    return pd.DataFrame(rows)


def evaluate(r: pd.DataFrame) -> pd.DataFrame:
    out = []
    for rid in RULES:
        g = r[r.rule == rid].copy()
        if g.empty:
            continue
        g["year"] = pd.to_datetime(g.entry_ms, unit="ms").dt.year
        g["q"] = pd.to_datetime(g.entry_ms, unit="ms").dt.to_period("Q").astype(str)
        tr, te = g[g.year <= 2025], g[g.year == 2026]
        lo, hi = block_ci(te, "net") if len(te) > 30 else (np.nan, np.nan)
        qs = te.groupby("q").net.agg(["mean", "size"])
        qs = qs[qs["size"] >= 30]
        qpos = int((qs["mean"] > 0).sum())
        ok = bool(tr.net.mean() > 0 and te.net.mean() > 0 and lo > 0 and len(qs) and qpos >= min(3, len(qs))
                  and len(qs) >= 3)
        out.append({"regla": rid, "n train": len(tr), "media train %": tr.net.mean(), "n test": len(te),
                    "media test %": te.net.mean(), "IC95 test": f"[{lo:.2f}, {hi:.2f}]",
                    "p5 test %": np.percentile(te.net, 5) if len(te) else np.nan,
                    "take %": (te.why == "take").mean() * 100, "stop %": (te.why == "stop").mean() * 100,
                    "funding pagado %": te.fund_paid.mean(), "trim +": f"{qpos}/{len(qs)}", "pasa": "sí" if ok else "no"})
    return pd.DataFrame(out)


def portfolio(g: pd.DataFrame, risk=0.01, slots=10) -> dict:
    """1 % del capital por evento, máx. 10 abiertos: %/mes medio y DD."""
    g = g.sort_values("entry_ms")
    busy, pnl = [], []
    for r in g.itertuples():
        busy = [b for b in busy if b > r.entry_ms]
        if len(busy) >= slots:
            continue
        end = r.entry_ms + int(r.days * 86_400_000)
        busy.append(end)
        pnl.append((end, r.net * risk))
    if not pnl:
        return {}
    p = pd.DataFrame(pnl, columns=["ms", "pct"])
    p["m"] = pd.to_datetime(p.ms, unit="ms").dt.to_period("M")
    mon = p.groupby("m").pct.sum()
    eq = (1 + p.sort_values("ms").pct / 100).cumprod()
    return {"%/mes": float(mon.mean()), "p10 mes": float(mon.quantile(0.1)),
            "DD %": float(((eq.cummax() - eq) / eq.cummax()).max() * 100), "ops": len(p)}


def md(df: pd.DataFrame) -> str:
    f = lambda v: f"{v:.2f}" if isinstance(v, (float, np.floating)) else str(v)  # noqa: E731
    return "\n".join(["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)] +
                     ["| " + " | ".join(f(v) for v in r) + " |" for r in df.itertuples(index=False)])


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    a = ap.parse_args()
    fr = funding_daily()
    e = events(fr)
    if a.fetch:
        todo = sorted(months_for(e))
        print(f"{e.symbol.nunique()} símbolos, {len(e)} eventos, {len(todo)} meses de velas", flush=True)
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda sm: klines(f"{sm[0]}USDT", sm[1], fetch=True), todo))
        print("velas listas", flush=True)
        return
    r = run_rules(e, fr)
    r.to_pickle(ROOT / "cache" / "extremes" / "rules.pkl")
    ev = r[r.rule.str.startswith("evento")]
    stud = ev.groupby("rule")[[f"r{h}" for h in HORIZONS] + [f"mfe{h}" for h in HORIZONS] + [f"mae{h}" for h in HORIZONS]].median().reset_index()
    p30 = ev.assign(hit=lambda x: (x.mfe14 >= 30) & ~((x.mae14 <= -15))).groupby("rule").hit.mean().mul(100)
    stud["P(+30 sin −15) 14d %"] = stud.rule.map(p30)
    stud["n"] = stud.rule.map(ev.rule.value_counts())
    pre = ev[ev.rule == "evento_k1"].assign(pre=pd.qcut(ev[ev.rule == "evento_k1"].pre7, 4, labels=["Q1", "Q2", "Q3", "Q4"]))
    pre_t = pre.groupby("pre", observed=True)[["pre7", "r1", "r3", "r7", "r14"]].median().reset_index()
    ver = evaluate(r)
    ports = [{"regla": rid, **portfolio(r[(r.rule == rid) & (pd.to_datetime(r.entry_ms, unit="ms").dt.year == 2026)])}
             for rid in RULES]
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    out = ROOT / "reports" / f"extremes_study_{today}.md"
    L = [f"# Funding extremo — event study y reglas — {today}", "",
         f"Pre-registro: `reports/prereg_extremes_20261213.md`. Eventos: días con funding ≥ {TH} %/día, "
         f"{e.symbol.nunique()} perps, {len(e)} días-símbolo (2024 → {LAST_MONTH}). Velas 1h del perp; costo "
         f"{FEE} % por lado; el long paga el funding.", "",
         "## 1. Event study (mediana, % desde la apertura del día siguiente)", md(stud.round(2)), "",
         "## 2. Día 1 por subida previa de 7 d (cuartiles)", md(pre_t.round(2)), "",
         "## 3. Reglas (train 2024–2025, test 2026)", md(ver.round(2)), "",
         "## 4. Cartera 2026 (1 % del capital por evento, máx. 10)", md(pd.DataFrame(ports).round(2)), ""]
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {out}")
    print(stud.round(2).to_string(index=False))
    print(ver.round(2).to_string(index=False))
    print(pd.DataFrame(ports).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
