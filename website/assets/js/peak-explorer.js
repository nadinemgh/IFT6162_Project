import { peakInput } from "./peak-input.js";
import { dateLabel } from "./peak-chart-data.js";
import { peakResult, resultScales, views } from "./peak-results.js";
import { savedRuns } from "./inflow-match.js";

const policyNames = { plan2014: "Filtered Plan 2014", ordinary: "Forecast-based MPC", anticipating: "Stackelberg MPC" };

/** Read either a static gzip asset or its transparently HTTP-decoded JSON response. */
async function fetchSpring(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Inflow data returned " + response.status);
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (bytes[0] === 0x1f && bytes[1] === 0x8b) {
    const decoded = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    return new Response(decoded).json();
  }
  return JSON.parse(new TextDecoder().decode(bytes));
}

/** Describe the recorded stop separately from the last valid state on the charts. */
function stoppedRuns(data, scenario) {
  const groups = new Map();
  for (const [policy, id] of Object.entries(scenario.policies)) {
    const trace = data.traces[id];
    if (!trace.stop) continue;
    const reason = trace.status === "realized_storage_violation"
      ? " when realized Ottawa storage crossed its " + trace.stop.side + " bound"
      : " (" + trace.status.replaceAll("_", " ") + ")";
    const text = " stopped in " + dateLabel(trace.stop.quarter) + reason + ".";
    if (!groups.has(text)) groups.set(text, []);
    groups.get(text).push(policyNames[policy]);
  }
  return [...groups].map(([text, names]) => (names.length === 3 ? "All three policies" : names.join(" and ")) + text).join(" ");
}

/** Use the same saved run for both displayed inputs and all three policy traces. */
export function startPeakExplorer(Chart, theme) {
  const section = document.querySelector("#spring-inflows");
  const status = section.querySelector("[data-peak-loading]");
  const body = section.querySelector("[data-peak-body]");
  const retry = section.querySelector("[data-peak-retry]");
  const outcome = section.querySelector("[data-outcome]");
  const rivers = ["lake_ontario", "ottawa"];
  const cache = new Map();
  const painted = { lake_ontario: new Map(), ottawa: new Map() };
  let editors, plots, data, scales, runs, scenario, previousView, active = false, wantedYear;

  function selectPair(lake, ottawa) {
    const selected = runs.get(lake, ottawa);
    if (!selected) return;
    scenario = selected;
    rivers.forEach((river, i) => {
      editors[i](data, scenario.profile_ids[i], runs.choices(i, scenario.profile_ids[1 - i]), painted[river]);
    });
    renderResponse();
  }

  function selectRiver(river, id, quarter, height) {
    if (painted[river].get(quarter) === height) return;
    painted[river].set(quarter, height);
    const [lake, ottawa] = scenario.profile_ids;
    if (river === "lake_ontario") selectPair(id, ottawa);
    else selectPair(lake, id);
  }

  /** Compare only jointly executed dates and redraw charts when their saved run or view changes. */
  function renderResponse() {
    if (!data || !scenario) return;
    if (previousView?.scenario === scenario && previousView.outcome === outcome.value) return;
    previousView = { scenario, outcome: outcome.value };
    const count = scenario.spring_steps;
    const fields = views[outcome.value];
    plots.forEach((draw, i) => draw(data, scenario, fields[i], scales[fields[i]]));
    const same = scenario.equal_releases;
    let finding = "The two MPCs chose the same Lake Ontario release on " + same + " of " + count + " displayed decision dates.";
    if (count) {
      const peak = s => Math.max(...data.traces[s.policies.ordinary].lake_ontario_level_m.slice(0, count)).toFixed(3);
      finding += " Forecast-based MPC reached " + peak(scenario) + " m on Lake Ontario. The unedited reference reached " + peak(data.scenarios[0]) + " m over the same dates.";
    }
    if (count < data.quarters.length) {
      finding += count ? " The last common valid step was " + dateLabel(data.quarters[count - 1]) + "." : " The policies had no shared spring decision.";
      finding += " " + stoppedRuns(data, scenario);
    }
    section.querySelector("[data-peak-finding]").textContent = finding;
  }

  /** Ignore a superseded fetch when a reader switches years before it finishes. */
  async function loadYear(year) {
    if (!active || wantedYear === year) return;
    wantedYear = year;
    data = null;
    body.hidden = true;
    status.hidden = false;
    retry.hidden = true;
    status.textContent = "Loading the " + year + " simulations…";
    try {
      if (!cache.has(year)) {
        cache.set(year, fetchSpring(section.dataset["year" + year]));
      }
      const loaded = await cache.get(year);
      if (wantedYear !== year) return;
      if (loaded.schema !== 3 || String(loaded.year) !== year) throw new Error("Unexpected inflow data");
      data = loaded;
      runs = savedRuns(data);
      scales = resultScales(data);
      body.hidden = false;
      status.hidden = true;
      if (!editors) {
        editors = [...section.querySelectorAll("[data-peak-editor]")].map(el => peakInput(el, Chart, theme, selectRiver));
        plots = [...section.querySelectorAll(".peak-result")].map(el => peakResult(el, Chart, theme));
      }
      const [lake, ottawa] = scenario?.profile_ids ?? [0, 0];
      if (!runs.get(lake, ottawa)) throw new Error("The selected input pair is missing from this spring");
      selectPair(lake, ottawa);
    } catch (error) {
      cache.delete(year);
      if (wantedYear !== year) return;
      wantedYear = undefined;
      body.hidden = true;
      status.hidden = false;
      retry.hidden = false;
      status.textContent = "The simulations could not be loaded.";
      console.error(error);
    }
  }

  const yearControl = section.querySelector("[data-replay-controls]");
  yearControl.addEventListener("change", () => loadYear(yearControl.elements.year.value));
  document.addEventListener("flood-year-change", event => loadYear(event.detail));
  section.querySelector("[data-peak-reset]").addEventListener("click", () => {
    for (const river of rivers) painted[river].clear();
    selectPair(0, 0);
  });
  retry.addEventListener("click", () => loadYear(yearControl.elements.year.value));
  outcome.addEventListener("change", renderResponse);
  function activate() {
    active = true;
    loadYear(yearControl.elements.year.value);
  }
  if (location.hash === "#spring-inflows" || !("IntersectionObserver" in window)) {
    activate();
  } else {
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        observer.disconnect();
        activate();
      }
    }, { rootMargin: "400px" });
    observer.observe(section);
  }
}
