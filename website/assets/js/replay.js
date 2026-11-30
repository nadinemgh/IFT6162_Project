import { renderChart, scaleFor } from "./charts.js";
import { playback } from "./playback.js";
import { policyNames } from "./policy-names.js";

const replay = document.querySelector("#replay");
const controls = [...document.querySelectorAll("[data-replay-controls]")];
const timelines = [...document.querySelectorAll('[data-replay-controls="reference"] .timeline')];
const charts = [...document.querySelectorAll(".chart[data-field]")];
let year = "2017";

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
    const policies = data.years[year].policies;
    const baseline = policies.plan2014;
    charts.forEach((figure, i) => {
      const policy = figure.dataset.policy ?? "plan2014";
      renderChart(figure, scales[i], data, baseline, policies[policy], policyNames[policy], shown);
    });
  }
  const clock = playback(timelines, updateQuarter);

  /** Carry a changed case to every section without losing the selected quarter-month. */
  function updateCase() {
    for (const form of controls) {
      form.elements.year.value = year;
    }
    for (const spring of document.querySelectorAll("[data-flood-year]")) {
      spring.hidden = spring.dataset.floodYear !== year;
    }
    document.dispatchEvent(new CustomEvent("replay-case-change", { detail: { year } }));
    clock.setCase(year, 48);
  }

  for (const form of controls) {
    for (const radio of form.querySelectorAll("input[type=radio]")) {
      radio.addEventListener("change", () => {
        year = form.elements.year.value;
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
