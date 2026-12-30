/* The library page: "/" goes to the search box, and coming back to the page returns to the place left.
 *
 * The place (a card, how far down the window it was, and how many pages of books were loaded) is kept in the
 * history entry itself, so Back and refresh find it, and a copied address opens at the top. */
(function () {
  "use strict";

  const EDITABLE = "input, textarea, select, [contenteditable]";
  const SETTLED = 200; // ms without scrolling; Safari refuses more than 100 history changes in 30 s

  window.focusOnInput = function (event) {
    if (event.ctrlKey || event.metaKey || event.altKey || event.target.closest(EDITABLE)) return;
    event.preventDefault();
    document.getElementById("search-input").focus();
  };

  /* Search for just these books (the selection's "review") */
  window.showBooks = function (ids) {
    const search = document.getElementById("search-input");
    search.value = "#id:" + ids.join(",");
    htmx.trigger(search, "search");
  };

  const listing = document.getElementById("listing-content");
  if (!listing) return;

  // the bar over the bottom of the page: the page, its feedback button and messages keep clear of it (0 while hidden)
  const bar = document.querySelector(".selection-bar");
  if (bar) {
    new ResizeObserver(() => {
      const height = bar.offsetHeight && bar.offsetHeight + 8; // and a gap
      document.documentElement.style.setProperty("--selection-bar", height + "px");
    }).observe(bar);
  }

  // what was typed before htmx listened (a slow connection) is searched for too
  const box = document.getElementById("search-input");
  function searchTyped() {
    if (box.value !== box.defaultValue) htmx.trigger(box, "search");
  }
  if (document.readyState === "complete") searchTyped();
  else window.addEventListener("load", searchTyped);

  let pages = 1;
  let returning = null; // the place being returned to, while its pages load
  let timer = null;

  function cards() {
    return listing.querySelectorAll(".event");
  }

  function remember(card) {
    if (returning || !card) return;
    const place = { card: card.id, top: Math.round(card.getBoundingClientRect().top), pages: pages };
    history.scrollRestoration = "manual"; // this script does it: the browser knows only the first page
    history.replaceState(Object.assign({}, history.state, { place: place }), "");
  }

  function firstVisible() {
    return Array.from(cards()).find((card) => card.getBoundingClientRect().bottom > 0);
  }

  function stop() {
    returning = null;
  }

  function goOn() {
    const card = document.getElementById(returning.card);
    if (card) {
      window.scrollBy({ top: card.getBoundingClientRect().top - returning.top, behavior: "instant" });
      return stop();
    }
    const last = cards()[cards().length - 1];
    if (pages >= returning.pages || !last || !last.hasAttribute("hx-get")) return stop();
    if (!last.hasAttribute("data-hx-revealed")) {
      last.setAttribute("data-hx-revealed", "true"); // what htmx does once a card scrolls into view
      htmx.trigger(last, "revealed");
    }
  }

  listing.addEventListener("click", (event) => {
    if (!event.target.closest("a")) return;
    clearTimeout(timer);
    stop();
    remember(event.target.closest(".event"));
  }, true);
  window.addEventListener("scroll", () => {
    clearTimeout(timer);
    timer = setTimeout(() => remember(firstVisible()), SETTLED);
  }, { passive: true });

  // sent once the new cards work: a card asked for the next page, the search box for other results
  document.body.addEventListener("partialListingLoaded", (event) => {
    if (event.target.id === "search-input") {
      pages = 1; // the new address has dropped the old place from the history entry
      stop();
    } else if (listing.contains(event.target)) {
      pages += 1;
      if (returning) goOn();
    }
  });
  document.body.addEventListener("htmx:responseError", stop);
  document.body.addEventListener("htmx:sendError", stop);
  // whoever starts moving has chosen another place
  ["wheel", "touchstart", "keydown", "mousedown"].forEach((name) => window.addEventListener(name, stop, { passive: true }));

  returning = (history.state && history.state.place) || null;
  if (returning) {
    // after htmx has seen the cards
    if (document.readyState === "complete") goOn();
    else window.addEventListener("load", () => returning && goOn());
  }
})();
