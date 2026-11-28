import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { strokePoints } from "../assets/js/peak-blocks.js";
import { savedRuns, quarterChoices } from "../assets/js/inflow-match.js";

test("an unavailable combination cannot select another run", () => {
  const scenarios = [[0, 0], [1, 0], [0, 1]].map(profile_ids => ({ profile_ids }));
  const runs = savedRuns({ scenarios });
  assert.equal(runs.get(1, 1), undefined);
  assert.deepEqual([...runs.choices(0, 1)], [0]);
  assert.deepEqual([...runs.choices(1, 1)], [0]);
});

test("a fast drag paints every crossed quarter and can run in either direction", () => {
  const start = { column: 1, row: 0 }, end = { column: 9, row: 8 };
  const expected = Array.from({ length: 9 }, (_, i) => ({ column: i + 1, row: i }));
  assert.deepEqual(strokePoints(start, end), expected);
  assert.deepEqual(strokePoints(end, start), expected.reverse());
});

for (const year of [2017, 2019]) {
  test("every " + year + " simulation can be drawn exactly from reset without a curve menu", () => {
    const file = new URL("../static/experiments/peaks-" + year + ".json.gz", import.meta.url);
    const data = JSON.parse(gunzipSync(readFileSync(file)).toString("utf8"));
    const runs = savedRuns(data);
    for (const run of data.scenarios) {
      assert.equal(runs.get(...run.profile_ids), run);
      for (const riverOrder of [[0, 1], [1, 0]]) {
        const ids = [0, 0];
        for (const i of riverOrder) {
          const profiles = data.profiles[["lake_ontario", "ottawa"][i]];
          const target = profiles[run.profile_ids[i]].spring_changes_m3_s;
          const painted = new Map();
          const selectable = runs.choices(i, ids[1 - i]);
          for (const [q, height] of target.entries()) {
            ids[i] = quarterChoices(profiles, selectable, ids[i], painted)[q].get(height);
            assert.ok(runs.get(...ids));
            painted.set(q, height);
            for (const [previous, value] of painted) {
              assert.equal(profiles[ids[i]].spring_changes_m3_s[previous], value);
            }
          }
        }
        assert.equal(runs.get(...ids), run);
      }
    }
  });
}
