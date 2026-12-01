"""Regression checks for the historical Carillon forcing and independent flood weights."""

import numpy as np
import pandas as pd

from reservoir_control.systems.loslr.coupled import load_protocol, operating_cost
from reservoir_control.systems.ottawa.carillon import carillon_forcing


def test_carillon_forecast_uses_only_earlier_calendar_years():
    """Current and future observations change execution alone, including across month boundaries."""
    record = pd.DataFrame(np.arange(7 * 12).reshape(7, 12) + 1000.0, index=range(2000, 2007))
    realized, normal, issued = carillon_forcing(record, 2005, 5)
    changed = record.copy()
    changed.loc[2005:] += 4000
    new_realized, new_normal, new_issued = carillon_forcing(changed, 2005, 5)
    np.testing.assert_allclose(new_realized - realized, 4000)
    np.testing.assert_array_equal(new_normal, normal)
    np.testing.assert_array_equal(new_issued, issued)
    np.testing.assert_allclose(issued[3, :2], record.iloc[:5, :2].mean())
    np.testing.assert_array_equal(realized[:4], [record.iloc[5, 0]] * 4)
    assert np.isnan(issued[47, 1:]).all()


def test_changing_pointe_claire_weight_leaves_lake_ontario_penalty_alone():
    """Changing the downstream weight changes precisely the downstream squared excess."""
    costs = load_protocol()
    original, _ = operating_cost(75.6, 75.7, 22.58, 6000, 6000, costs)
    revised, _ = operating_cost(
        75.6, 75.7, 22.58, 6000, 6000, {**costs, "pointe_claire_flood_weight": 4}
    )
    np.testing.assert_allclose([original, revised], [0.05, 0.08])
