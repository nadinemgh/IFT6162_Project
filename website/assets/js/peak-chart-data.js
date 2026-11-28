const months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** Name the month containing one of the simulation’s 48 annual decisions. */
export function monthLabel(quarter) {
  return months[Math.floor((quarter - 1) / 4)];
}

/** Name a quarter-month on the calendar used by both the inputs and the response. */
export function dateLabel(quarter) {
  return monthLabel(quarter).slice(0, 3) + " " + ((quarter - 1) % 4 + 1) + "/4";
}

/** Write the visible trajectories and bounds with the labels used on the chart. */
export function fillTable(table, labels, datasets, digits, title) {
  const format = new Intl.NumberFormat("en-CA", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  table.replaceChildren();
  table.createCaption().textContent = title;
  const header = table.createTHead().insertRow();
  for (const text of ["Quarter-month", ...datasets.map(d => d.label)]) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = text;
    header.append(cell);
  }
  const body = table.createTBody();
  labels.forEach((label, i) => {
    const row = body.insertRow();
    const heading = document.createElement("th");
    heading.scope = "row";
    heading.textContent = label;
    row.append(heading);
    for (const line of datasets) row.insertCell().textContent = format.format(line.data[i]);
  });
}
