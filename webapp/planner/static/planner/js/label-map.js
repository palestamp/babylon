/* The small week beside a schedule's form: its hours, as the form has them now. The hours of this schedule and of those it
   can exclude come from the server (`services/label_week.py`); those of a new one are the days and times you type. */
(() => {
  const { title, own, others } = JSON.parse(document.getElementById("label-map-data").textContent);
  const map = document.getElementById("label-map"), form = map.closest("form");
  const columns = map.querySelectorAll(".label-map-column");
  const DAY = 24 * 60;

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

  function draw() {
    const all = form.elements.all_time.checked;
    const given = own ?? typed();
    const stretches = all ? checked("outside").flatMap((pk) => others[pk] ?? []) : given;
    map.classList.toggle("all", all); // then the stretches are what is left out
    map.style.cssText = form.querySelector(".swatch:has(:checked)")?.getAttribute("style") ?? "";
    map.querySelector(".label-map-title").textContent = !all && own === null && given.length ? "Every week" : title;
    columns.forEach((column, day) => column.replaceChildren(...stretches.filter((each) => each[0] === day && each[1] < each[2]).map(([, begin, end]) => {
      const block = document.createElement("i");
      block.style.top = `${(begin / DAY) * 100}%`;
      block.style.height = `${((end - begin) / DAY) * 100}%`;
      return block;
    })));
  }

  form.addEventListener("input", draw);
  form.addEventListener("change", draw);
  draw();
})();
