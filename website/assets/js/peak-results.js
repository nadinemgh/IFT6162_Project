import { dateLabel, fillTable } from "./peak-chart-data.js";

export const views = {
  levels: ["lake_ontario_level_m", "lake_st_louis_level_m"],
  releases: ["lake_ontario_release_m3_s", "ottawa_release_m3_s"],
  flow: ["lake_st_louis_flow_m3_s"],
  storage: ["ottawa_storage_million_m3"]
};
const metrics = {
  lake_ontario_level_m: {
    name: "Lake Ontario shoreline", unit: "m, IGLD 1985", digits: 3, kind: "target",
    guides: { shoreline_threshold_m: "Flood threshold" },
    note: "Water above the dashed shoreline threshold adds to the flood cost."
  },
  lake_st_louis_level_m: {
    name: "Lake St. Louis at Pointe-Claire", unit: "m, IGLD 1985", digits: 2, kind: "target",
    guides: { lake_st_louis_limit_m: "Stage target" },
    note: "Flood exposure is measured above the dashed stage target. The hard downstream limit applies to combined flow."
  },
  lake_ontario_release_m3_s: {
    name: "Lake Ontario dam release", unit: "m³/s", digits: 1, stepped: true,
    guides: { lake_ontario_allowance_m3_s: "Downstream allowance" },
    note: "The dotted line is the flow available to Lake Ontario under the selected plan’s hard downstream cap, after Ottawa arrivals and other inflows. Native dam rules also apply."
  },
  ottawa_release_m3_s: {
    name: "Ottawa reservoir release", unit: "m³/s", digits: 1, stepped: true,
    guides: { ottawa_outlet_min_m3_s: "Outlet minimum", ottawa_outlet_max_m3_s: "Outlet maximum" },
    note: "The dotted lines mark the hard minimum and maximum release through the Ottawa outlet."
  },
  lake_st_louis_flow_m3_s: {
    name: "Combined flow at Lake St. Louis", unit: "m³/s", digits: 1, stepped: true,
    guides: { combined_ceiling_m3_s: "Hard flow ceiling" },
    note: "The dotted ceiling is the tighter of the system capacity and the selected plan’s forecast flow cap. It can change each quarter-month."
  },
  ottawa_storage_million_m3: {
    name: "Ottawa reservoir storage", unit: "million m³", digits: 1,
    guides: { ottawa_storage_min_million_m3: "Storage minimum", ottawa_storage_max_million_m3: "Storage maximum" },
    note: "The dotted lines mark the hard bounds on water stored in the synthetic reservoir."
  }
};
const policies = {
  plan2014: ["Filtered Plan 2014", "baseline", [7, 4]],
  ordinary: ["Forecast-based MPC", "controller", []],
  anticipating: ["Stackelberg MPC", "focus", [3, 3]]
};

/** Match the legend swatches to the solid, dashed and dotted lines on the plot. */
function lineLegend(chart) {
  return chart.data.datasets.map((line, index) => ({
    text: line.label, datasetIndex: index, pointStyle: "line",
    strokeStyle: line.borderColor, lineWidth: line.borderWidth,
    lineDash: line.borderDash, lineCap: line.borderCapStyle
  }));
}

/** Label coincident displayed traces as one line so every policy remains identifiable. */
function groupedLines(series, theme, guideLabel, kind) {
  const groups = new Map();
  for (const [policy, values] of Object.entries(series)) {
    const key = JSON.stringify(values);
    if (!groups.has(key)) groups.set(key, { values, members: [] });
    groups.get(key).members.push(policy);
  }
  return [...groups.values()].map(({ values, members }) => {
    const [name, color, dash] = policies[members[0]];
    let label = name;
    if (members.length === 3) label = "All three policies";
    else if (members.length === 2) label = members.includes("plan2014") ? members.map(m => policies[m][0]).join(" + ") : "Both MPCs";
    if (guideLabel) label = groups.size === 1 ? guideLabel : guideLabel + " · " + label;
    const target = kind === "target";
    const stroke = theme(guideLabel ? (target ? "limit" : "hard-limit") : color);
    const mark = guideLabel && groups.size > 1 && members.includes("plan2014");
    return {
      label, data: values, borderColor: stroke, backgroundColor: stroke,
      borderDash: guideLabel ? (target ? [7, 4] : [1, 5]) : dash,
      borderWidth: guideLabel ? 2 : 2.5, borderCapStyle: "round",
      pointRadius: mark ? values.map((_, i) => i % 4 === 0 ? 2.5 : 0) : 0,
      pointStyle: "rectRot", pointHitRadius: 8, stepped: Boolean(guideLabel), order: guideLabel ? -1 : 0
    };
  });
}

/** Hold each axis fixed across peak choices in the selected year and time window. */
export function resultScales(data) {
  const scales = {};
  for (const [field, metric] of Object.entries(metrics)) {
    let low = Infinity, high = -Infinity;
    for (const key of [field, ...Object.keys(metric.guides)]) {
      if (Object.hasOwn(data.limits, key)) {
        low = Math.min(low, data.limits[key]);
        high = Math.max(high, data.limits[key]);
      } else {
        for (const trace of data.traces) {
          const values = trace[key];
          low = Math.min(low, ...values);
          high = Math.max(high, ...values);
        }
      }
    }
    scales[field] = [low, high];
  }
  return scales;
}

/** Draw the active metric and fill its numeric table when the reader opens it. */
export function peakResult(figure, Chart, theme) {
  const canvas = figure.querySelector("canvas");
  const details = figure.querySelector("details");
  let chart, tableData;
  function updateTable() {
    if (details.open && tableData) fillTable(figure.querySelector("table"), ...tableData);
  }
  details.addEventListener("toggle", updateTable);
  return function draw(data, scenario, field, scale) {
    figure.hidden = !field;
    if (!field) return;
    const { name, unit, digits, stepped, guides, kind, note } = metrics[field];
    const labels = data.quarters.slice(0, scenario.spring_steps).map(dateLabel);
    const title = name + " (" + unit + ")";
    function series(key) {
      return Object.fromEntries(Object.entries(scenario.policies).map(([policy, id]) => [
        policy, Object.hasOwn(data.limits, key) ? labels.map(() => data.limits[key]) : data.traces[id][key].slice(0, scenario.spring_steps)
      ]));
    }
    const datasets = groupedLines(series(field), theme);
    for (const line of datasets) line.stepped = Boolean(stepped);
    for (const [key, label] of Object.entries(guides)) {
      datasets.push(...groupedLines(series(key), theme, label, kind));
    }
    figure.querySelector("figcaption").textContent = name;
    const caption = figure.querySelector(".peak-guide");
    caption.dataset.kind = kind || "hard";
    caption.textContent = note;
    canvas.setAttribute("aria-label", title + ". " + note + " Chart values follow.");
    tableData = [labels, datasets, digits, title];
    updateTable();
    if (!chart) {
      chart = new Chart(canvas, { type: "line", data: { labels: [], datasets: [] }, options: {
        maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
        scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 6, maxRotation: 0 } },
          y: { title: { display: true }, grace: "3%", ticks: { maxTicksLimit: 5 } } },
        plugins: { title: { display: false }, datalabels: { display: false },
          tooltip: { itemSort: (a, b) => a.datasetIndex - b.datasetIndex },
          legend: { display: true, position: "bottom", onClick: null,
            labels: { usePointStyle: true, pointStyleWidth: 22, generateLabels: lineLegend } } }
      } });
    }
    chart.data = { labels, datasets };
    Object.assign(chart.options.scales.y, { suggestedMin: scale[0], suggestedMax: scale[1] });
    chart.options.scales.y.title.text = unit;
    chart.update("none");
  };
}
