/* The week's one dialog: which block is open, its data (`planner/dialogs.py`), and where the focus goes. */
document.addEventListener("alpine:init", () => {
  Alpine.data("plannerWeek", () => ({
    selected: null,
    opener: null,
    todayView: false, // on a phone: the Today list rather than the week
    adding: null, // what is being added: {kind, date, time, minutes, title, projects}

    // open the short form of a new event, project or step; `given` says its kind, and for an event maybe when
    add(given) {
      if (window.PlannerWeek.saving) return;
      this.selected = null;
      this.adding = {
        date: document.getElementById("week-body").dataset.addDate, time: "09:00", minutes: 60, title: "",
        projects: JSON.parse(document.getElementById("week-projects").textContent),
        ...given,
      };
    },

    // the full form, with what is typed so far
    get moreOptions() {
      const { kind, title, date, time, minutes } = this.adding;
      const query = kind === "project" ? { kind: "chain", title } : { title, start: `${date}T${time}`, minutes };
      return `${this.$root.dataset.newUrl}?${new URLSearchParams(query)}`;
    },

    showToday() {
      if (this.$root.querySelector(".week-today")) this.todayView = true;
      else location.assign(this.$root.dataset.weekUrl); // another week is shown: today is in this one
    },

    showWeek() {
      this.todayView = false;
      requestAnimationFrame(() => window.PlannerWeek.arrive()); // once the grid is on the screen
    },

    init() {
      this.todayView = Boolean(this.$root.dataset.todayFirst);
      // a link to a part (?start=…#part-<pk>) opens its dialog; a reload then shows the week alone
      this.$nextTick(() => {
        const part = location.hash.match(/^#part-(\d+)$/);
        if (!part) return;
        history.replaceState(history.state, "", location.pathname + location.search);
        this.$root.querySelector(`.week-event[data-part='${part[1]}'], .week-early[data-part='${part[1]}']`)?.click();
      });
    },

    open(id) {
      if (window.PlannerWeek.saving) return; // the week is about to be replaced
      if (this.selected?.id === id) return this.close();
      const stored = JSON.parse(document.getElementById("week-dialogs").textContent)[id];
      if (!stored) return;
      this.opener = id;
      this.selected = { ...stored, id };
    },

    close() {
      if (this.adding) {
        this.adding = null;
        this.$nextTick(() => document.getElementById("week-add").focus({ preventScroll: true }));
        return;
      }
      if (!this.selected) return;
      this.selected = null;
      this.$nextTick(() => window.PlannerWeek.blockOf(this.opener)?.focus({ preventScroll: true }));
    },

    // Tab stays inside the dialog
    keepFocus(event, dialog) {
      const reachable = [...dialog.querySelectorAll("a[href], button, input:not([type=hidden]), select, [tabindex]")]
        .filter((element) => !element.disabled && element.offsetParent !== null);
      const edge = event.shiftKey ? reachable[0] : reachable[reachable.length - 1];
      if (document.activeElement !== edge) return;
      event.preventDefault();
      reachable[event.shiftKey ? reachable.length - 1 : 0].focus();
    },
  }));

  // "Partly done…": in minutes, or as where you are now in the step's own unit (page 80 of 310), worth its share of the minutes left (like `services/amounts.py`)
  Alpine.data("partlyDone", (finish) => ({
    open: false,
    done: "",

    get worth() {
      const { left } = finish;
      if (!left) return "";
      if (this.done === "") return left.before ? `last time: ${left.before}` : "";
      const n = Number(this.done) - left.before; // done since last time
      if (!Number.isInteger(n) || n < 1 || n > left.amount) return "";
      if (n === left.amount) return "finishes the step";
      const since = left.before ? `${n} more, ` : "";
      return `${since}≈ ${Math.max(5, Math.min(left.minutes - 5, Math.round((left.minutes * n) / left.amount)))} min`;
    },

    show() {
      if (finish.left) {
        this.done = "";
        this.open = true;
        this.$nextTick(() => this.$refs.reached.focus());
        return;
      }
      const length = finish.minutes;
      const half = Math.min(length - 5, Math.max(5, Math.round((length * 0.5) / 5) * 5));
      const gone = Math.floor((Date.now() - Date.parse(finish.start)) / 60000);
      this.done = gone >= 5 && gone <= length - 5 ? gone : half;
      this.open = true;
    },
  }));
});
