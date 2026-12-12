// Training's Alpine components. Loaded before Alpine (not deferred) so they exist when it starts.
document.addEventListener("alpine:init", () => {
  const readJson = (id) => JSON.parse(document.getElementById(id).textContent);

  // An exercise card of the workout editor. Its set rows are local, unsaved state until Save posts the card
  // (HTMX swaps the card the server sends back); Cancel puts back what was saved.
  window.Alpine.data("setEditor", (seedId, editing) => ({
    editing,
    seed: readJson(seedId),
    rows: [],
    init() {
      this.reset();
    },
    reset() {
      this.rows = this.seed.map((row) => ({ ...row }));
    },
    cancel() {
      this.reset();
      this.editing = false;
    },
    add() {
      const last = this.rows[this.rows.length - 1] || { type: "working", min: 8, max: 12 };
      this.rows.push({ ...last });
    },
    remove(index) {
      this.rows.splice(index, 1);
    },
  }));

  // The "add exercise" form: a name not in the catalogue asks what kind of exercise it is.
  window.Alpine.data("exercisePicker", (namesId) => ({
    name: "",
    names: readJson(namesId).map((name) => name.toLowerCase()),
    get isNew() {
      const wanted = this.name.trim().replace(/\s+/g, " ").toLowerCase();
      return wanted !== "" && !this.names.includes(wanted);
    },
  }));
});
