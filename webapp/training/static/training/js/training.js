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

  // A check-in's photos: those the day has (the seed) and those just chosen, each showing one view. The chosen files stay
  // in the file input, in the order of their tiles, so that the form posts them with their `views`.
  const VIEWS = ["front", "side", "back"];
  window.Alpine.data("photoPicker", (seedId) => ({
    shown: readJson(seedId).filter((photo) => photo.view).map((photo) => ({ ...photo, key: `kept-${photo.pk}`, unseen: false, name: "" })),
    removed: readJson(seedId).filter((photo) => !photo.view).map((photo) => photo.pk),
    chosen: 0,
    taken: [], // views the chosen day has already
    init() {
      this.readTaken();
    },
    readTaken() {
      this.taken = document.getElementById("on-day")?.dataset.taken.split(" ").filter(Boolean) ?? [];
      for (const photo of this.shown) if (!photo.pk && this.taken.includes(photo.view)) photo.view = "";
    },
    choose() {
      for (const file of this.$refs.files.files) {
        const view = VIEWS.find((name) => !this.taken.includes(name) && !this.shown.some((photo) => photo.view === name)) || "";
        this.chosen += 1;
        this.shown.push({ key: `new-${this.chosen}`, file, src: URL.createObjectURL(file), name: file.name, view, unseen: false });
      }
      this.keepFiles();
    },
    // a view another photo has: the two trade
    assign(photo, view) {
      const other = this.shown.find((one) => one.key !== photo.key && one.view === view);
      if (view && other) other.view = photo.view;
      photo.view = view;
    },
    remove(photo) {
      if (photo.pk) this.removed.push(photo.pk);
      else URL.revokeObjectURL(photo.src);
      this.shown = this.shown.filter((one) => one.key !== photo.key);
      this.keepFiles();
    },
    keepFiles() {
      const files = new DataTransfer();
      for (const photo of this.shown) if (!photo.pk) files.items.add(window.Alpine.raw(photo).file);
      this.$refs.files.files = files.files;
    },
  }));

  // A chart of the stats page: says the value nearest to the pointer, or stepped to with the arrow keys; the latest
  // otherwise.
  window.Alpine.data("chart", (marksId) => ({
    marks: readJson(marksId),
    at: null,
    get text() {
      return this.marks[this.at ?? this.marks.length - 1].text;
    },
    get x() {
      return this.at === null ? 0 : this.marks[this.at].x;
    },
    point(event) {
      const box = this.$refs.plot.getBoundingClientRect();
      const x = ((event.clientX - box.left) / box.width) * 100;
      const far = this.marks.map((mark) => Math.abs(mark.x - x));
      this.at = far.indexOf(Math.min(...far));
    },
    leave(event) {
      if (event.pointerType === "mouse") this.at = null; // a finger leaves when it lifts: keep what it pointed at
    },
    step(by) {
      const last = this.marks.length - 1;
      this.at = Math.min(last, Math.max(0, (this.at ?? last + (by < 0 ? 1 : 0)) + by));
    },
  }));
});
