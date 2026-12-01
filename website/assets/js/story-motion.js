import { initSectionNav } from "./section-nav.js";

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const motionChoice = document.querySelector(".motion-choice");
const checkbox = motionChoice.querySelector("input");
const page = document.documentElement;

/** Follow the system preference unless the visitor opts into motion in this tab. */
function updateMotion() {
  motionChoice.hidden = !reducedMotion.matches;
  const enabled = !reducedMotion.matches || checkbox.checked;
  page.classList.toggle("motion-enabled", enabled);
  if (!enabled) {
    for (const group of document.querySelectorAll(".section-entered")) group.classList.remove("section-entered");
  }
}

try {
  checkbox.checked = sessionStorage.getItem(checkbox.id) === "on";
} catch { /* The choice still works when browser storage is unavailable. */ }
checkbox.addEventListener("change", () => {
  updateMotion();
  try {
    sessionStorage.setItem(checkbox.id, checkbox.checked ? "on" : "off");
  } catch { /* Keep the choice for this page view. */ }
});
reducedMotion.addEventListener("change", updateMotion);
updateMotion();

initSectionNav();

/** Open the disclosure when a link points to it or to an equation or figure inside it. */
function revealFragment(hash) {
  const target = document.getElementById(hash.slice(1));
  for (let details = target?.closest("details"); details; details = details.parentElement.closest("details")) {
    details.open = true;
  }
  return target;
}

// Loading a replay can insert several screens of charts above a bookmarked heading.
let destination = revealFragment(location.hash);
new ResizeObserver(() => {
  destination?.scrollIntoView({ behavior: "instant", block: "start" });
}).observe(document.querySelector("main"));

// Once the reader moves on, later layout changes must respect their reading position.
for (const type of ["wheel", "touchstart", "pointerdown", "keydown", "pagehide"]) {
  window.addEventListener(type, () => { destination = null; }, { passive: true });
}
document.addEventListener("click", event => {
  const link = event.target.closest('a[href^="#"]');
  if (!link || event.defaultPrevented || event.button !== 0 || event.altKey || event.ctrlKey ||
      event.metaKey || event.shiftKey || link.hasAttribute("target") || link.hasAttribute("download")) return;
  destination = revealFragment(link.getAttribute("href"));
  page.classList.add("smooth-links");
});
window.addEventListener("hashchange", () => { destination = revealFragment(location.hash); });

// Each group is visible by default, including when opened directly or printed.
if ("IntersectionObserver" in window) {
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        if (page.classList.contains("motion-enabled")) {
          entry.target.classList.add("section-entered");
        }
        observer.unobserve(entry.target);
      }
    }
  });
  const groups = document.querySelectorAll(
    ".spotlight > .content, .spotlight > figure, .river-details, .controller-math, .river-examples, .river-replay, " +
    ".scorecard, .study-figures, .verification, .technology"
  );
  for (const group of groups) observer.observe(group);
}
