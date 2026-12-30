// An answered card is swapped for the next one, and the button pressed goes with it: the keyboard goes on from the next
// card, or from the line that says it was the last. Focus that is elsewhere by then stays there.
document.addEventListener("htmx:afterSettle", (event) => {
  if (event.target.id !== "lexicon-review") return;
  if (document.activeElement && document.activeElement !== document.body) return;
  event.target.querySelector("summary, #lexicon-finished")?.focus();
});
