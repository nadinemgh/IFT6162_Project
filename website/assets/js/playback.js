import { dateLabel } from "./peak-chart-data.js";

const quarterDurationMs = 150;

/** Bind a group of replay controls to one clock with a case-specific last decision. */
export function playback(timelines, draw) {
  let shown = 0;
  let year;
  let last;
  let timer;

  /** Reflect play or pause in every button attached to this clock. */
  function showPlaying(playing) {
    for (const timeline of timelines) {
      const button = timeline.querySelector("button");
      button.textContent = playing ? "Pause" : "Play";
      button.setAttribute("aria-pressed", String(playing));
    }
  }

  /** Stop the timer before scrubbing, switching year or starting another replay. */
  function pause() {
    clearInterval(timer);
    timer = undefined;
    showPlaying(false);
  }

  /** Keep the slider, spoken date and figure on the same decision. */
  function render() {
    const quarter = Math.max(1, shown);
    const date = dateLabel(quarter);
    const [month, part] = date.split(" ");
    for (const timeline of timelines) {
      const slider = timeline.querySelector("input");
      slider.max = last;
      slider.value = quarter;
      slider.setAttribute("aria-valuetext", `${date}, ${year}, quarter-month ${quarter} of ${last}`);
      timeline.querySelector("output").value = `${month} ${year} · ${part}`;
    }
    draw(shown);
  }

  /** Resume from the current step, or start over after the final decision. */
  function toggle() {
    if (timer !== undefined) { pause(); return; }
    document.dispatchEvent(new Event("replay-play"));
    if (shown === 0 || shown === last) shown = 1;
    showPlaying(true);
    render();
    timer = setInterval(() => {
      shown = Math.min(shown + 1, last);
      render();
      if (shown === last) pause();
    }, quarterDurationMs);
  }

  for (const timeline of timelines) {
    timeline.querySelector("button").addEventListener("click", toggle);
    timeline.querySelector("input").addEventListener("input", event => {
      pause();
      shown = Number(event.target.value);
      render();
    });
  }
  document.addEventListener("replay-play", pause);
  document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
  window.addEventListener("pagehide", pause);
  return {
    /** Set the calendar, optionally restarting when a different stopped case is chosen. */
    setCase(newYear, lastQuarter, restart = false) {
      pause();
      year = newYear;
      last = lastQuarter;
      shown = restart ? 0 : Math.min(shown, last);
      render();
    },
    redraw() { draw(shown); }
  };
}
