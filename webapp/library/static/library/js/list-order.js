// The order of a list's books: dragged by the handle, or moved with the up and down arrows while it has the focus.
document.addEventListener("DOMContentLoaded", () => {
  // put `item` back at place `index` of its list (0 is first)
  function place(item, index) {
    const others = [...item.parentElement.children].filter((other) => other !== item);
    item.parentElement.insertBefore(item, others[index] ?? null);
  }

  // tell the server where `item` now stands; refused, it goes back to where it was (place `from`)
  function save(item, from) {
    const items = item.parentElement;
    const previous = item.previousElementSibling;
    const values = previous ? { after: previous.dataset.bookId } : { before: item.nextElementSibling.dataset.bookId };
    const url = items.dataset.moveUrl.replace("/books/0/move", `/books/${item.dataset.bookId}/move`);
    const answered = (event) => {
      item.removeEventListener("htmx:afterRequest", answered);
      if (!event.detail.successful) place(item, from);
    };
    item.addEventListener("htmx:afterRequest", answered);
    htmx.ajax("POST", url, { swap: "none", values, source: item, target: items }); // its events fire on `source`
  }

  // the list is re-rendered by htmx after add and remove, so this runs for every new part of the page
  function sortable(root) {
    const items = root.querySelector?.("#list-books-items");
    if (!items || items.dataset.sortable) return;
    items.dataset.sortable = "1";
    new Sortable(items, {
      handle: ".drag-handle",
      animation: 150,
      ghostClass: "sortable-ghost",
      onEnd: (event) => {
        if (event.oldIndex !== event.newIndex) save(event.item, event.oldIndex);
      },
    });
  }

  document.addEventListener("keydown", (event) => {
    const handle = event.target.closest?.(".drag-handle");
    if (!handle || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) return;
    event.preventDefault();
    const item = handle.closest("[data-book-id]");
    const other = event.key === "ArrowUp" ? item.previousElementSibling : item.nextElementSibling;
    if (!other) return;
    const from = [...item.parentElement.children].indexOf(item);
    if (event.key === "ArrowUp") other.before(item);
    else other.after(item);
    handle.focus();
    save(item, from);
    const all = [...item.parentElement.children];
    document.getElementById("list-order-said").textContent = `Moved to place ${all.indexOf(item) + 1} of ${all.length}.`;
  });

  sortable(document);
  document.addEventListener("htmx:load", (event) => sortable(event.target));
});
