"""Define the quarter-month drawings for the precomputed spring experiment."""

QUARTERS = tuple(range(13, 25))
STEP_M3_S = {"lake_ontario": 250, "ottawa": 100}
LEVELS = {river: [k * step for k in range(-4, 5)] for river, step in STEP_M3_S.items()}
MONTHS = ("April", "May", "June")

# Each entry is a change from that quarter's reference, in units of one editor block.
SHAPES = {
    "Gradual rise": (-4, -4, -3, -2, -2, -1, 0, 1, 2, 2, 3, 4),
    "Gradual fall": (4, 4, 3, 2, 2, 1, 0, -1, -2, -2, -3, -4),
    "Rising from the reference": (0, 0, 0, 1, 1, 2, 2, 3, 3, 3, 4, 4),
    "Receding toward the reference": (4, 4, 3, 3, 3, 2, 2, 1, 1, 0, 0, 0),
    "Two spring crests": (0, 2, 4, 2, 0, -1, 0, 1, 3, 4, 2, 0),
    "Mid-spring trough": (0, 0, -1, -2, -3, -4, -4, -3, -2, -1, 0, 0),
    "Sustained high inflow": (2,) * 12,
    "Sustained low inflow": (-2,) * 12,
}


def profiles(river):
    """List shared presets, then every single-quarter edit against the other river's reference."""
    step = STEP_M3_S[river]
    presets = {"Reference inflow": [0] * 12}
    for month, center in zip(MONTHS, (2, 6, 10), strict=True):
        for height in (-4, -2, 2, 4):
            values = [0] * 12
            values[center - 1 : center + 2] = [height // 2, height, height // 2]
            presets[f"{month} pulse ({height * step:+,} m³/s)"] = values
    presets.update(SHAPES)
    result = [
        {"name": name, "spring_changes_m3_s": [level * step for level in levels]}
        for name, levels in presets.items()
    ]
    for i in range(12):
        for height in LEVELS[river]:
            if height:
                values = [0] * 12
                values[i] = height
                result.append({"spring_changes_m3_s": values})
    return result


def ottawa_ids(lake_profile_id, lake_profiles, ottawa_profiles):
    """Pair every preset with every preset and each isolated edit with the reference."""
    if lake_profile_id == 0:
        return range(len(ottawa_profiles))
    if "name" in lake_profiles[lake_profile_id]:
        return [i for i, p in enumerate(ottawa_profiles) if "name" in p]
    return [0]


def annual_change(profile):
    """Embed the exact twelve spring adjustments in the 48-step model year."""
    return [0] * 12 + profile["spring_changes_m3_s"] + [0] * 24
