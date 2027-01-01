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

  // a length in a sentence: "45 minutes", "1 hour 30 minutes"
  const counted = (number, one) => `${number} ${one}${number === 1 ? "" : "s"}`;
  function lasting(minutes) {
    const hours = Math.floor(minutes / 60), rest = minutes % 60;
    return [hours && counted(hours, "hour"), (rest || !hours) && counted(rest, "minute")].filter(Boolean).join(" ");
  }
  editors.lasting = lasting;

  // "Tuesday 12 January"
  const dayOf = (moment) => new Date(`${moment.slice(0, 10)}T00:00Z`)
    .toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).replace(",", "");
  editors.dayOf = dayOf;

  // what fixing a part there would run into, as the server knows the plan; nothing when it can't be asked
  async function preview(address, start, minutes) {
    try {
      const response = await fetch(`${address}?${new URLSearchParams({ start, minutes })}`, { credentials: "same-origin" });
      return response.ok ? (await response.json()).warnings : [];
    } catch (error) {
      return [];
    }
  }
  editors.preview = preview;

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
      editor: "", // "about", "fix" or "log"
      draft: {},
      untouched: "", // the draft as it was when the editor opened
      errors: {}, // what the server said, by field
      held: false,
      previews: [], // of the exact time in the editor: what it would run into

      init() {
        root = this.$el;
        let asked = 0, wait = null;
        this.$watch("draft", () => {
          clearTimeout(wait);
          const mark = ++asked, fix = step.planned?.fix;
          if (this.editor !== "fix" || !fix?.preview || !this.dirty || !this.exact.start) {
            this.previews = [];
            return;
          }
          const { start, minutes } = this.exact;
          wait = setTimeout(async () => {
            const warnings = await preview(fix.preview, start, minutes);
            if (mark === asked) this.previews = warnings; // (else something else was typed meanwhile)
          }, 250);
        });
      },

      drafts: {
        about: () => ({ // (a completed step has no window)
          notes: step.description || "",
          from: step.window?.start?.date || "", at: step.window?.start?.time || "",
          due: step.window?.deadline?.date || "", by: step.window?.deadline?.time || "",
        }),
        fix: () => ({ date: step.planned.fix.date, time: step.planned.fix.time, minutes: step.planned.fix.minutes, resize: Boolean(step.planned.fix.done) }),
        log: () => ({ total: "", minutes: worked(step.finish.log), resume: "hour" }),
      },

      // the block that is completed on its own line, in a list of several
      get listed() {
        return step.upcoming?.find((part) => part.complete);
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
        this.previews = [];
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
          const whose = inherited ? inherited.whose : "this deadline";
          if (closes && closes <= limits.now) warnings.push("This deadline has passed.");
          else if (closes && closes <= opens) warnings.push(`${whose[0].toUpperCase()}${whose.slice(1)} is before the earliest start.`);
          else if (closes && between(opens, closes) < limits.left) {
            const room = between(opens, closes), there = `${room === 1 || room === 60 ? "is" : "are"} only ${lasting(room)}`;
            warnings.push(`There ${there} ${opens === limits.now ? `left before ${whose}` : "between these dates"}. This step requires ${lasting(limits.left)}.`);
          } else if (closes && limits.finish > closes) warnings.push(`The projected finish is after ${whose}.`);
          const released = start && start !== limits.start?.at ? (limits.pins || []).filter((pin) => pin.at < start) : [];
          const times = released.map((pin) => pin.said).join(" and ");
          if (released.length === 1) warnings.push(`Saving will remove the fixed time of the block ${times}. The planner will reschedule it.`);
          else if (released.length) warnings.push(`Saving will remove the fixed times of the blocks ${times}. The planner will reschedule them.`);
        }
        return { start: wrong.start || this.errors.start || "", deadline: wrong.deadline || this.errors.deadline || "", blocked: Boolean(wrong.start || wrong.deadline), inherited, warnings };
      },

      get exact() {
        const { date, time, resize } = this.draft, given = step.planned.fix;
        const minutes = resize ? whole(this.draft.minutes) : given.minutes;
        if (!date || !time || !(minutes > 0)) return { said: "", wrong: "", warnings: [], resized: false, start: "" };
        const start = `${date}T${time}`, end = later(start, minutes);
        const said = [end.slice(0, 10) === date ? `Ends at ${end.slice(11)}.` : `Ends on ${dayOf(end)} at ${end.slice(11)}.`];
        const more = minutes - given.minutes;
        if (more && !given.done) said.push(`The estimated duration of this step will ${more > 0 ? "increase" : "decrease"} from ${hm(given.estimate)} to ${hm(Math.max(given.estimate + more, 1))}.`);
        if (more && given.done && given.open) said.push(`The remaining work will ${more > 0 ? "decrease" : "increase"} by ${lasting(Math.abs(more))}.`);
        const warnings = [];
        let wrong = "";
        if (!given.done) {
          const { early, project, late } = conflicts(step, start, minutes);
          if (early) wrong = "This is before the earliest start. Edit the step's dates first.";
          else if (project) warnings.push(project.said);
          if (late) warnings.push(`This block will finish ${lasting(between(late.at, end))} after ${late.whose}.`);
        }
        return { said: said.join(" "), wrong, warnings, resized: more !== 0, start, minutes };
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
