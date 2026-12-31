/* While something isn't in the work calendar yet, read the week again every half minute, and show it once that has changed.
   Never under your hands: not while a dialog is open, a block is dragged or a change is being saved. */
(() => {
  const { root, parsed, swap } = window.PlannerWeek;
  const EVERY = 30 * 1000;
  const waiting = () => document.getElementById("work-sync");
  const said = (element) => element?.textContent.replace(/\s+/g, " ").trim() ?? "";
  const busy = () => {
    const dialog = window.Alpine ? Alpine.$data(root) : null;
    return document.hidden || window.PlannerWeek.saving || dialog?.selected || dialog?.adding
      || root.querySelector(".week-modal, .dragging, .week-drag-time:not([hidden])");
  };

  async function look() {
    if (!waiting() || busy()) return;
    const address = location.pathname + location.search;
    let page;
    try {
      const response = await fetch(address);
      if (!response.ok || response.redirected) return;
      page = await parsed(response);
    } catch {
      return; // offline: the next time
    }
    if (busy() || address !== location.pathname + location.search) return;
    if (page.getElementById("week-body") && said(page.getElementById("work-sync")) !== said(waiting())) {
      swap(page, address, ["week-head", "week-body"]);
    }
  }

  setInterval(look, EVERY);
})();
