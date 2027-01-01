"""Semilla de liquidez diaria para el primer arranque: las últimas lecturas del estudio (`cache/yield/liq`).

  python scripts/yield_seed.py      → yieldfarm/seed_depth.json
"""
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SRC, N, DAY = ROOT / "cache" / "yield", 18, 86400


def main():
    meta = json.loads((SRC / "pools.json").read_text())
    last = meta["asof"] // DAY * DAY - DAY
    days = [last - k * DAY for k in range(N)][::-1]
    out = {}
    for p in meta["pools"]:
        f = SRC / "liq" / f"{p['id']}.json"
        if p["kind"] != "tradfi" or not f.exists():
            continue
        liq = {int(k): v for k, v in json.loads(f.read_text()).items()}
        row = []
        for d in days:
            e = liq.get(d)
            fee = [z[3] for z in e or [] if z[3]]
            row.append(None if e is None else [round(float(np.median([z[1] for z in e]))) if e else None, round(float(np.median(fee)), 7) if fee else None])
        if any(row):
            out[p["id"]] = row
    (ROOT / "yieldfarm" / "seed_depth.json").write_text(json.dumps({"days": days, "pools": out}, separators=(",", ":")))
    print(len(out), "pools", days[0], days[-1], (ROOT / "yieldfarm" / "seed_depth.json").stat().st_size, "bytes")


if __name__ == "__main__":
    main()
