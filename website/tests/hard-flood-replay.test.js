import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { visibleLevels } from "../assets/js/hard-flood-replay.js";

const file = new URL("../data/hard_flood.json", import.meta.url);
const { lake_ontario_limit_m: ceiling, years } = JSON.parse(readFileSync(file, "utf8"));

for (const [year, stop, crossing, boundLead] of [[2017, 13, 2, 2], [2019, 16, 3, 4]]) {
  test(`${year} ends both solid paths before the withheld release and reveals only the recorded forecast`, () => {
    const run = years[year];
    assert.equal(run.stop, stop);
    for (let q = 0; q <= stop; q++) {
      const executed = Math.min(q, stop - 1);
      for (const site of ["lake_ontario_m", "pointe_claire_m"]) {
        const frame = visibleLevels(run, site, q);
        for (const policy of ["ordinary", "anticipating"]) {
          assert.equal(frame[policy].length, executed);
          assert.deepEqual(frame[policy], run.policies[policy][site].slice(0, executed));
        }
        if (q < stop || site === "pointe_claire_m") assert.deepEqual(frame.forecast, []);
      }
    }
    const lake = visibleLevels(run, "lake_ontario_m", stop);
    assert.ok(lake.ordinary.at(-1) < ceiling);
    assert.deepEqual(lake.forecast.slice(0, stop - 2), Array(stop - 2).fill(null));
    assert.equal(lake.forecast[stop - 2], lake.ordinary.at(-1));
    assert.deepEqual(lake.forecast.slice(stop - 1), run.forecast.lake_ontario_m);
    assert.equal(run.forecast.lake_ontario_m.findIndex(level => level > ceiling) + 1, crossing);
    assert.equal(run.bound.lead, boundLead);
    const downstream = visibleLevels(run, "pointe_claire_m", stop);
    assert.deepEqual(downstream.target, [...run.policies.ordinary.target_m, run.stop_target_m]);
  });
}
