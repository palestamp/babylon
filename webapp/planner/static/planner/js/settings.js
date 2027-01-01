/* The settings page follows what you type: what a value does, the example of energy and rest, and a warning before history
   is deleted. The texts are the server's (`services/config.py`), on each row as data. */
(() => {
  const form = document.getElementById("planner-settings");
  const rows = Object.fromEntries([...form.querySelectorAll(".setting-row")].map((row) => [row.dataset.setting, row]));
  const input = (row) => row.querySelector("input[type=number]");
  const unbounded = (row) => Boolean(row.querySelector("input[type=checkbox]")?.checked);

  // the value a row stands for: blank is the default; null when it has no bound, or isn't a number yet
  function value(row) {
    if (unbounded(row)) return null;
    const typed = input(row).value.trim();
    if (!typed && input(row).validity.badInput) return null;
    const number = Number(typed || row.dataset.default);
    return number === Number(row.dataset.unbounded) || !Number.isInteger(number) ? null : number;
  }

  // whether it stands for the default, which then needs no mention
  function usual(row) {
    const typed = input(row).value.trim();
    if (!unbounded(row) && !typed) return !input(row).validity.badInput;
    return Number(unbounded(row) ? row.dataset.unbounded : typed) === Number(row.dataset.default);
  }

  const counted = (number, one) => `${number} ${one}${number === 1 ? "" : "s"}`;
  function hm(minutes) {
    const hours = Math.floor(minutes / 60), rest = minutes % 60;
    if (!hours) return `${rest} min`;
    return rest ? `${hours} h ${String(rest).padStart(2, "0")} min` : `${hours} h`;
  }

  function hint(row) {
    const { help, helpZero, helpUnbounded, unit } = row.dataset, now = value(row);
    if (now === null) return helpUnbounded ?? (help.includes("{value}") ? null : help);
    if (now === 0 && helpZero !== undefined) return helpZero;
    return help.replace("{value}", counted(now, unit));
  }

  function follow() {
    for (const row of Object.values(rows)) {
      input(row).disabled = unbounded(row);
      row.querySelector("[data-usual]").hidden = usual(row);
      const said = hint(row);
      if (said !== null) row.querySelector("[data-hint]").textContent = said;
    }
    const perHour = value(rows.rest_minutes_per_hour), longest = value(rows.max_rest_minutes);
    if (perHour !== null && longest !== null) {
      for (const line of form.querySelectorAll("tr[data-minutes]")) {
        const earned = 5 * Math.ceil((Number(line.dataset.minutes) * perHour) / 60 / 5);
        line.querySelector("[data-rest]").textContent = hm(Math.min(earned, longest));
      }
    }
    const daily = rows.max_daily_minutes, budget = value(daily);
    if (budget !== null || unbounded(daily)) {
      for (const line of form.querySelectorAll("tr[data-minutes]")) {
        const used = Number(line.dataset.minutes), over = budget !== null && used > budget;
        line.querySelector("[data-energy]").textContent =
          budget === null ? `${hm(used)} · Unlimited` : `${hm(used)} / ${budget ? hm(budget) : "0 h"}`;
        line.querySelector("[data-over]").textContent = over ? `· ${hm(used - budget)} over` : "";
      }
    }
    const history = rows.history_days, kept = Number(history.dataset.saved), keep = value(history);
    const forever = String(kept) === history.dataset.unbounded;
    document.getElementById("history-warning").hidden = !(keep > 0 && (forever || keep < kept));
  }

  form.addEventListener("input", follow);
  form.addEventListener("change", follow);
  form.addEventListener("submit", (event) => {
    const question = event.submitter?.dataset.confirm;
    if (question && !window.confirm(question)) event.preventDefault();
  });
  follow();
})();
