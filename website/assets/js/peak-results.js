import { dateLabel, fillTable } from "./peak-chart-data.js";
import { policyNames } from "./policy-names.js";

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
    note: "The dashed line marks the Pointe-Claire target. When the policies face different targets, the two lines show the lowest and highest."
  },
  lake_ontario_release_m3_s: {
    name: "Lake Ontario dam release", unit: "m³/s", digits: 1, stepped: true,
    note: ""
  },
  ottawa_release_m3_s: {
    name: "Ottawa reservoir release", unit: "m³/s", digits: 1, stepped: true, kind: "hard",
    guides: { ottawa_outlet_min_m3_s: "Outlet minimum", ottawa_outlet_max_m3_s: "Outlet maximum" },
    note: "The dotted lines mark the hard minimum and maximum release through the Ottawa outlet."
  },
  lake_st_louis_flow_m3_s: {
    name: "Combined flow at Lake St. Louis", unit: "m³/s", digits: 1, stepped: true,
    note: "Lake Ontario’s release, water arriving from Ottawa and background inflow meet at Lake St. Louis."
  },
  ottawa_storage_million_m3: {
    name: "Ottawa reservoir storage", unit: "million m³", digits: 1, kind: "hard",
    guides: { ottawa_storage_min_million_m3: "Storage minimum", ottawa_storage_max_million_m3: "Storage maximum" },
    note: "The dotted lines mark the hard bounds on water stored in the synthetic reservoir."
  }
};
const policyStyles = {
  plan2014: ["baseline", [7, 4], "rect"],
  ordinary: ["controller", [], "circle"],
  anticipating: ["stackelberg", [4, 4], "triangle"],
  ppo: ["ppo", [9, 3, 2, 3], "rectRot"]
};

/** Match the legend swatches to the solid, dashed and dotted lines on the plot. */
function lineLegend(chart) {
  return chart.data.datasets.map((line, index) => ({
    text: line.label, datasetIndex: index, pointStyle: "line",
    strokeStyle: line.borderColor, lineWidth: line.borderWidth,
    lineDash: line.borderDash, hidden: !chart.isDatasetVisible(index)
  })).filter(item => !chart.data.datasets[item.datasetIndex].reference);
}

/** Draw each policy from its own saved trace, with staggered markers where lines overlap. */
export function responseDatasets(data, scenario, field, theme) {
  const metric = metrics[field];
  const policies = Object.entries(policyNames);
  const steps = scenario.spring_steps;
  const lines = policies.map(([key, label], index) => {
    const values = data.traces[scenario.policies[key]][field].slice(0, steps);
    const [color, borderDash, pointStyle] = policyStyles[key];
    return {
      label, data: values, borderColor: theme(color), backgroundColor: theme(color),
      borderDash, pointStyle, borderWidth: 2.5, pointHitRadius: 8,
      pointRadius: values.map((_, i) => i % policies.length === index ? 3 : 0),
      stepped: Boolean(metric.stepped), order: key === "ordinary" ? 1 : 0
    };
  });
  const target = metric.kind === "target";
  const guide = {
    reference: true, stepped: true, pointRadius: 0, order: 2, borderWidth: 2,
    borderColor: theme(target ? "limit" : "hard-limit"), borderDash: target ? [7, 4] : [1, 5]
  };
  for (const [key, label] of Object.entries(metric.guides ?? {})) {
    if (Object.hasOwn(data.limits, key)) {
      lines.push({ ...guide, label, data: Array(steps).fill(data.limits[key]) });
    } else {
      const targets = policies.map(([policy]) => data.traces[scenario.policies[policy]][key]);
      const low = Array.from({ length: steps }, (_, i) => Math.min(...targets.map(t => t[i])));
      const high = low.map((_, i) => Math.max(...targets.map(t => t[i])));
      if (high.some((value, i) => value !== low[i])) {
        lines.push({ ...guide, label: "Lowest " + label.toLowerCase(), data: low },
          { ...guide, label: "Highest " + label.toLowerCase(), data: high });
      } else {
        lines.push({ ...guide, label, data: low });
      }
    }
  }
  return lines;
}

/** Hold each axis fixed across peak choices in the selected year and time window. */
export function resultScales(data) {
  const scales = {};
  for (const [field, metric] of Object.entries(metrics)) {
    let low = Infinity, high = -Infinity;
    for (const key of [field, ...Object.keys(metric.guides ?? {})]) {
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

/** Draw the active metric and keep its accessible table in sync with the chart. */
export function peakResult(figure, Chart, theme) {
  const canvas = figure.querySelector("canvas");
  const table = figure.querySelector("table");
  let chart;
  return function draw(data, scenario, field, scale) {
    figure.hidden = !field;
    if (!field) return;
    const { name, unit, digits, kind, note } = metrics[field];
    const labels = data.quarters.slice(0, scenario.spring_steps).map(dateLabel);
    const title = name + " (" + unit + ")";
    const datasets = responseDatasets(data, scenario, field, theme);
    figure.querySelector("figcaption").textContent = name;
    const caption = figure.querySelector(".peak-guide");
    caption.dataset.kind = kind || "";
    caption.hidden = !note;
    caption.textContent = note;
    canvas.setAttribute("aria-label", [title + ".", note, "Chart values follow."].filter(Boolean).join(" "));
    fillTable(table, labels, datasets, digits, title);
    if (!chart) {
      chart = new Chart(canvas, { type: "line", data: { labels: [], datasets: [] }, options: {
        maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
        scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 6, maxRotation: 0 } },
          y: { title: { display: true }, grace: "3%", ticks: { maxTicksLimit: 5 } } },
        plugins: { title: { display: false }, datalabels: { display: false },
          tooltip: { filter: item => !item.dataset.reference, itemSort: (a, b) => a.datasetIndex - b.datasetIndex },
          legend: { display: true, position: "bottom",
            labels: { usePointStyle: true, pointStyleWidth: 22, generateLabels: lineLegend } } }
      } });
    }
    chart.data = { labels, datasets };
    Object.assign(chart.options.scales.y, { suggestedMin: scale[0], suggestedMax: scale[1] });
    chart.options.scales.y.title.text = unit;
    chart.update("none");
  };
}
