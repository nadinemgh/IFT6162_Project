/** Read one adjustment for each interval from a quarter-month forcing curve. */
export function settingsFor(profile, quartersPerInput) {
  return profile.spring_changes_m3_s.filter((_, i) => i % quartersPerInput === 0);
}

/** Index the exact simulated profiles and check the whole Cartesian grid before enabling edits. */
export function savedRuns(data) {
  const ids = {};
  for (const river of ["lake_ontario", "ottawa"]) {
    const levels = data.heights_m3_s[river];
    const profiles = data.profiles[river];
    const lookup = new Map();
    for (const [id, profile] of profiles.entries()) {
      const settings = settingsFor(profile, data.quarters_per_input);
      const curve = profile.spring_changes_m3_s;
      if (curve.length !== data.quarters.length || curve.some((v, q) =>
        v !== settings[Math.floor(q / data.quarters_per_input)] || !levels.includes(v))) {
        throw new Error("Invalid inflow profile for " + river);
      }
      lookup.set(settings.join(","), id);
    }
    const complete = levels.length ** (data.quarters.length / data.quarters_per_input);
    if (lookup.size !== complete || profiles.length !== complete) throw new Error("Incomplete profiles for " + river);
    ids[river] = lookup;
  }
  const pairs = new Map();
  for (const run of data.scenarios) {
    const [lake, ottawa] = run.profile_ids;
    if (!data.profiles.lake_ontario[lake] || !data.profiles.ottawa[ottawa]) throw new Error("Unknown inflow profile");
    for (const policy of ["plan2014", "ordinary", "anticipating", "ppo"]) {
      if (!Number.isInteger(run.policies[policy]) || !data.traces[run.policies[policy]]) {
        throw new Error("Missing simulated trace for " + policy);
      }
    }
    pairs.set(lake + "," + ottawa, run);
  }
  if (pairs.size !== ids.lake_ontario.size * ids.ottawa.size || pairs.size !== data.scenarios.length) {
    throw new Error("Incomplete paired simulation grid");
  }
  return {
    get: (lake, ottawa) => pairs.get(lake + "," + ottawa),
    profileId: (river, settings) => ids[river].get(settings.join(","))
  };
}
