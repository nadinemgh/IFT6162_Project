import { renderChart, scaleFor } from "./charts.js";
import { playback } from "./playback.js";
import { policyNames } from "./policy-names.js";

const replay = document.querySelector("#replay");
const controls = [...document.querySelectorAll("[data-replay-controls]")];
const timelines = [...document.querySelectorAll('[data-replay-controls="reference"] .timeline')];
const charts = [...document.querySelectorAll(".chart[data-field]")];
const state = { year: "2017", policy: "ordinary" };

/** Keep the year and method paired with the same saved baseline throughout the page. */
function selection(data) {
  const { year, policy } = state;
  const { policies, design } = data.years[year];
  return { year, policies, design, baseline: policies.plan2014, chosen: policies[policy], name: policyNames[policy] };
}

/** Format displayed estimates at a stated precision without changing the stored values. */
function number(value, digits) {
  return value.toLocaleString("en-CA", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** Fill a table row, retaining the original units until the display conversion. */
function metricRow(body, title, values, digits, divisor = 1) {
  const row = body.insertRow();
  const heading = document.createElement("th");
  heading.scope = "row";
  heading.textContent = title;
  row.append(heading);
  for (const value of values) row.insertCell().textContent = number(value / divisor, digits);
}

/** Label a group of outcomes with its measurement window. */
function metricGroup(body, title) {
  body.replaceChildren();
  const heading = document.createElement("th");
  heading.colSpan = 3;
  heading.scope = "rowgroup";
  heading.textContent = title;
  body.insertRow().append(heading);
}

/** Compare both complete trajectories and describe the change in selected spring exposure. */
function updateResults({ year, design, policies, baseline, chosen, name }) {
  const changes = policies.ordinary.lake_ontario_release_m3_s.filter(
    (release, i) => release !== policies.anticipating.lake_ontario_release_m3_s[i]
  ).length;
  const overlap = changes === 0
    ? `Across the schedules tested, both MPCs chose the same Lake Ontario release in all ${policies.ordinary.lake_ontario_release_m3_s.length} quarter-months of ${year}.`
    : `The two MPCs chose different Lake Ontario releases in ${changes} quarter-months of ${year}.`;
  const pattern = { seasonal_wet: "seasonally wet", steady: "steady" }[design] ?? design;
  document.querySelector("#scenario-note").textContent =
    `${year} Lake Ontario conditions with a ${pattern} synthetic Ottawa inflow.`;
  const difference = chosen.spring.lake_ontario_exposure_m_qm - baseline.spring.lake_ontario_exposure_m_qm;
  const change = difference === 0 ? `matched the ${policyNames.plan2014} for spring Lake Ontario flood exposure` :
    `${difference < 0 ? "reduced" : "increased"} spring Lake Ontario flood exposure by ${number(Math.abs(difference), 3)} m·quarter-months relative to the ${policyNames.plan2014}`;
  const withinTarget = [baseline, chosen].every(p => p.spring.lake_st_louis_periods_above === 0);
  const downstream = withinTarget ? " Both stayed within the Pointe-Claire target throughout the spring." : "";
  document.querySelector("#finding").textContent = `${overlap} ${name} ${change}.${downstream}`;
  document.querySelector("#selected-name").textContent = name;
  document.querySelector("#metrics-caption").textContent = `Modeled outcomes in ${year}`;

  const spring = document.querySelector("#spring-metrics");
  metricGroup(spring, "April–June");
  for (const [key, title, digits, divisor] of [
    ["lake_ontario_peak_m", "Peak Lake Ontario level (m)", 3],
    ["lake_st_louis_peak_m", "Peak Pointe-Claire level (m)", 2],
    ["lake_ontario_exposure_m_qm", "Lake Ontario flood exposure (m·quarter-months)", 3],
    ["lake_st_louis_exposure_m_qm", "Pointe-Claire flood exposure (m·quarter-months)", 3],
    ["lake_ontario_periods_above", "Lake Ontario periods above the study level", 0],
    ["lake_st_louis_periods_above", "Pointe-Claire periods above the study level", 0],
    ["upstream_peak_buildings", "Peak affected buildings, upstream (estimated)", 0],
    ["downstream_peak_buildings", "Peak affected buildings, downstream (estimated)", 0],
    ["hydropower_value_usd", "Hydropower value (million USD)", 3, 1e6],
    ["boating_cost_usd", "Recreational boating cost (million USD)", 3, 1e6]
  ]) metricRow(spring, title, [baseline.spring[key], chosen.spring[key]], digits, divisor);

  const annual = document.querySelector("#annual-metrics");
  metricGroup(annual, "Full model year");
  for (const [key, title, digits, divisor] of [
    ["annual_cost", "Operating cost (objective units)", 3],
    ["annual_ottawa_end_storage_m3", "Ottawa year-end storage (billion m³)", 3, 1e9],
    ["annual_ottawa_service_shortfall_million_m3", "Ottawa service shortfall (million m³)", 1]
  ]) metricRow(annual, title, [baseline[key], chosen[key]], digits, divisor);
}

/** Expose the replay panels together, with a local message if loading fails. */
function showPanels(ready) {
  for (const panel of document.querySelectorAll("[data-replay-panel]")) panel.hidden = !ready;
  for (const status of document.querySelectorAll(".replay-status")) {
    status.hidden = ready;
    if (!ready) status.textContent = "The data could not be loaded. Reload this page to try again.";
  }
}

/** Bind the river and result controls to one matched pair of verified trajectories. */
async function startReplay() {
  const response = await fetch(replay.dataset.source);
  if (!response.ok) throw new Error(`Replay data returned ${response.status}`);
  const data = await response.json();
  const scales = charts.map(figure => scaleFor(data, figure.dataset.field));

  /** Draw both rivers through the same date. Before playback, show the January starting values. */
  function updateQuarter(shown) {
    const { baseline, policies } = selection(data);
    charts.forEach((figure, i) => {
      const policy = figure.dataset.policy ?? state.policy;
      renderChart(figure, scales[i], data, baseline, policies[policy], policyNames[policy], shown);
    });
  }
  const clock = playback(timelines, updateQuarter);

  /** Carry a changed case to every section without losing the selected quarter-month. */
  function updateCase() {
    for (const form of controls) {
      form.elements.year.value = state.year;
      if (form.elements.policy) form.elements.policy.value = state.policy;
    }
    for (const spring of document.querySelectorAll("[data-flood-year]")) {
      spring.hidden = spring.dataset.floodYear !== state.year;
    }
    const current = selection(data);
    document.dispatchEvent(new CustomEvent("replay-case-change", { detail: current }));
    updateResults(current);
    clock.setCase(state.year, 48);
  }

  for (const form of controls) {
    for (const radio of form.querySelectorAll("input[type=radio]")) {
      radio.addEventListener("change", () => {
        state.year = form.elements.year.value;
        state.policy = form.elements.policy?.value ?? state.policy;
        updateCase();
      });
    }
  }
  showPanels(true);
  updateCase();
  const observer = new ResizeObserver(clock.redraw);
  for (const figure of charts) observer.observe(figure.querySelector("svg"));
}

startReplay().catch(error => {
  showPanels(false);
  console.error(error);
});
