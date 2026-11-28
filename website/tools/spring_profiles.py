"""Enumerate every four-interval inflow profile for the spring experiment."""

from itertools import product

QUARTERS = tuple(range(13, 25))
QUARTERS_PER_INPUT = 3
STEPS_M3_S = {"lake_ontario": 500, "ottawa": 200}
LEVELS = {river: [-step, 0, step] for river, step in STEPS_M3_S.items()}


def profiles(river):
    """List the 81 curves with the reference first and hold each choice for three decisions."""
    step = STEPS_M3_S[river]
    return [
        {"spring_changes_m3_s": [value for value in settings for _ in range(QUARTERS_PER_INPUT)]}
        for settings in product((0, -step, step), repeat=len(QUARTERS) // QUARTERS_PER_INPUT)
    ]


def annual_change(profile):
    """Apply the four spring settings to the full-year reference forcing."""
    return [0] * 12 + profile["spring_changes_m3_s"] + [0] * 24
