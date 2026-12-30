/* What the week page shows, and where: a fetched page is put in place of the week in view, without reloading, and
   the same week stays scrolled where it was. The other week scripts share this through `PlannerWeek`. */
(() => {
  const root = document.querySelector(".week-page");

  const grid = () => root.querySelector(".week");
  const wrap = () => root.querySelector(".week-wrap");
  const monday = () => root.querySelector(".week-col")?.dataset.date;
  const parsed = async (response) => new DOMParser().parseFromString(await response.text(), "text/html");

  // put a fetched page in place of the week shown; `address` is its own
  function swap(page, address, ids) {
    const isWeek = page.getElementById("week-body") !== null; // asked first: the swap takes it out of `page`
    const before = { week: monday(), left: wrap().scrollLeft, up: wrap().scrollTop, at: wrap().getBoundingClientRect().top };
    for (const id of ids) {
      const fresh = page.getElementById(id);
      if (fresh) document.getElementById(id).replaceWith(fresh);
    }
    if (isWeek) {
      document.title = page.title;
      history.replaceState(history.state, "", address);
      document.querySelector("#undo-form [name=next]").value = location.pathname + location.search;
      if (monday() === before.week) {
        Object.assign(wrap(), { scrollLeft: before.left, scrollTop: before.up });
        window.scrollBy(0, wrap().getBoundingClientRect().top - before.at); // a message above may have come or gone
      }
    }
  }

  // the answer to a change; it may be another week, when something was moved there
  async function show(response) {
    const page = await parsed(response);
    const dialog = window.Alpine ? Alpine.$data(root) : null;
    const opener = dialog?.selected ? dialog.opener : null;
    if (dialog) dialog.selected = null; // before the swap: the new week must not show the old block's dialog
    swap(page, response.url, ["week-head", "week-body", "messages"]);
    root.querySelectorAll(":scope > .week-event").forEach((block) => block.remove());
    if (opener) requestAnimationFrame(() => root.querySelector(`[data-block='${opener}']`)?.focus({ preventScroll: true }));
  }

  window.PlannerWeek = { root, grid, parsed, swap, show, saving: false };
})();
