import assert from "node:assert/strict";
import test from "node:test";
import { responseDatasets } from "../assets/js/peak-results.js";

const theme = name => name;
const labels = ["Plan 2014 baseline", "Forecast-based MPC", "Stackelberg MPC", "PPO"];

test("each policy keeps its own curve for matching and differing releases", () => {
  const data = { limits: {}, traces: [[6, 7, 8], [6, 8, 9], [7, 8, 9]].map(values => ({
    lake_ontario_release_m3_s: values, lake_st_louis_flow_m3_s: values
  })) };
  for (const stackelberg of [1, 2]) {
    const scenario = { spring_steps: 2, policies: { plan2014: 0, ordinary: 1, anticipating: stackelberg, ppo: 2 } };
    for (const field of ["lake_ontario_release_m3_s", "lake_st_louis_flow_m3_s"]) {
      const lines = responseDatasets(data, scenario, field, theme);
      assert.deepEqual(lines.map(line => line.label), labels);
      assert.deepEqual(lines.map(line => line.data), [0, 1, stackelberg, 2].map(id => data.traces[id][field].slice(0, 2)));
      assert.notEqual(lines[1].borderColor, lines[2].borderColor);
      assert.notDeepEqual(lines[1].borderDash, lines[2].borderDash);
    }
  }
});

test("the Pointe-Claire reference follows the active targets without merging policies", () => {
  const data = { limits: {}, traces: [22.10, 22.33].map(target => ({
    lake_st_louis_level_m: [22.0, 22.2], lake_st_louis_limit_m: [22.10, target]
  })) };
  const policies = { plan2014: 0, ordinary: 0, anticipating: 0, ppo: 0 };
  const scenario = { spring_steps: 2, policies };
  const lines = () => responseDatasets(data, scenario, "lake_st_louis_level_m", theme);
  assert.deepEqual(lines().filter(line => line.reference).map(line => line.data), [[22.10, 22.10]]);
  policies.anticipating = 1;
  assert.deepEqual(lines().filter(line => !line.reference).map(line => line.label), labels);
  assert.deepEqual(lines().filter(line => line.reference).map(line => line.data), [[22.10, 22.10], [22.10, 22.33]]);
});
