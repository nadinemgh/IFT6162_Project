import { peakBlocks } from "./peak-blocks.js";
import { dateLabel, fillTable } from "./peak-chart-data.js";
import { settingsFor } from "./inflow-match.js";

const signed = new Intl.NumberFormat("en-CA", { signDisplay: "exceptZero" });
const flow = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 1 });

/** Plot the selected run's inflow at each quarter-month. */
function inflowChart(canvas, Chart) {
  return new Chart(canvas, {
    type: "bar", data: { labels: [], datasets: [] },
    options: {
      animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 6, maxRotation: 0 } },
        y: { title: { display: true, text: "m³/s" }, ticks: { maxTicksLimit: 5 } }
      },
      plugins: {
        title: { display: false }, datalabels: { display: false },
        legend: { display: true, position: "bottom", onClick: null, labels: { boxWidth: 12 } }
      }
    }
  });
}

/** Connect four editable intervals to their twelve quarter-month inputs and accessible table. */
export function peakInput(fieldset, Chart, theme, onChange) {
  const river = fieldset.dataset.peakEditor;
  const isOttawa = river === "ottawa";
  const details = fieldset.querySelector(".inflow-history");
  const tablePanel = details.querySelector("details");
  let blocks, chart, data, values, active = 0;

  function readout() {
    const start = active * data.quarters_per_input;
    const end = start + data.quarters_per_input;
    const change = values[start];
    fieldset.querySelector("output").textContent = dateLabel(data.quarters[start]) + " to " +
      dateLabel(data.quarters[end - 1]) + " · " +
      (change ? signed.format(change) + " m³/s" : "no change");
    if (isOttawa) {
      const base = data.reference_inflows[data.year].ottawa_m3_s.slice(start, end);
      fieldset.querySelector("[data-peak-flow]").textContent = "Quarter-month inflows · " +
        base.map(v => flow.format(v + change)).join(" / ") + " m³/s";
    }
  }

  function drawHistory() {
    if (!details.open || !values) return;
    chart ??= inflowChart(details.querySelector("canvas"), Chart);
    const labels = data.quarters.map(dateLabel);
    const base = isOttawa ? data.reference_inflows[data.year].ottawa_m3_s : labels.map(() => 0);
    const datasets = [{
      label: isOttawa ? "Reservoir inflow" : "Supply change",
      data: values.map((v, i) => base[i] + v), backgroundColor: theme("spring"), borderColor: theme("water"),
      borderWidth: 1, maxBarThickness: 30, order: 2
    }];
    if (isOttawa) {
      for (const [year, inputs] of Object.entries(data.reference_inflows)) {
        datasets.push({ type: "line", label: year + " reference", data: inputs.ottawa_m3_s,
          pointRadius: 0, borderWidth: 1.5, borderColor: theme("map-line"), borderDash: year === "2017" ? [7, 3] : [2, 4] });
      }
    }
    chart.data = { labels, datasets };
    const levels = data.heights_m3_s[river];
    const refs = isOttawa ? Object.values(data.reference_inflows).flatMap(r => r.ottawa_m3_s) : [0];
    chart.options.scales.y.suggestedMin = Math.min(...refs) + levels[0];
    chart.options.scales.y.suggestedMax = Math.max(...refs) + levels.at(-1);
    chart.update("none");
    if (tablePanel.open) fillTable(tablePanel.querySelector("table"), labels, datasets, 1,
      (isOttawa ? "Synthetic Ottawa inflow" : "Lake Ontario supply change") + " (m³/s)");
  }

  details.addEventListener("toggle", drawHistory);
  tablePanel.addEventListener("toggle", drawHistory);
  return function show(yearData, id) {
    data = yearData;
    const profiles = data.profiles[river];
    const profile = profiles[id];
    values = profile.spring_changes_m3_s;
    if (!blocks) {
      blocks = peakBlocks(fieldset.querySelector("[data-blocks]"), data.quarters, data.quarters_per_input,
        data.heights_m3_s[river], settings => onChange(river, settings), i => { active = i; readout(); });
    }
    blocks(settingsFor(profile, data.quarters_per_input));
    readout();
    drawHistory();
  };
}
