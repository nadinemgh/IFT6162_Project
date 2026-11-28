import { monthLabel } from "./peak-chart-data.js";

const signed = new Intl.NumberFormat("en-CA", { signDisplay: "exceptZero" });
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

/** Sample the brush at each crossed quarter, including when the pointer moves quickly. */
export function strokePoints(from, to) {
  const points = [];
  const length = Math.abs(to.column - from.column);
  const direction = Math.sign(to.column - from.column);
  for (let i = 0; i <= length; i++) {
    const row = length ? Math.round(from.row + (to.row - from.row) * i / length) : to.row;
    points.push({ column: from.column + direction * i, row });
  }
  return points;
}

/** Create one keyboard slider per quarter-month and one pointer surface for drawing. */
export function peakBlocks(grid, quarters, levels, onSelect, onInspect) {
  const columns = [];
  const bars = [];
  let values, choices, active = 0, pointer, previous;

  function label(text, className, parent = grid) {
    const node = document.createElement("span");
    node.className = className;
    node.textContent = text;
    node.setAttribute("aria-hidden", "true");
    parent.append(node);
    return node;
  }

  label("", "quarter-gutter");
  for (const q of quarters.filter((_, i) => i % 4 === 0)) label(monthLabel(q), "quarter-month-group");
  label("", "quarter-gutter");
  for (const q of quarters) label(String((q - 1) % 4 + 1), "quarter-number");
  const axis = label("", "quarter-scale");
  for (const height of [...levels].reverse()) label(signed.format(height), "quarter-tick", axis);
  for (const [index, q] of quarters.entries()) {
    const column = document.createElement("div");
    column.className = "quarter-column";
    column.dataset.index = index;
    column.setAttribute("role", "slider");
    column.setAttribute("aria-orientation", "vertical");
    column.setAttribute("aria-label", monthLabel(q) + ", quarter-month " + ((q - 1) % 4 + 1));
    column.setAttribute("aria-valuemin", levels[0]);
    column.setAttribute("aria-valuemax", levels.at(-1));
    column.tabIndex = index === 0 ? 0 : -1;
    grid.append(column);
    columns.push(column);
    bars.push(levels.map(height => {
      const bar = label("", "quarter-block", column);
      bar.dataset.height = height;
      return bar;
    }));
  }

  function inspect(index) {
    columns[active].tabIndex = -1;
    active = index;
    columns[active].tabIndex = 0;
    onInspect(index);
  }

  function selectHeight(column, height) {
    const profileId = choices[column].get(height);
    if (profileId !== undefined) onSelect(profileId, column, height);
  }

  function edit(from, to) {
    inspect(to.column);
    for (const { column, row } of strokePoints(from, to)) selectHeight(column, levels[row]);
  }

  /** Map the cursor to the nearest block, including the gaps between rectangles. */
  function position(event, starting) {
    const first = columns[0].getBoundingClientRect();
    const last = columns.at(-1).getBoundingClientRect();
    const x = event.clientX, y = event.clientY;
    if (x < first.left || x > last.right || (starting && (y < first.top || y > first.bottom))) return;
    const spacing = (last.left - first.left) / (quarters.length - 1);
    const column = clamp(Math.round((x - first.left - first.width / 2) / spacing), 0, quarters.length - 1);
    const row = clamp(Math.floor((first.bottom - y) / first.height * levels.length), 0, levels.length - 1);
    return { column, row };
  }

  grid.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    const point = position(event, true);
    if (!point) return;
    event.preventDefault();
    pointer = event.pointerId;
    previous = point;
    grid.setPointerCapture(pointer);
    columns[point.column].focus({ preventScroll: true });
    edit(point, point);
  });
  function move(event) {
    if (pointer !== event.pointerId) return;
    const point = position(event, false);
    if (point) edit(previous || point, point);
    previous = point;
  }
  grid.addEventListener("pointermove", move);
  grid.addEventListener("pointerup", event => {
    if (pointer !== event.pointerId) return;
    move(event);
    columns[active].focus({ preventScroll: true });
    grid.releasePointerCapture(pointer);
  });
  grid.addEventListener("lostpointercapture", () => { pointer = previous = undefined; });
  grid.addEventListener("focusin", event => {
    const column = event.target.closest(".quarter-column");
    if (column) inspect(Number(column.dataset.index));
  });
  grid.addEventListener("keydown", event => {
    const index = active;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      columns[clamp(index + (event.key === "ArrowRight" ? 1 : -1), 0, columns.length - 1)].focus();
    } else {
      const available = levels.filter(height => choices[index].has(height));
      const row = available.indexOf(values[index]);
      const next = { ArrowUp: row + 1, ArrowDown: row - 1, Home: 0, End: available.length - 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      selectHeight(index, available[clamp(next, 0, available.length - 1)]);
    }
  });

  return function show(selected, options) {
    values = selected;
    choices = options;
    for (const [i, column] of columns.entries()) {
      const available = choices[i];
      column.setAttribute("aria-disabled", available.size === 1);
      column.setAttribute("aria-valuemin", Math.min(...available.keys()));
      column.setAttribute("aria-valuemax", Math.max(...available.keys()));
      column.setAttribute("aria-valuenow", values[i]);
      column.setAttribute("aria-valuetext", signed.format(values[i]) + " m³/s from the reference.");
      bars[i].forEach((bar, j) => {
        const height = levels[j];
        bar.toggleAttribute("data-filled", height <= values[i]);
        bar.toggleAttribute("data-top", height === values[i]);
        bar.toggleAttribute("data-available", available.has(height));
      });
    }
  };
}
