/* The week's one dialog: which block is open, its data (`planner/dialogs.py`), and where the focus goes. */
document.addEventListener("alpine:init", () => {
  // the budget of a day in its head: what the one you type would mean. `fixed`: minutes that stay whatever it is
  Alpine.data("dayBudget", (fixed) => ({
    minutes: "",
    unlimited: false,

    init() {
      this.minutes = this.$el.dataset.minutes;
      this.unlimited = this.minutes === "";
    },

    get said() {
      const typed = String(this.minutes ?? "").trim();
      if (this.unlimited || !/^\d+$/.test(typed)) return "";
      const budget = Number(typed), { lasting } = window.PlannerEditors, said = [];
      if (!budget) said.push("The planner won't schedule draining work automatically on this day. Fixed activities will remain.");
      if (fixed > budget) said.push(`Fixed activities already account for ${lasting(fixed)}. Your budget will be exceeded by ${lasting(fixed - budget)}.`);
      return said.join(" ");
    },
  }));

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
      this.opener = stored.within ?? id; // (one of several hours has no block of its own)
      this.selected = { ...stored, id };
    },

    close() {
      if (this.adding) {
        this.adding = null;
        this.$nextTick(() => document.getElementById("week-add").focus({ preventScroll: true }));
        return;
      }
      if (!this.selected || window.PlannerEditors.held()) return; // (an unsaved draft is saved or cancelled first)
      this.selected = null;
      this.$nextTick(() => window.PlannerWeek.blockOf(this.opener)?.focus({ preventScroll: true }));
    },

    // Tab stays inside the dialog
    keepFocus(event, dialog) {
      const reachable = [...dialog.querySelectorAll("a[href], button, input:not([type=hidden]), select, textarea, [tabindex]")]
        .filter((element) => !element.disabled && element.offsetParent !== null);
      const edge = event.shiftKey ? reachable[0] : reachable[reachable.length - 1];
      if (document.activeElement !== edge) return;
      event.preventDefault();
      reachable[event.shiftKey ? reachable.length - 1 : 0].focus();
    },
  }));
});
