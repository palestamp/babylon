/* The week's one dialog: which block is open, its data (`planner/dialogs.py`), and where the focus goes. */
document.addEventListener("alpine:init", () => {
  Alpine.data("plannerWeek", () => ({
    selected: null,
    opener: null,

    init() {
      // a link to a part (?start=…#part-<pk>) opens its dialog; a reload then shows the week alone
      this.$nextTick(() => {
        const part = location.hash.match(/^#part-(\d+)$/);
        if (!part) return;
        history.replaceState(history.state, "", location.pathname + location.search);
        this.$root.querySelector(`.week-event[data-part='${part[1]}']`)?.click();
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
      if (!this.selected) return;
      this.selected = null;
      this.$nextTick(() => this.$root.querySelector(`[data-block='${this.opener}']`)?.focus({ preventScroll: true }));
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

  // "Partly done…": in minutes, or in the step's own unit, worth its share of the minutes left (like `services/amounts.py`)
  Alpine.data("partlyDone", (finish) => ({
    open: false,
    done: "",

    get worth() {
      const { left } = finish;
      const n = Number(this.done);
      if (!left || !Number.isInteger(n) || n < 1 || n > left.amount) return "";
      if (n === left.amount) return "finishes the step";
      return `≈ ${Math.max(5, Math.min(left.minutes - 5, Math.round((left.minutes * n) / left.amount)))} min`;
    },

    show() {
      if (finish.left) {
        this.done = "";
        this.open = true;
        this.$nextTick(() => this.$refs.amount.focus());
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
