/* What the week page shows, and where: a fetched page is put in place of the week in view, without reloading, and
   the same week stays scrolled where it was. The other week scripts share this through `PlannerWeek`. */
(() => {
  const root = document.querySelector(".week-page");

  const grid = () => root.querySelector(".week");
  const wrap = () => root.querySelector(".week-wrap");
  const monday = () => root.querySelector(".week-col")?.dataset.date;
  const shown = (element) => Boolean(element && element.offsetParent !== null);
  // a block of this id that can be seen: the Today list and the grid both have one
  const blockOf = (id) => [...root.querySelectorAll(`[data-block='${id}']`)].find(shown);
  const parsed = async (response) => new DOMParser().parseFromString(await response.text(), "text/html");

  // put a fetched page in place of the week shown; `address` is its own
  function swap(page, address, ids) {
    const isWeek = page.getElementById("week-body") !== null; // asked first: the swap takes it out of `page`
    // what stays where it is on the screen: the grid, or the Today list
    const anchor = () => (shown(wrap()) ? wrap() : root.querySelector(".week-today"));
    const before = { week: monday(), left: wrap().scrollLeft, up: wrap().scrollTop, at: anchor()?.getBoundingClientRect().top };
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
        const at = anchor()?.getBoundingClientRect().top;
        if (at !== undefined && before.at !== undefined) window.scrollBy(0, at - before.at); // a message came or went
      }
    }
  }

  // the answer to a change; it may be another week, when something was moved there
  async function show(response) {
    const page = await parsed(response);
    const dialog = window.Alpine ? Alpine.$data(root) : null;
    const opener = dialog?.selected ? dialog.opener : null;
    if (dialog) dialog.selected = dialog.adding = null; // before the swap: the new week must not show the old dialog
    swap(page, response.url, ["week-head", "week-body", "messages"]);
    root.querySelectorAll(":scope > .week-event").forEach((block) => block.remove());
    // back to the block; one that went to another week leaves the focus to the message, which says so
    if (opener) requestAnimationFrame(() => (blockOf(opener) || document.querySelector("#messages .undo-form button"))?.focus({ preventScroll: true }));
  }

  /* Coming to a week: bring into view the linked part, else the day that was asked for, else today and the time it is
     now. "This week" asks for its Monday, which means today. */
  function arrive() {
    if (!shown(wrap())) return;
    const wanted = new URLSearchParams(location.search).get("start");
    const today = root.querySelector(".week-col.today");
    const part = location.hash.match(/^#part-(\d+)$/);
    const linked = part && root.querySelector(`.week-event[data-part='${part[1]}']`);
    const column = linked?.closest(".week-col")
      || (today && (!wanted || wanted === monday()) ? today : root.querySelector(`.week-col[data-date='${wanted}']`));
    if (!column) return;
    const hours = root.querySelector(".week-hours").getBoundingClientRect().width;
    wrap().scrollLeft += column.getBoundingClientRect().left - wrap().getBoundingClientRect().left - hours;
    const mark = linked || column.querySelector(".week-now"); // (no line before 06:00: the top of the day will do)
    if (!mark) return;
    const box = mark.getBoundingClientRect();
    if (box.top < 0 || box.top > window.innerHeight - 40) window.scrollBy(0, box.top - (window.innerHeight * 2) / 3); // no further than need be: the day names are above
  }

  // "now" grows old on a phone left open: coming back to Today reads it again
  let left = Date.now();
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) left = Date.now();
    else if (Date.now() - left > 5 * 60 * 1000 && shown(root.querySelector(".week-today")) && !root.querySelector(".week-modal")) location.reload();
  });

  window.PlannerWeek = { root, grid, parsed, swap, show, arrive, blockOf, saving: false };
  arrive();
})();
