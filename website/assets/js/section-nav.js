/** Keep the table of contents in sync with the section at the top of the page. */
export function initSectionNav() {
  const nav = document.querySelector(".section-nav");
  const menu = nav.querySelector(".contents-menu");
  const toggle = menu.querySelector("summary");
  const currentLabel = nav.querySelector(".contents-current");
  const scroller = nav.querySelector(".contents-scroll");
  const compact = window.matchMedia("(width < 64rem)");
  const entries = Array.from(scroller.querySelectorAll("a"), link => ({
    link,
    section: document.getElementById(link.hash.slice(1)),
    chapter: link.closest(".contents-chapter")
  }));
  for (const { section } of entries) section.tabIndex = -1;

  let current;
  let frame = 0;

  /** Scroll only the table of contents when its highlighted link leaves the menu. */
  function revealCurrent() {
    if (!current || !menu.open) return;
    const link = current.link.getClientRects().length ? current.link : current.chapter.querySelector("a");
    const bounds = scroller.getBoundingClientRect();
    const row = link.getBoundingClientRect();
    if (row.top < bounds.top) scroller.scrollTop += row.top - bounds.top;
    else if (row.bottom > bounds.bottom) scroller.scrollTop += row.bottom - bounds.bottom;
  }

  /** A chapter stays current in the space between its last paragraph and the next heading. */
  function updateCurrent() {
    frame = 0;
    const page = document.documentElement;
    const readingLine = (parseFloat(getComputedStyle(page).scrollPaddingTop) || 0) + 2;
    const atBottom = window.scrollY + page.clientHeight >= page.scrollHeight - 2;
    let next = entries[0];
    for (const entry of entries) {
      const bounds = entry.section.getBoundingClientRect();
      if (bounds.height && (bounds.top <= readingLine || atBottom)) next = entry;
    }
    if (next === current) return;
    current?.link.removeAttribute("aria-current");
    if (next.chapter !== current?.chapter) {
      if (current) {
        current.chapter.classList.remove("is-current");
        const previousTopics = current.chapter.querySelector(":scope > .contents-topics");
        if (previousTopics && !previousTopics.contains(document.activeElement)) previousTopics.open = false;
      }
      next.chapter.classList.add("is-current");
      const topics = next.chapter.querySelector(":scope > .contents-topics");
      if (topics) topics.open = true;
    }
    current = next;
    current.link.setAttribute("aria-current", "location");
    const chapterLink = current.chapter.querySelector(":scope > a");
    currentLabel.textContent = current.link === chapterLink ? current.link.textContent.trim() :
      chapterLink.textContent.trim() + " · " + current.link.textContent.trim();
    revealCurrent();
  }

  /** Combine scroll and content-resize notifications into one measurement per frame. */
  function scheduleUpdate() {
    if (!frame) frame = requestAnimationFrame(updateCurrent);
  }

  /** Pin the open desktop sidebar or start the narrow-screen menu folded. */
  function fitMenu() {
    menu.open = !compact.matches;
    scheduleUpdate();
  }

  nav.addEventListener("click", event => {
    const link = event.target.closest("a");
    if (!link || event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const section = document.getElementById(link.hash.slice(1));
    if (section instanceof HTMLDetailsElement) section.open = true;
    if (compact.matches) menu.open = false;
  }, { capture: true });
  menu.addEventListener("toggle", revealCurrent);
  nav.addEventListener("keydown", event => {
    if (event.key === "Escape" && compact.matches && menu.open) {
      menu.open = false;
      toggle.focus();
    }
  });
  document.addEventListener("pointerdown", event => {
    if (compact.matches && menu.open && !nav.contains(event.target)) menu.open = false;
  });
  nav.addEventListener("focusout", event => {
    if (compact.matches && event.relatedTarget && !nav.contains(event.relatedTarget)) menu.open = false;
  });
  compact.addEventListener("change", fitMenu);
  window.addEventListener("scroll", scheduleUpdate, { passive: true });
  window.addEventListener("resize", scheduleUpdate);
  window.addEventListener("pageshow", scheduleUpdate);
  window.addEventListener("popstate", () => {
    const destination = document.getElementById(location.hash.slice(1) || "main");
    destination?.focus({ preventScroll: true });
  });
  new ResizeObserver(scheduleUpdate).observe(document.querySelector("main"));
  nav.classList.add("is-ready");
  fitMenu();
}
