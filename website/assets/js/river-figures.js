import {
  Chart, BarController, BarElement, CategoryScale, LinearScale,
  LineController, LineElement, PointElement, Title, Tooltip, Legend
} from "chart.js";
import DataLabels from "chartjs-plugin-datalabels";
import { startPeakExplorer } from "./peak-explorer.js";
import { updateImpactFigures } from "./impact-figures.js";

/** Show the same tooltip as a pointer for the previous or next plotted value. */
function inspectWithKeyboard(event) {
  const chart = Chart.getChart(event.currentTarget);
  if (event.key === "Escape") {
    clearTooltip(event);
    return;
  }
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  const series = chart.getSortedVisibleDatasetMetas();
  const length = Math.max(0, ...series.map(meta => meta.data.length));
  if (!length) return;
  event.preventDefault();
  const current = chart.tooltip.getActiveElements()[0]?.index;
  const index = event.key === "ArrowRight"
    ? Math.min((current ?? -1) + 1, length - 1)
    : Math.max((current ?? length) - 1, 0);
  const visible = series.filter(meta => meta.data[index] && !meta.data[index].skip);
  if (!visible.length) return;
  const active = visible.map(meta => ({ datasetIndex: meta.index, index }));
  chart.setActiveElements(active);
  chart.tooltip.setActiveElements(active, visible[0].data[index].getCenterPoint());
  chart.draw();
}

/** Dismiss the keyboard tooltip when the reader leaves the chart. */
function clearTooltip(event) {
  const chart = Chart.getChart(event.currentTarget);
  chart.setActiveElements([]);
  chart.tooltip.setActiveElements([], { x: 0, y: 0 });
  chart.draw();
}

const keyboardTooltips = {
  id: "keyboardTooltips",
  afterInit({ canvas }) {
    canvas.tabIndex = 0;
    canvas.setAttribute("aria-description", "Use the left and right arrow keys to inspect values.");
    canvas.addEventListener("keydown", inspectWithKeyboard);
    canvas.addEventListener("blur", clearTooltip);
  },
  beforeDestroy({ canvas }) {
    canvas.removeEventListener("keydown", inspectWithKeyboard);
    canvas.removeEventListener("blur", clearTooltip);
  }
};

Chart.register(BarController, BarElement, CategoryScale, LinearScale,
  LineController, LineElement, PointElement, Title, Tooltip, Legend, DataLabels, keyboardTooltips);

const styles = getComputedStyle(document.documentElement);
/** Read the same palette and typeface that style the rest of the page. */
function theme(name) {
  return styles.getPropertyValue(`--${name}`).trim();
}

const policyColors = [theme("baseline"), theme("controller")];
Chart.defaults.font.family = theme("sans");
Chart.defaults.font.size = 13;
Chart.defaults.color = theme("muted");
Chart.defaults.borderColor = theme("chart-grid");
Chart.defaults.animation = false;
Chart.defaults.maintainAspectRatio = false;
Chart.defaults.plugins.legend.display = false;
Chart.defaults.set("plugins.title", {
  display: true, align: "start", color: theme("ink"), font: { size: 14, weight: 600 }
});
Chart.defaults.set("plugins.tooltip", {
  backgroundColor: theme("deep"), titleColor: theme("paper"), bodyColor: theme("paper")
});
Chart.defaults.set("plugins.datalabels", {
  align: "right", anchor: "end", offset: 6, padding: 0, font: { weight: 600 }
});

/** Draw the two policies' changes in level during the same quarter-month. */
function lakeOntarioRise(names, rows) {
  return {
    type: "bar",
    data: {
      labels: names,
      datasets: [{ data: rows[0].values, backgroundColor: policyColors, maxBarThickness: 24 }]
    },
    options: {
      indexAxis: "y",
      layout: { padding: { right: 32 } },
      scales: {
        x: { beginAtZero: true, ticks: { maxTicksLimit: 5 } },
        y: { grid: { display: false }, ticks: { color: theme("ink") } }
      },
      plugins: {
        datalabels: { color: ctx => policyColors[ctx.dataIndex], formatter: value => value.toFixed(2) },
        tooltip: { callbacks: { label: ctx => `${ctx.raw.toFixed(2)} cm` } }
      }
    }
  };
}

/** Trace end-of-period storage and label each policy at its last point. */
function ottawaStorage(names, rows) {
  return {
    type: "line",
    data: {
      labels: rows.map(row => row.label),
      datasets: names.map((label, i) => ({
        label, data: rows.map(row => row.values[i]),
        borderColor: policyColors[i], backgroundColor: policyColors[i], borderWidth: 2.5,
        borderDash: i === 0 ? [6, 4] : [], pointStyle: i === 0 ? "rect" : "circle", pointRadius: 3.5
      }))
    },
    options: {
      layout: { padding: { right: 138 } },
      interaction: { mode: "index", intersect: false },
      scales: {
        x: {
          grid: { display: false },
          ticks: {
            autoSkip: false, maxRotation: 0,
            /** Stack the month over its quarter on narrow charts. */
            callback(index) {
              const period = rows[index].label;
              return this.chart.width < 400 ? period.split(" ") : period;
            }
          }
        },
        y: { ticks: { maxTicksLimit: 4 } }
      },
      plugins: {
        datalabels: {
          display: ctx => ctx.dataIndex === rows.length - 1,
          color: ctx => ctx.dataset.borderColor, formatter: (_, ctx) => ctx.dataset.label
        },
        tooltip: { callbacks: { label: ctx => `${ctx.dataset.label}: ${ctx.raw.toFixed(4)} billion m³` } }
      }
    }
  };
}

/** Show how many releases were executed before a flood-year run ended. */
function floodCompletion(years, rows) {
  return {
    type: "bar",
    data: {
      labels: rows.map(row => row.label),
      datasets: years.map((year, i) => ({
        label: year, data: rows.map(row => row.values[i]), backgroundColor: policyColors[i],
        maxBarThickness: 17
      }))
    },
    options: {
      indexAxis: "y",
      layout: { padding: { right: 26 } },
      scales: {
        x: { min: 0, max: 48, ticks: { stepSize: 12 } },
        y: { grid: { display: false }, ticks: { color: theme("ink") } }
      },
      plugins: {
        legend: { display: true, align: "start", labels: { boxWidth: 12 } },
        datalabels: { color: theme("ink"), offset: 2 },
        tooltip: { callbacks: { label: ctx => ctx.dataset.label + ": " + ctx.raw + " of 48 quarter-months" } }
      }
    }
  };
}

/** Plot the release at each rounded midpoint, with a five-centimetre close-up. */
function planRuleCurve(names, rows, closeup) {
  const colors = [theme("baseline"), theme("ink"), theme("water")];
  const dashes = [[6, 3], [], [2, 3]];
  const levels = closeup ? rows.filter(row => Number(row.label) >= 75 && Number(row.label) <= 75.05) : rows;
  return {
    type: "line",
    data: {
      datasets: names.map((label, i) => ({
        label, data: levels.map(row => ({ x: Number(row.label), y: row.values[i] })),
        hidden: closeup && label !== "Average",
        // The rounded level changes halfway between adjacent centimetres.
        stepped: "middle", pointRadius: closeup ? 2.5 : 0,
        borderColor: colors[i], backgroundColor: colors[i], borderDash: dashes[i],
        borderWidth: 2
      }))
    },
    options: {
      interaction: { mode: "index", intersect: false },
      layout: { padding: { right: 60 } },
      scales: {
        x: {
          type: "linear", min: Number(levels[0].label), max: Number(levels.at(-1).label),
          title: { display: true, text: "Forecast midpoint level (m IGLD 1985)" },
          grid: { display: false },
          ticks: { stepSize: closeup ? 0.01 : 0.5, maxRotation: 0, callback: level => level.toFixed(2) }
        },
        y: { ticks: { maxTicksLimit: 5 } }
      },
      plugins: {
        datalabels: {
          display: ctx => ctx.dataIndex === levels.length - 1,
          // Keep the nearby dry and average labels apart on short plots.
          align: ctx => closeup ? "right" : [30, -30, "right"][ctx.datasetIndex],
          color: ctx => ctx.dataset.borderColor, formatter: (_, ctx) => ctx.dataset.label
        },
        tooltip: { callbacks: {
          title: items => `Midpoint ${items[0].parsed.x.toFixed(2)} m`,
          label: ctx => `${ctx.dataset.label}: ${ctx.formattedValue} m³/s`
        } }
      }
    }
  };
}

/** Read each figure's numerical values from its accessible data table. */
function chartConfig(figure) {
  const table = figure.querySelector("table");
  const names = Array.from(table.tHead.rows[0].cells).slice(1).map(th => th.textContent);
  const rows = Array.from(table.tBodies[0].rows, row => ({
    label: row.cells[0].textContent,
    values: Array.from(row.querySelectorAll("td"), cell => Number(cell.dataset.value))
  }));
  const chartTypes = {
    "lake-ontario": lakeOntarioRise, "ottawa-river": ottawaStorage, "rule-curve": planRuleCurve,
    "hard-flood": floodCompletion
  };
  const closeup = figure.querySelector(".curve-zoom input")?.checked;
  const config = chartTypes[figure.dataset.figure](names, rows, closeup);
  config.options.plugins.title = { text: table.caption.textContent };
  return config;
}

/** Keep the source table visible until the browser can draw its chart. */
function showFigure(figure) {
  const plot = figure.querySelector(".river-plot");
  const canvas = plot.querySelector("canvas");
  if (!canvas.getContext("2d")) return;
  const config = chartConfig(figure);
  plot.hidden = false;
  const chart = new Chart(canvas, config);
  const source = figure.querySelector(".figure-data");
  source.classList.add("visually-hidden");
  source.removeAttribute("tabindex");
  const zoom = figure.querySelector(".curve-zoom");
  if (zoom) {
    zoom.hidden = false;
    zoom.addEventListener("change", () => {
      const view = chartConfig(figure);
      chart.data = view.data;
      chart.options = view.options;
      chart.update("none");
    });
  }
}

document.fonts.ready.then(() => document.querySelectorAll(".river-graph").forEach(showFigure));
document.fonts.ready.then(() => startPeakExplorer(Chart, theme));
document.addEventListener("replay-case-change", event => updateImpactFigures(Chart, theme, event.detail));
