import { policyNames } from "./policy-names.js";

const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dates = Array.from({ length: 48 }, (_, i) => months[Math.floor(i / 4)] + " " + (i % 4 + 1) + "/4");
const valueFormat = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 2 });

/** Compare annual sums, including differences too small to display to two decimal places. */
function annualChange(baseline, chosen) {
  const sum = values => values.reduce((total, value) => total + value, 0);
  const reference = sum(baseline);
  const delta = sum(chosen) - reference;
  if (delta === 0) return "Same annual total";
  if (reference === 0) return "Baseline annual total is zero";
  const percent = 100 * Math.abs(delta / reference);
  const amount = percent < 0.01 ? "<0.01" : valueFormat.format(percent);
  return amount + "% " + (delta > 0 ? "higher" : "lower") + " annually";
}

/** Show April to June on the same dates as the spring totals beneath the charts. */
const springBand = {
  id: "impactSpring",
  beforeDraw(chart, _, options) {
    const { ctx, chartArea, scales } = chart;
    const x = scales.x;
    const left = (x.getPixelForValue(11) + x.getPixelForValue(12)) / 2;
    const right = (x.getPixelForValue(23) + x.getPixelForValue(24)) / 2;
    ctx.save();
    ctx.globalAlpha = 0.35;
    ctx.fillStyle = options.color;
    ctx.fillRect(left, chartArea.top, right - left, chartArea.height);
    ctx.restore();
  }
};

/** Plot both policy traces at the same scale with a dashed baseline visible at overlaps. */
function draw(Chart, theme, figure, series, name) {
  const scale = Number(figure.dataset.scale);
  const datasets = series.map((values, i) => ({
    label: i === 0 ? policyNames.plan2014 : name,
    data: values.map(value => value / scale),
    borderColor: theme(i === 0 ? "baseline" : "controller"),
    borderDash: i === 0 ? [6, 4] : [], borderWidth: i === 0 ? 2 : 3,
    pointRadius: 0, pointHoverRadius: 4, tension: 0
  }));
  const canvas = figure.querySelector("canvas");
  const chart = Chart.getChart(canvas);
  if (chart) {
    chart.data.datasets = datasets;
    chart.update("none");
    return;
  }
  new Chart(canvas, {
    type: "line", data: { labels: dates, datasets }, plugins: [springBand],
    options: {
      interaction: { mode: "index", intersect: false },
      scales: {
        x: {
          grid: { display: false },
          ticks: {
            autoSkip: false, maxRotation: 0,
            callback: (_, i) => (i % 12 === 0 || i === 47) ? months[Math.floor(i / 4)] : ""
          }
        },
        y: { ticks: { maxTicksLimit: 5 } }
      },
      plugins: {
        datalabels: { display: false }, title: { display: false },
        impactSpring: { color: theme("spring-fill") },
        tooltip: { callbacks: {
          label: item => item.dataset.label + ": " + valueFormat.format(item.raw) + " " + figure.dataset.unit.toLowerCase().replace("usd", "USD")
        } }
      }
    }
  });
}

/** Keep the canvas, annual comparison and accessible data table on the selected replay. */
export function updateImpactFigures(Chart, theme, { year, baseline, chosen, name }) {
  document.querySelector("[data-impact-method]").textContent = name;
  for (const figure of document.querySelectorAll("[data-impact]")) {
    const field = figure.dataset.impact;
    const series = [baseline.impacts[field], chosen.impacts[field]];
    figure.querySelector(".impact-change").textContent = annualChange(...series);
    figure.querySelector("[data-method]").textContent = name;
    const unit = Number(figure.dataset.scale) === 1 ? "estimated buildings affected" : "USD";
    figure.querySelector("caption").textContent = year + " · " + unit;
    const body = figure.querySelector("tbody");
    body.replaceChildren();
    for (const [i, date] of dates.entries()) {
      const row = body.insertRow();
      const header = document.createElement("th");
      header.scope = "row";
      header.textContent = date;
      row.append(header);
      for (const values of series) row.insertCell().textContent = valueFormat.format(values[i]);
    }
    draw(Chart, theme, figure, series, name);
  }
}
