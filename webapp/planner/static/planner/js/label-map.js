/* The small week beside a form, as the form stands now. On a schedule's: its hours; those of this schedule and of those it
   can exclude come from the server (`services/label_week.py`), those of a new one are the days and times you type. On a
   project's: the hours of the schedule you choose, pale on the days the project leaves out. There are two weeks, each with its name above: the
   other one is a link. */
(() => {
  const { weeks } = JSON.parse(document.getElementById("label-map-data").textContent);
  const map = document.getElementById("label-map"), form = map.closest("form");
  const columns = map.querySelectorAll(".label-map-column");
  const days = map.querySelectorAll(".label-map-day");
  const names = map.querySelectorAll(".label-map-head button");
  const DAY = 24 * 60;
  let shown = 0; // which of the weeks

  const checked = (name) => [...form.querySelectorAll(`[name=${name}]:checked`)].map((box) => box.value);
  function minutes(name) {
    const [, hour, minute] = /^(\d{1,2}):(\d{2})/.exec(form.elements[name].value) ?? [];
    return hour === undefined ? null : Number(hour) * 60 + Number(minute);
  }

  // every week the same: what runs past midnight is there the next morning, also from Sunday to Monday
  function typed() {
    const from = minutes("time_start"), until = minutes("time_end");
    if (from === null || until === null) return [];
    return checked("weekdays").map(Number).flatMap((day) => until > from
      ? [[day, from, until]]
      : [[day, from, DAY], [(day + 1) % 7, 0, until]]);
  }

  // `all`: any time, and the stretches are what is left out of it
  function edited({ title, own, others }) {
    const all = form.elements.all_time.checked;
    const given = own ?? typed();
    return {
      all,
      stretches: all ? checked("outside").flatMap((pk) => others[pk] ?? []) : given,
      style: form.querySelector(".swatch:has(:checked)")?.getAttribute("style") ?? "",
      title: !all && own === null && given.length ? "Every week" : title,
    };
  }

  const chosen = ({ schedules }) => schedules[form.elements.label.value] ?? schedules[""];

  function draw() {
    const project = Boolean(weeks[0].schedules), read = project ? chosen : edited;
    const titles = weeks.map((week) => read(week).title);
    const same = titles[0] === titles[1]; // every week
    if (same) shown = 0;
    names.forEach((name, week) => {
      name.textContent = titles[week];
      name.hidden = same && week > 0;
      name.setAttribute("aria-pressed", String(week === shown));
    });
    const { all, stretches, style } = read(weeks[shown]);
    map.classList.toggle("all", all);
    map.style.cssText = style;
    if (project) {
      const used = checked("weekdays");
      days.forEach((day, index) => day.classList.toggle("unused", !used.includes(String(index))));
    }
    columns.forEach((column, day) => column.replaceChildren(...stretches.filter((each) => each[0] === day && each[1] < each[2]).map(([, begin, end]) => {
      const block = document.createElement("i");
      block.style.top = `${(begin / DAY) * 100}%`;
      block.style.height = `${((end - begin) / DAY) * 100}%`;
      return block;
    })));
  }

  names.forEach((name, week) => name.addEventListener("click", () => {
    shown = week;
    draw();
  }));
  form.addEventListener("input", draw);
  form.addEventListener("change", draw);
  draw();
})();
