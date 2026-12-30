// Django's two-list picker names its search icons with aria-label on a bare span, which isn't allowed there: give them
// a role. It builds itself on load, so this runs just after.
window.addEventListener("load", () => setTimeout(() => {
  for (const icon of document.querySelectorAll(".selector .search-label-icon")) icon.setAttribute("role", "img");
}));
