/* What comes of a step's duration, said while you type it: whether its blocks can be planned under the longest block the
   settings allow. The minimum is never undercut, so some durations can't be cut at all (`solver/layout.Bounds.shortest`). */
document.addEventListener("alpine:init", () => {
  /** What to say of `left` minutes of work, `held` of the step being done or fixed already: { trouble } or { note }. */
  function said({ left, held, split, minimum, maximum }) {
    const subject = held ? "What is left of this step" : "This step";
    if (!split) {
      return left > maximum
        ? { trouble: `${subject} is longer than the maximum block duration of ${maximum} minutes. Allow splitting or shorten the step.` }
        : {};
    }
    if (minimum > left + held) return { trouble: "The minimum block duration can't exceed the step duration." };
    const least = Math.min(minimum, maximum, left);
    if (left > Math.floor(left / least) * maximum) {
      const works = Math.floor(left / Math.ceil(left / maximum) / 5) * 5;
      const fix = works >= 5 ? `Set the minimum to ${works} or less.` : "Change the duration.";
      const sizes = least === maximum ? `exactly ${maximum}` : `${least} to ${maximum}`;
      return { trouble: `Your maximum block duration is ${maximum} minutes, and ${left} minutes can't be divided into blocks of ${sizes}, so ${subject.toLowerCase()} can't be fully scheduled. ${fix}` };
    }
    if (minimum > maximum) return { note: `Your maximum block duration is ${maximum} minutes, so every block will be ${maximum} minutes.` };
    if (!held && left < 2 * minimum) return { note: `This step stays one block of ${left} minutes: two blocks of at least ${minimum} would need ${2 * minimum}.` };
    return {};
  }

  Alpine.data("stepDuration", () => ({
    split: false,
    trouble: "",
    note: "",

    init() { this.look(); },

    look() {
      const field = (name) => this.$root.querySelector(`[name=${name}]`);
      const { max, held, done } = this.$root.dataset;
      const left = Number(field("duration_minutes").value) - Number(held);
      this.split = field("splittable").checked;
      const { trouble = "", note = "" } = done || left <= 0 ? {} : said({
        left, held: Number(held), split: this.split,
        minimum: Number(field("min_part_minutes").value) || Number(this.$root.dataset.min),
        maximum: Number(max) || Infinity,
      });
      Object.assign(this, { trouble, note });
    },
  }));
});
