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

  // An exercise's muscles in the catalogue: {muscle: "primary" | "secondary"}, local until Save posts them.
  // A tap cycles a muscle off -> primary -> secondary -> off.
  const NEXT_ROLE = { off: "primary", primary: "secondary", secondary: "off" };
  window.Alpine.data("muscleEditor", (seedId) => ({
    seed: readJson(seedId),
    roles: {},
    init() {
      this.reset();
    },
    reset() {
      this.roles = { ...this.seed };
    },
    cycle(muscle) {
      const next = NEXT_ROLE[this.roles[muscle] || "off"];
      if (next === "off") {
        delete this.roles[muscle];
      } else {
        this.roles[muscle] = next;
      }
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
