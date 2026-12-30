// A form sent once isn't sent again by a second click or Enter. Coming back to the page with Back allows it again.
const sent = new Set();
document.addEventListener("submit", (event) => {
  if (event.defaultPrevented) return;
  if (sent.has(event.target)) event.preventDefault();
  sent.add(event.target);
});
window.addEventListener("pageshow", () => sent.clear());
