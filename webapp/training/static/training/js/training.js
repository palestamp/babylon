// The session page. Numbers typed but not ticked live only in the page, so its actions change no more than they must.

// Fill what is still empty with last time's numbers: what was typed stays, and nothing is saved.
window.useLast = (button) => {
  const form = button.closest("form");
  for (const name of ["weight", "reps"]) {
    if (form.elements[name].value === "") form.elements[name].value = button.dataset[name];
  }
};

// Sets are numbered in the page's order, which changes when one is removed.
document.addEventListener("htmx:afterSettle", () => {
  for (const list of document.querySelectorAll(".training-session-sets")) {
    list.querySelectorAll(":scope > .training-set").forEach((row, index) => {
      const number = index + 1;
      row.querySelector(".training-set-number").textContent = number;
      for (const element of row.querySelectorAll("[aria-label]")) {
        element.setAttribute("aria-label", element.getAttribute("aria-label").replace(/(set) \d+/i, `$1 ${number}`));
      }
    });
  }
});

// A set saved: the other exercises whose sets are all done fold to a line (its own stays, with its undo in reach), and
// what you were tapping stays where it was on the screen.
document.addEventListener("htmx:afterSettle", (event) => {
  const card = event.target.closest?.(".training-set-done")?.closest(".training-card");
  if (!card) return;
  const top = card.getBoundingClientRect().top;
  for (const other of document.querySelectorAll("#session-cards > .training-card:not(.training-card-skipped)")) {
    const rows = [...other.querySelectorAll(".training-set")];
    const finished = rows.length && rows.every((row) => row.matches(".training-set-done"));
    const correcting = rows.some((row) => row.querySelector("form").offsetParent);
    if (other === card || !finished || correcting || !other.querySelector(".training-fold")) continue;
    window.Alpine.$data(other).folded = true;
    other.classList.add("training-card-folded"); // now, not at Alpine's next tick, to measure
  }
  window.scrollBy({ top: card.getBoundingClientRect().top - top, behavior: "instant" });
});

// Finishing waits for saves on their way, and doesn't happen if one fails (the failure is said on the page).
let saving = 0;
let finishing = null;
document.addEventListener("htmx:beforeRequest", () => {
  saving += 1;
});
document.addEventListener("htmx:afterRequest", (event) => {
  saving -= 1;
  if (!event.detail.successful) finishing = null;
  // (a moment later: a queued request starts as the one before it ends)
  setTimeout(() => {
    if (saving || !finishing) return;
    const form = finishing;
    finishing = null;
    form.requestSubmit();
  });
});
window.finishWhenSaved = (event, question) => {
  if (saving) {
    event.preventDefault();
    finishing = event.target;
  } else if (!window.confirm(question)) {
    event.preventDefault();
  }
};

// The workout editor: put its cards in the order the server says, moving them so that open editors stay as they are.
document.addEventListener("training-plan-order", (event) => {
  const list = document.getElementById("planned-cards");
  const order = event.detail.order.map((pk) => `planned-${pk}`);
  // (after the swap that came with it)
  setTimeout(() => {
    if (order.some((id) => !document.getElementById(id))) return window.location.reload(); // added elsewhere
    const focused = document.activeElement;
    for (const card of [...list.children]) if (!order.includes(card.id)) card.remove();
    order.forEach((id, index) => {
      const card = document.getElementById(id);
      if (list.children[index] !== card) list.insertBefore(card, list.children[index]);
      card.querySelector(".training-row-place").textContent = index + 1;
      card.querySelector("[data-move=up]").disabled = index === 0;
      card.querySelector("[data-move=down]").disabled = index === order.length - 1;
    });
    if (focused && focused.isConnected && !focused.disabled) focused.focus();
    return null;
  });
});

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
    roles: {},
    init() {
      this.roles = { ...readJson(seedId) };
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
    // the exercise was added without redrawing the form: clear it, and know the name from now on
    added(name) {
      this.name = "";
      this.$el.closest("form").reset();
      this.names.push(name.toLowerCase());
    },
    get isNew() {
      const wanted = this.name.trim().replace(/\s+/g, " ").toLowerCase();
      return wanted !== "" && !this.names.includes(wanted);
    },
  }));

  // The rest timer. It keeps the moment the rest ends, not a count, so a locked phone or a reload loses nothing; that
  // moment stays on this phone, for this session only.
  const REST = "training-rest";
  const FORGOTTEN = 10 * 60 * 1000; // a rest that ended longer ago isn't shown again
  window.Alpine.data("restTimer", (session, rest) => ({
    rest, // the chosen seconds, as the select has them; "" is off
    end: 0, // in ms; 0 is no timer
    set: null,
    name: "",
    left: 0, // seconds
    init() {
      try {
        const kept = JSON.parse(localStorage.getItem(REST));
        if (kept?.session === session && kept.end > Date.now() - FORGOTTEN) Object.assign(this, kept.timer, { end: kept.end });
      } catch {
        // no storage, or not ours: no timer
      }
      this.tick();
      setInterval(() => this.tick(), 250);
    },
    tick() {
      if (this.end) this.left = Math.ceil((this.end - Date.now()) / 1000);
    },
    get clock() {
      return `${Math.floor(this.left / 60)}:${String(this.left % 60).padStart(2, "0")}`;
    },
    keep(end) {
      this.end = end;
      this.tick();
      try {
        if (end) localStorage.setItem(REST, JSON.stringify({ session, end, timer: { set: this.set, name: this.name } }));
        else localStorage.removeItem(REST);
      } catch {
        // it still runs while the page is open
      }
    },
    start({ set, name }) {
      if (!this.rest) return;
      Object.assign(this, { set, name });
      this.keep(Date.now() + this.rest * 1000);
    },
    // more after the end is a rest from now
    adjust(seconds) {
      this.keep(Math.max(this.end, Date.now()) + seconds * 1000);
    },
    stop() {
      this.keep(0);
    },
    undone(set) {
      if (set === this.set) this.stop();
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
