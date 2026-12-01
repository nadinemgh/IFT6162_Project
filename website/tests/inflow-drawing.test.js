import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { gunzipSync } from "node:zlib";
import { savedRuns, settingsFor } from "../assets/js/inflow-match.js";
import { strokePoints } from "../assets/js/peak-blocks.js";

test("a drag paints every crossed interval in either direction", () => {
  const start = { column: 0, row: 0 }, end = { column: 3, row: 2 };
  const expected = [start, { column: 1, row: 1 }, { column: 2, row: 1 }, end];
  assert.deepEqual(strokePoints(start, end), expected);
  assert.deepEqual(strokePoints(end, start), expected.toReversed());
  assert.deepEqual(strokePoints(end, end), [end]);
});

for (const year of [2017, 2019]) {
  test("every possible " + year + " drawing selects its own two inflows and checked policies", () => {
    const file = new URL("../static/experiments/peaks-" + year + ".json.gz", import.meta.url);
    const data = JSON.parse(gunzipSync(readFileSync(file)).toString("utf8"));
    assert.equal(data.schema, 5);
    assert.equal(data.ppo.seed, 123);
    assert.equal(data.ppo.training_decisions, 16384);
    assert.match(data.ppo.checkpoint_sha256, /^[a-f0-9]{64}$/);
    assert.equal(data.quarters_per_input, 3);
    assert.deepEqual(data.quarters, Array.from({ length: 12 }, (_, i) => 13 + i));
    assert.deepEqual(data.heights_m3_s, { lake_ontario: [-500, 0, 500], ottawa: [-200, 0, 200] });
    const runs = savedRuns(data);
    const ids = {};
    for (const river of ["lake_ontario", "ottawa"]) {
      const levels = data.heights_m3_s[river];
      ids[river] = [];
      for (const a of levels) for (const b of levels) for (const c of levels) for (const d of levels) {
        const settings = [a, b, c, d];
        const id = runs.profileId(river, settings);
        const profile = data.profiles[river][id];
        assert.deepEqual(settingsFor(profile, 3), settings);
        assert.deepEqual(profile.spring_changes_m3_s, settings.flatMap(v => [v, v, v]));
        ids[river].push(id);
      }
      assert.equal(new Set(ids[river]).size, 81);
      assert.equal(runs.profileId(river, [0, 0, 0, 0]), 0);
    }
    assert.equal(data.scenarios.length, 6561);
    for (const lake of ids.lake_ontario) for (const ottawa of ids.ottawa) {
      const run = runs.get(lake, ottawa);
      assert.deepEqual(run.profile_ids, [lake, ottawa]);
      assert.match(run.source_sha256, /^[a-f0-9]{64}$/);
      assert.match(run.ppo_source_sha256, /^[a-f0-9]{64}$/);
      assert.deepEqual(Object.keys(run.policies).sort(), ["anticipating", "ordinary", "plan2014", "ppo"]);
      const lengths = Object.values(run.policies).map(id => data.traces[id].lake_ontario_level_m.length);
      assert.equal(run.spring_steps, Math.min(...lengths));
      assert.ok(run.equal_releases <= run.spring_steps && run.spring_steps <= 12);
    }
  });
}
