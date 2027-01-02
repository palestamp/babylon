/* The times of an event in Edit event (`partials/event_times.html`). They are fields of its one form: a line may be closed
   over what you typed, and says that it isn't saved yet. Add time copies the blank line. */
(() => {
  const list = () => document.querySelector(".event-times");

  // what a line would send, to compare with what it held at first
  const held = (line) => JSON.stringify([...line.querySelectorAll("input[name], select[name]")]
    .map((field) => [field.name, field.type === "checkbox" ? field.checked : field.value]));

  document.addEventListener("alpine:init", () => {
    Alpine.data("eventTime", (kind, unsaved, deleted) => {
      const already = unsaved; // a new line, or one of a form that was refused
      let line = null, first = "";
      return {
        kind, // for `repeat.js`
        unsaved,
        deleted,
        init() {
          line = this.$el;
          first = held(line);
        },
        look() {
          this.unsaved = already || held(line) !== first;
        },
      };
    });
  });

  // --- a new time

  document.addEventListener("click", (event) => {
    if (event.target.closest("#time-add")) {
      let number = 1;
      while (document.getElementById(`time-new-${number}`)) number++;
      const blank = document.getElementById("time-blank-line").innerHTML.replaceAll("time-blank", `time-new-${number}`);
      list().insertAdjacentHTML("beforeend", blank);
      list().lastElementChild.querySelector("input:not([type=hidden])").focus();
    } else if (event.target.closest("[data-remove-time]")) {
      event.target.closest("li").remove();
      document.getElementById("time-add").focus();
    }
  });

  // --- a line that must be seen: a link leads to it, or a field of it is wrong

  const open = (line) => {
    const details = line?.querySelector(":scope > details");
    if (details) details.open = true;
  };
  const openLinked = () => open(document.getElementById(location.hash.slice(1)));
  openLinked();
  window.addEventListener("hashchange", openLinked);
  list().addEventListener("invalid", (event) => open(event.target.closest("li")), true); // (or it couldn't be shown)

  // --- leaving with a time that isn't saved

  let leaving = false; // on purpose: Save changes, Cancel or Delete event
  const form = list().closest("form");
  form.addEventListener("submit", () => { leaving = true; });
  form.querySelector(".planner-form-end").addEventListener("click", (event) => { if (event.target.closest("a")) leaving = true; });
  document.addEventListener("htmx:beforeOnLoad", () => { leaving = true; });
  window.addEventListener("beforeunload", (event) => {
    if (!leaving && list().querySelector(".is-unsaved")) event.preventDefault();
  });
  window.addEventListener("pageshow", () => { leaving = false; }); // (back to it)
})();
