"""Read the Board's monthly Carillon discharges for the aggregate Ottawa replay."""

import os
import re
from calendar import month_abbr
from html import unescape
from pathlib import Path

import numpy as np
import pandas as pd

BOARD_RECORD = "https://www.ottawariver.ca/information/historical-data-summaries-water-levels-and-flows/ottawa-river-at-carillon/"


def monthly_record(path=None):
    """Read complete monthly means and check their range against the Board's annual extremes."""
    path = path or os.environ.get("CARILLON_MONTHLY_HTML")
    if not path:
        raise ValueError(f"Set CARILLON_MONTHLY_HTML to a local copy of {BOARD_RECORD}")
    html = Path(path).read_text(encoding="utf-8")
    columns = list(month_abbr)[1:]
    record = {}
    header = False
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", html, re.I | re.S):
        cells = [
            unescape(re.sub(r"<[^>]+>", "", value)).strip()
            for value in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.I | re.S)
        ]
        if cells[0:13] == ["Year", *columns]:
            header = True
        if not header or len(cells) != 16 or not cells[0].isdigit():
            continue
        year = int(cells[0])
        monthly = np.array([float(flow.replace(",", "")) for flow in cells[1:13]])
        if year in record or not np.all(
            (float(cells[15]) <= monthly) & (monthly <= float(cells[14]))
        ):
            raise ValueError(f"Invalid Carillon discharge row for {year}")
        record[year] = monthly
    table = pd.DataFrame.from_dict(record, columns=columns, orient="index").sort_index()
    if table.empty or not np.all(np.diff(table.index) == 1):
        raise ValueError("The Carillon archive must contain consecutive, complete years")
    return table


def carillon_forcing(record, year, minimum_history):
    """Return realized flow, prior-year monthly normals and their issued forecast leads."""
    history = record.loc[record.index < year]
    if year not in record.index or len(history) < minimum_history:
        raise ValueError(f"Insufficient prior Carillon observations for {year}")
    realized = np.repeat(record.loc[year].to_numpy(), 4)
    normal = np.repeat(history.mean().to_numpy(), 4)
    bank = np.full((48, 12), np.nan)
    for step in range(48):
        leads = normal[step : step + 12]
        bank[step, : len(leads)] = leads
    return realized, normal, bank
