"""Locate the team's model and the local inputs used for the historical comparison."""

import os
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[3]
REVISION = "d61fb105c25e6dffe446fc9c880104d847d5b0e1"
RUN = Path(os.environ["HISTORICAL_REPLAY_DIR"])
HISTORY = Path(os.environ.get("HISTORICAL_GAUGES_CSV", RUN / "observed_quarter_months.csv"))
CARILLON = Path(os.environ.get("CARILLON_MONTHLY_HTML", RUN / "board-monthly.html"))
ORIGINAL = Path(os.environ.get("HISTORICAL_REFERENCE_RUN", RUN))
