/** Look up an exact pair and the river curves that can be selected with its partner held fixed. */
export function savedRuns(data) {
  const pairs = new Map();
  const partners = [new Map(), new Map()];
  for (const run of data.scenarios) {
    const [lake, ottawa] = run.profile_ids;
    pairs.set(lake + "," + ottawa, run);
    for (const [map, fixed, selectable] of [[partners[0], ottawa, lake], [partners[1], lake, ottawa]]) {
      if (!map.has(fixed)) map.set(fixed, new Set());
      map.get(fixed).add(selectable);
    }
  }
  return {
    get: (lake, ottawa) => pairs.get(lake + "," + ottawa),
    choices: (riverIndex, partnerId) => partners[riverIndex].get(partnerId)
  };
}

/** Offer only recorded curves agreeing with the brush and every earlier painted quarter. */
export function quarterChoices(profiles, selectableIds, currentId, painted) {
  const current = profiles[currentId].spring_changes_m3_s;
  const choices = current.map(value => new Map([[value, currentId]]));
  for (const id of selectableIds) {
    if (id === currentId) continue;
    const values = profiles[id].spring_changes_m3_s;
    const conflicts = [...painted].filter(([q, v]) => values[q] !== v);
    if (conflicts.length > 1) continue;
    const singleEdit = values.filter((v, i) => v !== current[i]).length === 1;
    values.forEach((v, q) => {
      if (conflicts.length && conflicts[0][0] !== q) return;
      if (!choices[q].has(v) || (singleEdit && v !== current[q])) choices[q].set(v, id);
    });
  }
  return choices;
}
