import { policyNames } from "./policy-names.js";

const seriesNames = { ...policyNames, ppo: "PPO mean" };
const realSeriesNames = {
  lake_ontario_release_m3_s: "Real release",
  lake_ontario_level_m: "Real water level",
  lake_st_louis_level_m: "Real water level"
};

const svgNamespace = "http://www.w3.org/2000/svg";
const levelFields = new Set(["lake_ontario_level_m", "lake_st_louis_level_m"]);

/** Add an SVG element using the coordinates and accessible text for this figure. */
function draw(parent, tag, attributes, text = "") {
  const node = document.createElementNS(svgNamespace, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text) node.textContent = text;
  parent.append(node);
  return node;
}

/** Keep a site's vertical scale fixed across both years, all four policies and real operations. */
export function scaleFor(data, field) {
  const values = [];
  for (const year of Object.values(data.years)) {
    for (const policy of Object.values(year.policies)) {
      if (policy[field]) values.push(...policy[field]);
      if (field === "lake_st_louis_level_m") values.push(...policy.lake_st_louis_limit_m);
    }
  }
  if (field === "lake_ontario_level_m") values.push(data.lake_ontario_limit_m);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const power = 10 ** Math.floor(Math.log10(span / 4));
  const step = [1, 2, 2.5, 5, 10].find(value => value * power >= span / 4) * power;
  return {
    low: Math.floor((lo - span * .02) / step) * step,
    high: Math.ceil((hi + span * .02) / step) * step,
    step
  };
}

/** Connect measured quarter-month levels, or hold releases and limits over each step. */
function linePath(values, x, y, stepped = false) {
  let path = `M${x(0)} ${y(values[0])}`;
  for (let i = 1; i < values.length; i += 1) {
    path += stepped ? ` H${x(i)} V${y(values[i])}` : ` L${x(i)} ${y(values[i])}`;
  }
  return path;
}

/** Label the latest visible points and separate the names when curves coincide. */
function labelLines(svg, rows, endX, top, bottom) {
  const sorted = [...rows].sort((a, b) => a.y - b.y);
  let last = top - 10;
  for (const [i, row] of sorted.entries()) {
    const labelY = Math.min(bottom - 16 * (sorted.length - i - 1), Math.max(last + 16, row.y));
    last = labelY;
    draw(svg, "path", { d: `M${endX} ${row.y} l5 0 L${endX + 10} ${labelY}`, class: `leader ${row.style}` });
    draw(svg, "text", { x: endX + 13, y: labelY + 4, class: `trace-label ${row.style}-label` }, row.label);
  }
}

/** Draw year-round references and reveal the saved trajectories through the selected step. */
export function renderChart(figure, scale, data, policies, quartersShown) {
  const { field, unit } = figure.dataset;
  const svg = figure.querySelector("svg");
  const keys = ["plan2014", ...(figure.dataset.policy || "").split(" ").filter(Boolean), "observed"];
  const rows = keys.filter(key => policies[key][field]).map(key => ({
    values: policies[key][field], label: key === "observed" ? realSeriesNames[field] : seriesNames[key],
    style: key, target: policies[key].lake_st_louis_limit_m
  }));
  const isLevel = levelFields.has(field);
  const isStorage = field === "ottawa_storage_m3";
  const divisor = isStorage ? 1e9 : 1;
  const digits = isLevel || isStorage ? 2 : 0;
  const width = Math.max(240, Math.round(svg.getBoundingClientRect().width));
  const height = Math.max(150, Math.round(svg.getBoundingClientRect().height));
  const left = isLevel || isStorage ? 39 : 48;
  const labelWidth = width < 410 ? 130 : 138;
  const right = width - (rows.length > 1 ? labelWidth : 12);
  const top = 15;
  const bottom = height - 26;
  const count = rows[0].values.length;
  const quarter = Math.max(0, quartersShown - 1);
  const x = index => left + index * (right - left) / (count - 1);
  const y = value => bottom - (value - scale.low) / (scale.high - scale.low) * (bottom - top);
  const format = value => (value / divisor).toLocaleString("en-CA", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits
  });
  svg.replaceChildren();
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  draw(svg, "rect", { x: x(11.5), y: top, width: x(23.5) - x(11.5), height: bottom - top, class: "spring-window" });
  for (let tick = scale.low; tick <= scale.high + scale.step / 2; tick += scale.step) {
    draw(svg, "line", { x1: left, y1: y(tick), x2: right, y2: y(tick), class: "grid" });
    draw(svg, "text", { x: left - 5, y: y(tick) + 4, "text-anchor": "end" },
      Number((tick / divisor).toFixed(2)).toLocaleString("en-CA"));
  }
  for (const [index, month] of [[0, "Jan"], [12, "Apr"], [24, "Jul"], [36, "Oct"]]) {
    draw(svg, "text", { x: x(index), y: bottom + 20, "text-anchor": "middle" }, month);
  }
  let limits = "";
  let showIndividualTargets = false;
  if (field === "lake_ontario_level_m") {
    const limit = data.lake_ontario_limit_m;
    draw(svg, "path", { d: `M${left} ${y(limit)} H${right}`, class: "threshold" });
    limits = ` · Flood threshold ${format(limit)} m`;
  }
  if (field === "lake_st_louis_level_m") {
    const low = rows[0].target.map((_, i) => Math.min(...rows.map(row => row.target[i])));
    const high = rows[0].target.map((_, i) => Math.max(...rows.map(row => row.target[i])));
    draw(svg, "path", { d: linePath(low, x, y, true), class: "threshold" });
    if (low.some((v, i) => v !== high[i])) {
      draw(svg, "path", { d: linePath(high, x, y, true), class: "threshold" });
    }
    showIndividualTargets = low[quarter] !== high[quarter];
    if (!showIndividualTargets) limits = " · Pointe-Claire target " + format(low[quarter]) + " m";
  }
  figure.querySelector(".chart-values").textContent = rows.map(row => {
    const target = showIndividualTargets ? " (target " + format(row.target[quarter]) + " m)" : "";
    return row.label + " " + format(row.values[quarter]) + " " + unit + target;
  }).join(" · ") + limits;
  if (quartersShown === 0) return;
  for (const row of [...rows].reverse()) {
    draw(svg, "path", { d: linePath(row.values.slice(0, quartersShown), x, y, field.endsWith("_release_m3_s")), class: `trace ${row.style}` });
    row.y = y(row.values[quarter]);
  }
  if (rows.length > 1) labelLines(svg, rows, x(quarter), top, bottom);
  draw(svg, "line", { x1: x(quarter), y1: top, x2: x(quarter), y2: bottom, class: "cursor" });
  for (const row of [...rows].reverse()) {
    draw(svg, "circle", { cx: x(quarter), cy: row.y, r: row.style === "plan2014" ? 4 : 3, class: `${row.style}-dot` });
  }
}
