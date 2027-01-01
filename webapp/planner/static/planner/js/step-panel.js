/* What you do to a step: its notes, its window, the exact time of a part, and how far you are. The week's dialog and a
   project's page share it (data: `planner/step_panel.py`, templates: `partials/step_*.html`). One editor is open at a
   time, and what you typed in it is never thrown away by something else: you save it or cancel it first. */
(() => {
  // the one editor open on the page: { dirty(), hold(), escape(), close() }
  const editors = {
    open: null,

    // something else is about to happen: true when an unsaved draft keeps it from happening
    held() {
      if (!this.open?.dirty()) return false;
      this.open.hold();
      return true;
    },

    close() {
      this.open?.close();
      this.open = null;
    },
  };
  window.PlannerEditors = editors;

  const MINUTE = 60000;
  // moments as the planner's clock says them, "2027-01-02T10:00": compared as text, counted without any time zone
  const between = (from, to) => (Date.parse(`${to}Z`) - Date.parse(`${from}Z`)) / MINUTE;
  const later = (from, minutes) => new Date(Date.parse(`${from}Z`) + minutes * MINUTE).toISOString().slice(0, 16);
  const starts = (date, time) => (date ? `${date}T${time || "00:00"}` : "");
  const ends = (date, time) => (!date ? "" : time ? `${date}T${time}` : later(`${date}T00:00`, 24 * 60));
  const latest = (...moments) => moments.filter(Boolean).sort().at(-1) || "";
  const earliest = (...moments) => moments.filter(Boolean).sort()[0] || "";
  const whole = (text) => (/^\d+$/.test(String(text).trim()) ? Number(text) : NaN);

  function hm(minutes) {
    const hours = Math.floor(minutes / 60), rest = minutes % 60;
    if (!hours) return `${rest} min`;
    return rest ? `${hours} h ${String(rest).padStart(2, "0")} min` : `${hours} h`;
  }

  // what a part at `start` for `minutes` runs into: its step's window, which is then said before anything is changed
  function conflicts(step, start, minutes) {
    const limits = step.window || {};
    const end = later(start, minutes);
    const due = limits.inherited?.tighter ? limits.inherited : limits.deadline && { ...limits.deadline, whose: "the deadline" };
    return {
      early: limits.start && start < limits.start.at ? limits.start : null,
      project: limits.project_start && start < limits.project_start.at ? limits.project_start : null,
      late: due && end > due.at ? due : null,
    };
  }
  editors.conflicts = conflicts;

  const stepPanel = (step) => {
    const mine = {}; // who has the editor open
    let root = null; // ($root is lost to a button that is taken away by its own click)
    return {
      step,
      editor: "", // "notes", "window", "fix" or "log"
      draft: {},
      untouched: "", // the draft as it was when the editor opened
      errors: {}, // what the server said, by field
      held: false,

      init() { root = this.$el; },

      drafts: {
        notes: () => ({ notes: step.description || "" }),
        window: () => ({
          from: step.window.start?.date || "", at: step.window.start?.time || "",
          due: step.window.deadline?.date || "", by: step.window.deadline?.time || "",
        }),
        fix: () => ({ date: step.planned.fix.date, time: step.planned.fix.time, minutes: step.planned.fix.minutes, resize: Boolean(step.planned.fix.done) }),
        log: () => ({ total: "", minutes: worked(step.finish.log), resume: "hour" }),
      },

      get dirty() {
        return Boolean(this.editor) && JSON.stringify(this.draft) !== this.untouched;
      },

      edit(name) {
        if (editors.held()) return;
        editors.close();
        this.draft = this.drafts[name]();
        this.untouched = JSON.stringify(this.draft);
        this.errors = {};
        this.held = false;
        this.editor = name;
        editors.open = {
          mine,
          dirty: () => this.dirty,
          hold: () => this.hold(),
          escape: () => this.escape(),
          close: () => { this.editor = ""; },
        };
        this.$nextTick(() => this.form()?.querySelector("textarea, input:not([type=hidden])")?.focus());
      },

      cancel() {
        const name = this.editor;
        if (editors.open?.mine === mine) editors.open = null;
        this.editor = "";
        this.$nextTick(() => root.querySelector(`[data-edit='${name}']`)?.focus());
      },

      // Escape: as good as "Cancel", unless something would be lost
      escape() {
        if (!editors.held()) this.cancel();
      },

      hold() {
        this.held = true;
        this.$nextTick(() => this.form()?.querySelector(".step-held")?.scrollIntoView({ block: "nearest" }));
      },

      form() {
        return root.querySelector(`form[data-editor='${this.editor}']`);
      },

      // the answer to a save that was refused: the draft stays
      refused(errors) {
        this.errors = errors;
        this.$nextTick(() => this.form()?.querySelector("[aria-invalid=true]")?.focus());
      },

      typed() {
        this.errors = {};
        this.held = false;
      },

      destroy() {
        if (editors.open?.mine === mine) editors.open = null;
      },

      clear(date, time, first) {
        this.draft[date] = this.draft[time] = "";
        this.typed();
        this.$refs[first].focus();
      },

      // --- what the fields of each editor come to, while you type

      get bounds() {
        const { from, at, due, by } = this.draft, limits = step.window;
        const start = starts(from, at), deadline = ends(due, by);
        const wrong = { start: "", deadline: "" }, warnings = [];
        if (at && !from) wrong.start = "Enter a date as well.";
        if (by && !due) wrong.deadline = "Enter a date as well.";
        else if (start && deadline && deadline <= start) wrong.deadline = "The deadline must be after the earliest start.";
        const inherited = limits.inherited && (!deadline || limits.inherited.at < deadline) ? limits.inherited : null;
        if (!wrong.start && !wrong.deadline) {
          const closes = earliest(deadline, limits.inherited?.at);
          const opens = latest(start, limits.project_start?.at, limits.now);
          if (closes && closes <= limits.now) warnings.push("This deadline has passed.");
          else if (closes && closes <= opens) warnings.push(`${inherited ? `${inherited.said}, before` : "The deadline is before"} the work can start.`);
          else if (closes && between(opens, closes) < limits.left) warnings.push(`Only ${hm(between(opens, closes))} available. This step requires ${limits.left_said}.`);
          else if (closes && limits.finish > closes) warnings.push(`The current plan finishes after ${inherited ? inherited.whose : "this deadline"}.`);
          const released = start && start !== limits.start?.at ? (limits.pins || []).filter((pin) => pin.at < start) : [];
          if (released.length) warnings.push(`Saving will remove the fixed ${released.length === 1 ? "time" : "times"} at ${released.map((pin) => pin.said).join(", ")}. The planner will reschedule this work.`);
        }
        return { start: wrong.start || this.errors.start || "", deadline: wrong.deadline || this.errors.deadline || "", blocked: Boolean(wrong.start || wrong.deadline), inherited, warnings };
      },

      get exact() {
        const { date, time, resize } = this.draft, given = step.planned.fix;
        const minutes = resize ? whole(this.draft.minutes) : given.minutes;
        if (!date || !time || !(minutes > 0)) return { said: "", wrong: "", warnings: [], resized: false };
        const start = `${date}T${time}`, end = later(start, minutes);
        const days = Math.round(between(`${date}T00:00`, `${end.slice(0, 10)}T00:00`) / (24 * 60));
        const day = days > 1 ? ` ${days} days later` : days ? " the next day" : "";
        const said = [`Ends at ${end.slice(11)}${day}.`];
        const more = minutes - given.minutes;
        if (more && !given.done) said.push(`The estimated duration of this step will change from ${hm(given.estimate)} to ${hm(Math.max(given.estimate + more, 1))}.`);
        if (more && given.done && given.open) said.push(`The remaining work will ${more > 0 ? "decrease" : "increase"} by ${hm(Math.abs(more))}.`);
        const warnings = [];
        let wrong = "";
        if (!given.done) {
          const { early, project, late } = conflicts(step, start, minutes);
          if (early) wrong = "This is before the earliest start. Edit the step's dates first.";
          else if (project) warnings.push(`${project.said}.`);
          if (late) warnings.push(`This block will finish ${hm(between(late.at, end))} after ${late.whose}.`);
        }
        return { said: said.join(" "), wrong, warnings, resized: more !== 0 };
      },

      get amount() {
        const given = step.finish.log;
        if (given.unit) {
          if (this.draft.total === "") return { said: "", wrong: "", finishes: false };
          const total = whole(this.draft.total);
          if (!(total > given.before && total <= given.total)) return { said: "", wrong: `Enter a total from ${given.before + 1} to ${given.total}.`, finishes: false };
          const finishes = total === given.total;
          return { said: `${total - given.before} more ${given.unit} · ${finishes ? "Step completed" : `${given.total - total} remaining`}`, wrong: "", finishes };
        }
        const minutes = whole(this.draft.minutes);
        if (!(minutes >= 5 && minutes <= given.minutes - 5)) return { said: "", wrong: `Enter a number from 5 to ${given.minutes - 5} minutes.`, finishes: false };
        return { said: `${hm(minutes)} worked · ${hm(given.left - minutes)} remaining`, wrong: "", finishes: false };
      },
    };
  };

  // minutes to start from: how long it has been going on, else about half of the part
  function worked({ minutes, start }) {
    if (!minutes) return "";
    const gone = Math.floor((Date.now() - Date.parse(start)) / MINUTE);
    return gone >= 5 && gone <= minutes - 5 ? gone : Math.min(minutes - 5, Math.max(5, Math.round(minutes / 10) * 5));
  }

  document.addEventListener("alpine:init", () => {
    Alpine.data("stepPanel", stepPanel);
    // on a project's page: a step's data by its key, and what it shows is built once the line is opened
    Alpine.data("stepLine", (pk) => ({
      opened: false,
      panel: JSON.parse(document.getElementById("step-panels").textContent)[pk],
      init() { this.opened = this.$el.open; }, // a link to the step may have opened it already
    }));
  });

  // a link, another form or leaving the page would take the draft with it
  document.addEventListener("click", (event) => {
    const link = event.target.closest?.("a[href]");
    if (!link || link.target === "_blank" || event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
    if (!editors.held()) return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
  document.addEventListener("submit", (event) => {
    if (event.target.dataset.editor !== undefined || !editors.held()) return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
  window.addEventListener("beforeunload", (event) => {
    if (editors.open?.dirty()) event.preventDefault();
  });
})();
