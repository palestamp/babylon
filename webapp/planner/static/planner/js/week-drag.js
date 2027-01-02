/* Dragging a block to another day or time, or its top or bottom edge to begin or end at another time (the other edge
   stays). The drop saves in the background (`week-save.js`). Held at the edge, the page turns. A mouse or pen drags at
   once; a finger scrolls the week, and drags only a block it was held still on. */
(() => {
  const week = window.PlannerWeek;
  const { root, grid, parsed, swap } = week;
  const DAY_START = 6 * 60, WEEK_SPAN = 18 * 60, SNAP = 5, THRESHOLD = 4, EDGE = 7, HOLD = 600;
  const TOUCH_HOLD = 400, TOUCH_SLOP = 10; // how long a finger is held to lift a block, and how far it may tremble
  const pad = (n) => String(n).padStart(2, "0");
  let drag = null;
  let held = false; // the finger on the screen has lifted a block: until the next touch it does nothing else

  // the rest a draining block of this length earns (the same rule as the planner's), shown as a strip under it
  function showRest(block, minutes) {
    let ghost = root.querySelector(".week-rest.ghost");
    const perHour = Number(grid().dataset.restPerHour), longest = Number(grid().dataset.maxRest);
    const rest = block.dataset.draining && perHour ? Math.min(Math.ceil((minutes * perHour) / 60 / SNAP) * SNAP, longest) : 0;
    if (!rest) { if (ghost) ghost.remove(); return; }
    if (!ghost) {
      ghost = document.createElement("div");
      ghost.className = "week-rest ghost";
      ghost.setAttribute("aria-hidden", "true");
      root.appendChild(ghost);
    }
    const box = block.getBoundingClientRect();
    const column = grid().querySelector(".week-col").getBoundingClientRect().height;
    ghost.style.setProperty("--series", getComputedStyle(block).getPropertyValue("--edge"));
    ghost.title = `${rest} min of rest before the next draining activity.`;
    Object.assign(ghost.style, { left: `${box.left}px`, top: `${box.bottom}px`, width: `${box.width}px`, height: `${(rest / WEEK_SPAN) * column}px` });
  }
  const hideRest = () => { root.classList.remove("busy"); root.querySelector(".week-rest.ghost")?.remove(); };
  const tip = () => root.querySelector(".week-drag-time");

  function target(event) {
    const cols = [...grid().querySelectorAll(".week-col")];
    const column = cols.find((c) => {
      const r = c.getBoundingClientRect();
      return event.clientX >= r.left && event.clientX < r.right;
    });
    if (!column) return null;
    const { height, top } = column.getBoundingClientRect();
    const slipped = drag.top === undefined ? 0 : top - drag.top; // another week's grid may begin higher or lower
    const minutes = Math.round(((event.clientY - drag.y - slipped) / height) * WEEK_SPAN / SNAP) * SNAP;
    const [date, clock] = drag.local.split("T");
    const [y, m, d] = date.split("-").map(Number);
    const [h, mi] = clock.split(":").map(Number);
    const moved = new Date(Date.UTC(y, m - 1, d, h, mi + minutes) + Date.parse(column.dataset.date) - Date.parse(drag.day));
    return {
      date: `${moved.getUTCFullYear()}-${pad(moved.getUTCMonth() + 1)}-${pad(moved.getUTCDate())}`,
      time: `${pad(moved.getUTCHours())}:${pad(moved.getUTCMinutes())}`,
    };
  }

  // --- dragging to another week: hold the block beside the days, or over "previous" / "next", and the page turns

  function turnTo(event) {
    const inside = (r) => event.clientX >= r.left && event.clientX <= r.right && event.clientY >= r.top && event.clientY <= r.bottom;
    const links = { previous: document.getElementById("week-previous"), next: document.getElementById("week-next") };
    for (const [way, link] of Object.entries(links)) if (inside(link.getBoundingClientRect())) return { way, link };
    const wrap = root.querySelector(".week-wrap"), cols = grid().querySelectorAll(".week-col");
    const first = cols[0].getBoundingClientRect(), last = cols[cols.length - 1].getBoundingClientRect();
    if (event.clientY < first.top || event.clientY > first.bottom) return null;
    if (event.clientX < first.left && wrap.scrollLeft <= 0) return { way: "previous", link: links.previous };
    const end = Math.min(last.right, window.innerWidth - 12);
    if (event.clientX >= end && last.right <= window.innerWidth + 1) return { way: "next", link: links.next };
    return null;
  }

  function watchEdge(event) {
    drag.last = event;
    const turn = turnTo(event);
    if (turn?.way === drag.way) return turn;
    clearTimeout(drag.timer);
    drag.way = turn?.way;
    if (turn) drag.timer = setTimeout(turnPage, HOLD);
    return turn;
  }

  async function turnPage() {
    const mine = drag;
    const turn = mine && turnTo(mine.last);
    if (!turn) return;
    try {
      const response = await fetch(turn.link.href, { credentials: "same-origin" });
      if (!response.ok) return;
      const page = await parsed(response);
      if (drag !== mine) return; // dropped meanwhile
      lift();
      swap(page, response.url, ["week-head", "week-body"]);
      const { kind, id, original } = mine.block.dataset;
      grid().querySelectorAll(".week-event[data-move]").forEach((block) => {
        const same = block.dataset.kind === kind && block.dataset.id === id && block.dataset.original === original;
        if (same) block.classList.add("lifted");
      });
      onMove(mine.last);
      mine.timer = setTimeout(turnPage, HOLD); // held on: the week after that
    } catch (error) {
      /* no connection: the block stays on the week shown */
    }
  }

  // take the block out of the week, which is about to be replaced, and keep it under the pointer
  function lift() {
    if (drag.top !== undefined) return;
    const { block, last } = drag;
    const box = block.getBoundingClientRect();
    drag.top = block.closest(".week-col").getBoundingClientRect().top;
    Object.assign(block.style, {
      left: `${box.left - (last.clientX - drag.x)}px`, top: `${box.top - (last.clientY - drag.y)}px`,
      width: `${box.width}px`, height: `${box.height}px`,
    });
    root.setPointerCapture(drag.pointer);
    root.appendChild(block);
  }

  // nothing was changed: the block goes back to where it was, and so does the page
  async function putBack(block, from) {
    if (block.parentElement !== root) {
      block.classList.remove("away");
      block.style.transform = "";
      Object.assign(block.style, { top: block.dataset.top, height: block.dataset.height });
      return;
    }
    block.remove();
    try {
      const response = await fetch(from, { credentials: "same-origin" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      if (!drag) swap(await parsed(response), response.url, ["week-head", "week-body"]);
    } catch (error) {
      location.assign(from);
    }
  }

  const hhmm = (local, plus) => {
    const [date, clock] = local.split("T");
    const [y, m, d] = date.split("-").map(Number);
    const [h, mi] = clock.split(":").map(Number);
    const t = new Date(Date.UTC(y, m - 1, d, h, mi + plus));
    return `${pad(t.getUTCHours())}:${pad(t.getUTCMinutes())}`;
  };
  const span = (minutes) => (minutes >= 60 ? `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ""}` : `${minutes} min`);

  // the finger stayed where it was: from here on it drags
  function pickUp() {
    Object.assign(drag, { waiting: false, x: drag.last.clientX, y: drag.last.clientY });
    held = true;
    drag.block.classList.add("held");
  }

  root.addEventListener("pointerdown", (event) => {
    if (!event.isPrimary) return; // a second finger
    held = false;
    const block = event.target.closest(".week-event[data-move]");
    if (!block || event.button !== 0 || week.saving) return;
    const box = block.getBoundingClientRect();
    const edge = Math.min(EDGE, box.height * 0.3); // (a short block keeps a middle to move it by; the same in planner.css)
    const bottom = !block.classList.contains("cont-after") && event.clientY >= box.bottom - edge;
    const top = !block.classList.contains("cont-before") && event.clientY <= box.top + edge;
    drag = {
      block, x: event.clientX, y: event.clientY, local: block.dataset.startLocal,
      day: block.closest(".week-col").dataset.date, moved: false, pointer: event.pointerId, from: location.href,
      resize: bottom ? "bottom" : top ? "top" : "", bottom: box.bottom - block.closest(".week-col").getBoundingClientRect().top,
      minutes: Number(block.dataset.minutes), touch: event.pointerType === "touch",
      step: JSON.parse(document.getElementById("week-dialogs").textContent)[block.dataset.block]?.step, // (another week's data may replace it)
    };
    // a block shows only what falls on its day from 06:00: the rest of its length is not to be drawn on it
    drag.hidden = Math.round(drag.minutes - (parseFloat(block.style.height) / 100) * WEEK_SPAN);
    Object.assign(block.dataset, { top: block.style.top, height: block.style.height }); // its own, to put back when nothing changes
    block.setPointerCapture(event.pointerId);
    if (drag.touch) {
      Object.assign(drag, { waiting: true, last: event });
      drag.timer = setTimeout(pickUp, TOUCH_HOLD);
    }
  });

  function onMove(event) {
    if (!drag || event.pointerId !== drag.pointer) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    const still = Math.hypot(dx, dy) < (drag.touch ? TOUCH_SLOP : THRESHOLD);
    if (drag.waiting) {
      drag.last = event;
      if (!still) finish(event, true); // a swipe, which the browser scrolls with
      return;
    }
    if (!drag.moved && still) return;
    drag.moved = true;
    root.classList.add("busy");
    drag.block.classList.add("away");
    if (drag.resize) {
      const column = drag.block.closest(".week-col").getBoundingClientRect().height;
      const by = (dy / column) * WEEK_SPAN;
      if (drag.resize === "top") {
        const [hour, minute] = drag.local.split("T")[1].split(":").map(Number), was = hour * 60 + minute;
        const latest = was + drag.minutes - drag.hidden - SNAP, soonest = Math.max(DAY_START, was + drag.minutes - 24 * 60);
        drag.begins = Math.max(soonest, Math.min(latest, Math.round((was + by) / SNAP) * SNAP));
        drag.to = drag.minutes - (drag.begins - was);
      } else {
        drag.to = Math.max(5, Math.round((drag.minutes + by) / SNAP) * SNAP);
      }
      drag.block.classList.add("resizing");
      drag.block.style.height = `${(Math.max(0, drag.to - drag.hidden) / WEEK_SPAN) * column}px`;
      // (measured, as a block is never drawn lower than a line of text: its end is to stay where it is)
      if (drag.resize === "top") drag.block.style.top = `${drag.bottom - drag.block.getBoundingClientRect().height}px`;
      showRest(drag.block, drag.to);
      const label = tip();
      label.hidden = false;
      label.textContent = `${drag.resize === "top" ? `From ${clock(drag.begins)}` : `Until ${hhmm(drag.local, drag.to)}`} · ${span(drag.to)}`;
      label.style.left = `${event.clientX + 14}px`;
      label.style.top = `${event.clientY + 14}px`;
      return;
    }
    drag.block.classList.add("dragging");
    drag.block.style.transform = `translate(${dx}px, ${dy}px)`;
    showRest(drag.block, drag.minutes);
    const turn = watchEdge(event);
    const where = target(event);
    const label = tip();
    label.hidden = !where && !turn;
    if (label.hidden) return;
    label.textContent = turn ? `Hold for the ${turn.way} week` : `${window.PlannerEditors.dayOf(where.date)}, ${where.time}`;
    label.style.left = `${Math.min(event.clientX + 14, window.innerWidth - label.offsetWidth - 4)}px`;
    label.style.top = `${event.clientY + 14}px`;
  }
  root.addEventListener("pointermove", onMove);

  // `touch-action` would have to say before a touch whether it scrolls, and that is known only after the hold. So the
  // touch events say it: no scrolling under a block that is dragged, and no click or phone menu after a hold.
  root.addEventListener("touchmove", (event) => { if (held || (drag && !drag.waiting)) event.preventDefault(); }, { passive: false });
  root.addEventListener("touchend", (event) => { if (held) event.preventDefault(); }, { passive: false });
  root.addEventListener("contextmenu", (event) => { if (held || drag?.touch) event.preventDefault(); });

  // what a drop is about, when that isn't clear; `null` is to cancel
  const EVENTS = [["one", "This event"], ["following", "This and following events"], ["all", "All events"], [null, "Cancel"]];
  const TIMES = [["one", "This event"], ["following", "This and following events at this time"], ["all", "All events at this time"], [null, "Cancel"]];
  const HOURS = [["one", "These hours only"], ["following", "These and following hours"], ["all", "All repeating hours"], [null, "Cancel"]];
  function ask(question, choices, x, y, notes = []) {
    return new Promise((resolve) => {
      const box = document.createElement("div");
      box.className = "week-scope";
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-label", question);
      const head = document.createElement("strong");
      head.textContent = question;
      box.appendChild(head);
      for (const text of notes) {
        const note = document.createElement("p");
        note.textContent = text;
        box.appendChild(note);
      }
      const done = (value) => { box.remove(); document.removeEventListener("keydown", onKey, true); resolve(value); };
      const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(null); } };
      for (const [value, text, consequence] of choices) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = value ? "btn btn-default btn-sm" : "btn btn-link btn-sm";
        button.textContent = text;
        button.addEventListener("click", () => done(value));
        box.appendChild(button);
        if (consequence) {
          const said = document.createElement("small");
          said.id = `week-scope-${value}`;
          said.textContent = consequence;
          button.setAttribute("aria-describedby", said.id);
          box.appendChild(said);
        }
      }
      document.addEventListener("keydown", onKey, true);
      root.appendChild(box);
      // beside the pointer, but whole on the screen: how tall it is depends on what it says
      const inside = (at, size, room) => `${Math.max(8, Math.min(at, room - size - 8))}px`;
      box.style.left = inside(x, box.offsetWidth, window.innerWidth);
      box.style.top = inside(y, box.offsetHeight, window.innerHeight);
      box.querySelector("button").focus();
    });
  }

  // A part of a step put at `start`: fix it there, or (one of several, put later) let the rest of its step begin there,
  // or the rest would fill the time it leaves. What that runs into is said first. Null: cancelled.
  async function askPart(block, step, start, minutes, event, resize) {
    if (!step || step.planned?.fix?.done) return "part"; // (finished work has no window)
    const { startLocal } = block.dataset, { conflicts, lasting, dayOf, preview } = window.PlannerEditors;
    const { early, late } = conflicts(step, start, minutes);
    const moves = start !== startLocal, rest = !resize && Boolean(block.dataset.stepMove) && start > startLocal;
    const [date, clock] = start.split("T"), there = `${dayOf(start)} at ${clock}`;
    const notes = [];
    if (moves && early) notes.push(`This will also change the step's earliest start to ${date === startLocal.slice(0, 10) ? clock : there}.`);
    if (late && !conflicts(step, startLocal, Number(block.dataset.minutes)).late) {
      const end = Date.parse(`${start}Z`) + minutes * 60000;
      notes.push(`This block will finish ${lasting((end - Date.parse(`${late.at}Z`)) / 60000)} after ${late.whose}.`);
    }
    if (step.planned?.fix?.preview) notes.push(...await preview(step.planned.fix.preview, start, minutes));
    if (!rest && !notes.length) return "part";
    const choices = [["part", rest ? "Fix this block here" : moves ? "Fix it here anyway" : "Change it anyway", rest ? "Other blocks may still be scheduled earlier." : ""]];
    const closes = step.window?.deadline?.at;
    if (rest && !(closes && closes <= start)) {
      choices.push(["step", "Start remaining work here", `No remaining work on this step will be scheduled before ${there}.`]);
    }
    const question = rest ? "What would you like to move?" : moves ? "Fix this block here?" : "Change this block?";
    return ask(question, [...choices, [null, "Cancel"]], event.clientX, event.clientY, notes);
  }

  function finish(event, cancel) {
    if (!drag) return;
    const { block, moved, resize, from, local, step } = drag;
    clearTimeout(drag.timer);
    const { to, begins } = drag;
    const where = moved && !cancel && !resize ? target(event) : null;
    block.classList.remove("held", "dragging", "resizing");
    hideRest();
    tip().hidden = true;
    if (moved) {
      // letting go is a click on the block, which would open it; after Escape that comes only later
      const swallow = (e) => { e.stopImmediatePropagation(); e.preventDefault(); };
      const released = () => setTimeout(() => block.removeEventListener("click", swallow, true), 0);
      block.addEventListener("click", swallow, true);
      if (event.type === "keydown") window.addEventListener("pointerup", released, { once: true });
      else released();
    }
    drag = null;
    const put = async (change) => {
      const values = { kind: block.dataset.kind, id: block.dataset.id, start: block.dataset.original || "", ...change };
      if (block.dataset.recurring) {
        const choices = block.dataset.kind === "label" ? HOURS : block.dataset.several ? TIMES : EVENTS;
        const scope = await ask("Apply changes to", choices, event.clientX, event.clientY);
        if (!scope) { putBack(block, from); return; }
        values.scope = scope;
      }
      const start = change.when_0 ? `${change.when_0}T${change.when_1}` : block.dataset.startLocal;
      const what = await askPart(block, step, start, change.minutes || Number(block.dataset.minutes), event, resize);
      if (!what) { putBack(block, from); return; }
      week.save(block, values, what === "step" ? block.dataset.stepMove : null);
    };
    if (resize && moved && !cancel && to && to !== Number(block.dataset.minutes)) {
      put(resize === "top" ? { minutes: to, when_0: local.split("T")[0], when_1: clock(begins) } : { minutes: to });
    } else if (where && `${where.date}T${where.time}` !== local) {
      put({ when_0: where.date, when_1: where.time });
    } else {
      putBack(block, from);
    }
  }
  root.addEventListener("pointerup", (event) => { if (event.pointerId === drag?.pointer) finish(event, false); });
  root.addEventListener("pointercancel", (event) => { if (event.pointerId === drag?.pointer) finish(event, true); });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") finish(event, true); });

  // --- empty time: drag over it with a mouse or pen to choose a range, or click or tap it for an hour

  let choosing = null, touched = false;

  const empty = (target) => target.matches?.(".week-col, .week-label-tint, .week-rest, .week-now");
  const clock = (minutes) => `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
  const minuteAt = (column, y) => {
    const { top, height } = column.getBoundingClientRect();
    const minute = DAY_START + Math.round((((y - top) / height) * WEEK_SPAN) / SNAP) * SNAP;
    return Math.min(24 * 60 - SNAP, Math.max(DAY_START, minute));
  };
  const addEvent = (column, from, minutes) => Alpine.$data(root).add({ kind: "event", date: column.dataset.date, time: clock(from), minutes });

  function stopChoosing() {
    if (!choosing) return;
    choosing.mark?.remove();
    choosing = null;
    tip().hidden = true;
  }

  root.addEventListener("pointerdown", (event) => {
    touched = event.pointerType === "touch"; // a finger scrolls the page: its taps come as clicks
    if (touched || event.button !== 0 || week.saving || !empty(event.target)) return;
    const column = event.target.closest(".week-col");
    if (!column) return;
    event.preventDefault(); // no text gets selected on the way
    choosing = { column, y: event.clientY, from: minuteAt(column, event.clientY) };
    column.setPointerCapture(event.pointerId);
  });
  root.addEventListener("pointermove", (event) => {
    if (!choosing || (!choosing.mark && Math.abs(event.clientY - choosing.y) < THRESHOLD)) return;
    if (!choosing.mark) {
      choosing.mark = document.createElement("div");
      choosing.mark.className = "week-select";
      choosing.column.appendChild(choosing.mark);
    }
    const to = minuteAt(choosing.column, event.clientY);
    const from = Math.min(choosing.from, to), until = Math.max(choosing.from, to, from + SNAP);
    Object.assign(choosing, { start: from, minutes: until - from });
    Object.assign(choosing.mark.style, { top: `${((from - DAY_START) / WEEK_SPAN) * 100}%`, height: `${((until - from) / WEEK_SPAN) * 100}%` });
    const label = tip();
    label.hidden = false;
    label.textContent = `${clock(from)}–${clock(until % (24 * 60))} · ${span(until - from)}`;
    label.style.left = `${Math.min(event.clientX + 14, window.innerWidth - label.offsetWidth - 4)}px`;
    label.style.top = `${event.clientY + 14}px`;
  });
  root.addEventListener("pointerup", () => {
    if (!choosing) return;
    const { column, from, start, minutes } = choosing;
    stopChoosing();
    addEvent(column, start ?? from, minutes ?? 60);
  });
  root.addEventListener("pointercancel", stopChoosing);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") stopChoosing(); });
  root.addEventListener("click", (event) => {
    if (!touched || week.saving || !empty(event.target)) return;
    const column = event.target.closest(".week-col");
    if (column) addEvent(column, minuteAt(column, event.clientY), 60);
  });
})();
