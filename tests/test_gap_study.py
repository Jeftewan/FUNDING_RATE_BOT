import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gap_study as G  # noqa: E402


@pytest.mark.parametrize("pct,reason,kind", [
    (-0.3, "auto", "normal"), (-2.5, "auto", "cola"), (-0.5, "protection_sl", "cola"),
    (-0.1, "external", "cola"), (34.8, "auto", "suerte"),
])
def test_classify(pct, reason, kind):
    assert G.classify(pct, reason) == kind


def test_per_month_y_cascada_cierran():
    df = pd.DataFrame({"cap": [1000.0, 2000.0], "days": [10.0, 5.0],
                       "funding": [6.0, 4.0], "price": [-2.0, -1.0], "fees_neg": [-0.5, -0.5]})
    df["net"] = df.funding + df.price + df.fees_neg
    m = G.per_month(df, ["funding", "price", "fees_neg", "net"])
    # Σ capital × días = 20,000 → funding 10 USD = 1.5 %/mes
    assert m["funding"] == pytest.approx(10 / 20_000 * 30 * 100)
    assert m["funding"] + m["price"] + m["fees_neg"] == pytest.approx(m["net"])
