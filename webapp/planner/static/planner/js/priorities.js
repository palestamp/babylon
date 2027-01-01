/* The priority rows (Plan → Priorities): drag a project or event onto a row, or between two rows for one of its own.
   Pointer events, so a finger can do it too, after holding still (a swipe scrolls the page). Alt + ↑ ↓ does the same. */
(() => {
  const levels = document.getElementById("priority-levels");
  const form = levels.querySelector("form");
  const THRESHOLD = 4, HOLD = 400, SLOP = 10; // as in the week (`week-drag.js`)
  const EDGE = 48; // px from the window's edge where a held name scrolls the page
  const FOCUS = "planner-moved-priority"; // the page reloads: the name keeps the focus, to press again
  let drag = null; // { chip, pointer, touch, x, y, dx, dy, ghost, target, timer, frame }
  let dropped = false; // the click that ends a drag opens nothing

  const rowOf = (chip) => chip.closest(".planner-level");
  const alone = (chip) => rowOf(chip).querySelectorAll(".planner-chip").length === 1;

  // where it is already: its own row, and for one alone on its row also the lines around that
  function stays(chip, target) {
    const row = Number(rowOf(chip).dataset.join);
    if (target.dataset.join !== undefined) return Number(target.dataset.join) === row;
    return alone(chip) && [row, row + 1].includes(Number(target.dataset.gap));
  }

  function save(chip, { join = "", gap = "" }) {
    form.series.value = chip.dataset.series;
    form.join.value = join;
    form.gap.value = gap;
    form.requestSubmit();
  }

  function aim() {
    drag.target?.classList.remove("over");
    const under = document.elementFromPoint(drag.x, drag.y)?.closest(".planner-gap, .planner-level");
    drag.target = under && levels.contains(under) && !stays(drag.chip, under) ? under : null;
    drag.target?.classList.add("over");
    drag.ghost.style.transform = `translate(${drag.x - drag.dx}px, ${drag.y - drag.dy}px)`;
  }

  function scroll() {
    if (!drag) return;
    const by = drag.y < EDGE ? -8 : drag.y > window.innerHeight - EDGE ? 8 : 0;
    if (by) {
      window.scrollBy(0, by);
      aim();
    }
    drag.frame = requestAnimationFrame(scroll);
  }

  function lift() {
    const box = drag.chip.getBoundingClientRect();
    drag.dx = drag.x - box.left;
    drag.dy = drag.y - box.top;
    drag.ghost = drag.chip.cloneNode(true);
    drag.ghost.classList.add("ghost");
    drag.ghost.setAttribute("aria-hidden", "true");
    levels.append(drag.ghost);
    drag.chip.classList.add("dragging");
    levels.classList.add("open");
    drag.frame = requestAnimationFrame(scroll);
    aim();
  }

  function stop() {
    const ended = drag;
    clearTimeout(drag.timer);
    cancelAnimationFrame(drag.frame);
    drag.ghost?.remove();
    drag.chip.classList.remove("dragging");
    drag.target?.classList.remove("over");
    levels.classList.remove("open");
    drag = null;
    return ended;
  }

  levels.addEventListener("pointerdown", (event) => {
    dropped = false;
    const chip = event.target.closest(".planner-chip");
    if (!chip || event.button !== 0 || drag) return;
    drag = { chip, pointer: event.pointerId, touch: event.pointerType === "touch", x: event.clientX, y: event.clientY };
    Object.assign(drag, { fromX: drag.x, fromY: drag.y });
    if (drag.touch) drag.timer = setTimeout(lift, HOLD);
  });
  document.addEventListener("pointermove", (event) => {
    if (!drag || event.pointerId !== drag.pointer) return;
    drag.x = event.clientX;
    drag.y = event.clientY;
    if (drag.ghost) return aim();
    const far = Math.hypot(drag.x - drag.fromX, drag.y - drag.fromY);
    if (drag.touch && far > SLOP) stop(); // a swipe
    else if (!drag.touch && far > THRESHOLD) lift();
  });
  document.addEventListener("pointerup", (event) => {
    if (!drag || event.pointerId !== drag.pointer) return;
    const { chip, ghost, target } = stop();
    dropped = Boolean(ghost);
    if (target) save(chip, target.dataset);
  });
  document.addEventListener("pointercancel", (event) => { if (drag?.pointer === event.pointerId) stop(); });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !drag) return;
    dropped = Boolean(stop().ghost);
  });
  levels.addEventListener("click", (event) => { if (dropped) event.preventDefault(); }, true);

  // a held name neither scrolls the page nor opens the phone's menu
  levels.addEventListener("touchmove", (event) => { if (drag?.ghost) event.preventDefault(); }, { passive: false });
  levels.addEventListener("contextmenu", (event) => { if (drag?.touch) event.preventDefault(); });

  // one place up or down: out of a shared row into one of its own, and from there into the next row
  levels.addEventListener("keydown", (event) => {
    const by = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    const chip = event.target.closest(".planner-chip");
    if (!by || !event.altKey || !chip || drag) return;
    event.preventDefault();
    const row = Number(rowOf(chip).dataset.join), next = row + by;
    const place = !alone(chip) ? { gap: by < 0 ? row : row + 1 } : { join: next };
    if (event.repeat || (place.join !== undefined && !levels.querySelector(`[data-join="${next}"]`))) return;
    sessionStorage.setItem(FOCUS, chip.dataset.series);
    save(chip, place);
  });
  const moved = sessionStorage.getItem(FOCUS);
  sessionStorage.removeItem(FOCUS);
  if (moved) levels.querySelector(`[data-series="${moved}"] a`)?.focus();
})();
