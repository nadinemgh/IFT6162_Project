import { dateLabel, monthLabel } from "./peak-chart-data.js";
import { playback } from "./playback.js";

/** Mark the selected decision on the same calendar in both plots. */
const decisionCursor = {
  id: "decisionCursor",
  afterDatasetsDraw(chart, _, { quarter, color }) {
    if (!quarter) return;
    const x = chart.scales.x.getPixelForValue(quarter - 1);
    const { ctx, chartArea } = chart;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, chartArea.top);
    ctx.lineTo(x, chartArea.bottom);
    ctx.stroke();
    ctx.restore();
  }
};

/** Set a stable level scale and layer the small dots above the larger open squares. */
function chartConfig(run, site, ceiling, theme) {
  const lake = site === "lake_ontario_m";
  const labels = Array.from({ length: run.stop - 1 + run.forecast.lake_ontario_m.length }, (_, i) => dateLabel(i + 1));
  const levels = [...run.policies.ordinary[site], ...run.policies.anticipating[site]];
  const limits = lake ? [ceiling, ...run.forecast.lake_ontario_m] : [...run.policies.ordinary.target_m, run.stop_target_m];
  const datasets = [
    { label: "Forecast-based MPC", data: [], order: 1, borderColor: theme("controller"),
      borderWidth: 4, pointStyle: "rect", pointRadius: 6, pointBorderWidth: 1.5, pointBackgroundColor: theme("paper") },
    { label: "Stackelberg MPC", data: [], order: 0, borderColor: theme("ink"),
      borderWidth: 1.5, pointRadius: 2, pointBackgroundColor: theme("ink") },
    { label: lake ? "Lake Ontario ceiling" : "Pointe-Claire target", order: 3,
      data: lake ? labels.map(() => ceiling) : [],
      borderColor: theme("hard-limit"), borderDash: [2, 4], borderWidth: 2,
      pointRadius: lake ? 0 : 1.5, pointBackgroundColor: theme("hard-limit"), stepped: lake ? false : "before" }
  ];
  if (lake) datasets.push({
    label: "Rejected schedule forecast", data: [], order: 2, borderDash: [7, 5],
    borderColor: theme("focus"), borderWidth: 2.5, pointStyle: "triangle",
    pointRadius: 3.5, pointBackgroundColor: theme("paper")
  });
  return {
    type: "line", data: { labels, datasets }, plugins: [decisionCursor],
    options: {
      interaction: { mode: "index", intersect: false },
      layout: { padding: { left: 3, right: 5, top: 4 } },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 6, maxRotation: 0 } },
        y: {
          min: Math.floor((Math.min(...levels, ...limits) - 0.03) * 10) / 10,
          max: Math.ceil((Math.max(...levels, ...limits) + 0.03) * 10) / 10,
          ticks: { maxTicksLimit: 6, callback: value => value.toFixed(2) }
        }
      },
      plugins: {
        title: { display: false }, datalabels: { display: false },
        decisionCursor: { quarter: 0, color: theme("muted") },
        tooltip: {
          filter: item => item.datasetIndex !== 3 || item.dataIndex >= run.stop - 1,
          callbacks: {
            label(item) {
              const value = item.parsed.y.toFixed(lake && item.datasetIndex !== 2 ? 6 : 2);
              if (item.datasetIndex !== 3) return `${item.dataset.label}: ${value} m`;
              const lead = item.dataIndex - run.stop + 2;
              const release = run.forecast.release_m3_s[lead - 1].toLocaleString("en-CA");
              return [`Rejected forecast, step ${lead}: ${value} m`, `Planned release ${release} m³/s`];
            }
          }
        }
      }
    }
  };
}

/** Reveal executed levels and branch the rejected forecast from the final executed point. */
export function visibleLevels(run, site, quarter) {
  const executed = Math.min(quarter, run.stop - 1);
  const ordinary = run.policies.ordinary[site].slice(0, executed);
  const anticipating = run.policies.anticipating[site].slice(0, executed);
  const stopped = quarter === run.stop;
  const target = run.policies.ordinary.target_m.slice(0, Math.max(executed, 1));
  if (stopped) target.push(run.stop_target_m);
  const forecast = stopped && site === "lake_ontario_m"
    ? [...Array(executed - 1).fill(null), ordinary.at(-1), ...run.forecast.lake_ontario_m]
    : [];
  return { ordinary, anticipating, target, forecast };
}

/** Pair the readouts with their executed date, including at the withheld release. */
function drawPanel(panel, run, quarter, ceiling) {
  const { chart, site, readout } = panel;
  const lake = site === "lake_ontario_m";
  const { ordinary, anticipating, target, forecast } = visibleLevels(run, site, quarter);
  const datasets = chart.data.datasets;
  datasets[0].data = ordinary;
  datasets[1].data = anticipating;
  if (lake) datasets[3].data = forecast;
  else datasets[2].data = target;
  chart.options.plugins.decisionCursor.quarter = quarter;
  chart.update("none");
  const limit = lake ? `Ceiling ${ceiling.toFixed(2)} m` : `Target ${target.at(-1).toFixed(2)} m`;
  if (quarter === 0) {
    readout.textContent = `${limit} at the first decision.`;
    return;
  }
  const digits = lake ? 3 : 2;
  const date = dateLabel(ordinary.length);
  const last = quarter === run.stop ? `Last executed ${date}` : date;
  const bound = !lake && quarter === run.stop ? " at the missed decision" : "";
  readout.textContent = `${last} · Forecast-based ${ordinary.at(-1).toFixed(digits)} m · Stackelberg ${anticipating.at(-1).toFixed(digits)} m · ${limit}${bound}.`;
}

/** Connect both shoreline panels to one clock that stops on the first missed decision. */
export function startHardFloodReplay(Chart, theme) {
  const root = document.querySelector("#hard-flood-replay");
  if (!root) return;
  const { years, ceiling } = JSON.parse(root.querySelector("#hard-flood-data").textContent);
  const form = root.querySelector("form");
  const status = root.querySelector("[data-hard-stop]");
  const panels = Array.from(root.querySelectorAll("[data-hard-site]"), figure => ({
    site: figure.dataset.hardSite, canvas: figure.querySelector("canvas"),
    readout: figure.querySelector(".chart-values")
  }));
  if (panels.some(panel => !panel.canvas.getContext("2d"))) return;
  root.querySelector("[data-hard-plots]").hidden = false;
  root.querySelector("[data-hard-controls]").hidden = false;
  let year;
  const clock = playback([form.querySelector(".timeline")], quarter => {
    const run = years[year];
    for (const panel of panels) drawPanel(panel, run, quarter, ceiling);
    const date = `${monthLabel(run.stop)} ${(run.stop - 1) % 4 + 1}/4, ${year}`;
    const message = quarter === run.stop
      ? `${date} · Release withheld. Every candidate exceeded Lake Ontario’s forecast limit. The dashed line shows one rejected forecast.`
      : "";
    if (status.textContent !== message) status.textContent = message;
  });

  /** Pick the recorded paths for this year and restart the stop-specific timeline. */
  function selectYear(selected) {
    if (year === selected) return;
    year = selected;
    form.elements.year.value = year;
    const run = years[year];
    for (const element of root.querySelectorAll("[data-hard-year]")) element.hidden = element.dataset.hardYear !== year;
    for (const panel of panels) {
      panel.chart?.destroy();
      panel.chart = new Chart(panel.canvas, chartConfig(run, panel.site, ceiling, theme));
    }
    clock.setCase(year, run.stop, true);
  }
  form.addEventListener("change", event => { if (event.target.name === "year") selectYear(event.target.value); });
  document.addEventListener("replay-case-change", event => selectYear(event.detail.year));
  selectYear(form.elements.year.value);
}
