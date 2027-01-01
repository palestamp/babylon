/* How often an event repeats, chosen in words: a common repeat by name, or "every 2 weeks on Mon and Thu". What is saved is
   an RFC 5545 rule, kept in the hidden field. A rule these fields can't say (the assistant may write one) stays as it is
   until you choose something else. */
document.addEventListener("alpine:init", () => {
  const DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];
  const UNITS = ["DAILY", "WEEKLY", "MONTHLY", "YEARLY"];

  /** What the fields show for a rule, or null when they can't say it. */
  function read(rule) {
    const { FREQ: unit, INTERVAL: every = "1", BYDAY: by = "", ...more } = Object.fromEntries(rule.split(";").map((part) => part.split("=")));
    if (Object.keys(more).length || !UNITS.includes(unit) || !/^[1-9]\d?$/.test(every)) return null;
    const said = { unit, every: Number(every), days: [], place: "", day: "MO" };
    if (!by) return said;
    if (unit === "WEEKLY") {
      const days = by.split(",");
      return days.every((day) => DAYS.includes(day)) ? { ...said, days } : null;
    }
    const [, place, day] = /^([1-4]|-1)([A-Z]{2})$/.exec(by) ?? [];
    return unit === "MONTHLY" && DAYS.includes(day) ? { ...said, place, day } : null;
  }

  Alpine.data("repeatPicker", () => ({
    repeat: "", // a rule offered by name, "custom", "other" (one the fields can't say) or "" for never
    unit: "WEEKLY", every: 1, days: [], place: "", day: "MO",
    other: "",
    start: "",

    init() {
      const date = this.$root.closest("form").elements.start_0;
      this.start = date.value;
      date.addEventListener("change", () => { this.start = date.value; });
      this.$nextTick(() => {
        if (!this.$refs.repeat) return; // a project, or an event that was made to happen once
        const rule = this.kind === "recurring" ? this.$refs.rule.value : "";
        const named = [...this.$refs.repeat.options].some((option) => option.value === rule);
        const said = named ? null : read(rule);
        if (said) Object.assign(this, said);
        else if (!named) this.other = rule;
        if (!this.other) this.$refs.other.remove();
        this.repeat = named ? rule : said ? "custom" : "other";
      });
    },

    choose() {
      if (this.repeat === "custom") {
        // goes on from what was chosen before
        Object.assign(this, read(this.$refs.rule.value) ?? read("FREQ=WEEKLY"));
        if (this.unit === "WEEKLY" && !this.days.length && this.startDay) this.days = [this.startDay];
        this.write();
      } else {
        this.$refs.rule.value = this.repeat === "other" ? this.other : this.repeat;
      }
      this.kind = this.repeat ? "recurring" : "single";
    },

    write() {
      const parts = [`FREQ=${this.unit}`];
      if (this.every > 1) parts.push(`INTERVAL=${this.every}`);
      if (this.unit === "WEEKLY" && this.days.length) parts.push(`BYDAY=${DAYS.filter((day) => this.days.includes(day))}`);
      if (this.unit === "MONTHLY" && this.place) parts.push(`BYDAY=${this.place}${this.day}`);
      this.$refs.rule.value = parts.join(";");
    },

    get startDay() {
      return this.start ? DAYS[(new Date(`${this.start}T12:00`).getDay() + 6) % 7] : "";
    },

    get hint() {
      if (this.unit === "WEEKLY") {
        if (!this.days.length) return "Leave all days unchecked to repeat on the weekday of the start date.";
        return this.startDay && !this.days.includes(this.startDay) ? "The first event is on the first selected day after the start date." : "";
      }
      const date = Number(this.start.slice(8));
      if (this.unit === "MONTHLY" && !this.place && date > 28) return `Months without a ${date}${date === 31 ? "st" : "th"} are skipped.`;
      return "";
    },
  }));
});
