/* A project's page: what you do to a step is saved in the background, which leaves the steps you opened open; a new one
   is made in a dialog; and a step is moved by its handle: drag it (a line shows where it will land) or press the up and down arrows. */
(() => {
  const page = () => document.querySelector(".series-page");
  const list = () => document.getElementById("steps");
  const items = () => [...list().querySelectorAll(":scope > .step")];
  const line = (pk) => page().querySelector(`.step[data-step='${pk}'] .step-more`);

  // --- saving

  // open a step's line, then do something with what it shows, which is built a moment later
  function opened(details, then) {
    if (then) details.addEventListener("toggle", () => setTimeout(then), { once: true });
    details.open = true;
  }

  async function show(response, focus) {
    const fresh = new DOMParser().parseFromString(await response.text(), "text/html");
    const next = fresh.querySelector(".series-page");
    if (!next || new URL(response.url).pathname !== location.pathname) {
      location.assign(response.url); // it led to another page
      return;
    }
    const open = [...page().querySelectorAll(".step-more[open]")].map((details) => details.closest(".step").dataset.step);
    document.getElementById("messages").replaceWith(fresh.getElementById("messages"));
    Alpine.destroyTree(page()); // it would not notice by itself: the page around its components is not its own
    page().replaceWith(next);
    for (const pk of open) {
      const details = line(pk);
      if (!details) continue;
      const mine = focus && pk === focus.step;
      opened(details, mine && (() => {
        const target = focus.editor && details.querySelector(`[data-edit='${focus.editor}']`);
        (target || details.querySelector("summary")).focus({ preventScroll: true });
      }));
    }
  }

  let saving = false;
  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!form.closest(".step-detail, .step-new, #messages, #undo-form")) return;
    event.preventDefault();
    if (saving) return;
    saving = true;
    const editor = form.dataset.editor;
    const focus = { step: form.closest(".step")?.dataset.step, editor };
    try {
      const headers = editor ? { "X-Planner-Editor": "1" } : {};
      const response = await fetch(form.action, { method: "POST", body: new FormData(form, event.submitter), headers, credentials: "same-origin" });
      if (editor && response.status === 422) Alpine.$data(form).refused(await response.json());
      else if (!response.ok) throw new Error(`HTTP ${response.status}`);
      else {
        const added = Boolean(form.closest(".step-new"));
        await show(response, focus);
        if (added) document.getElementById("step-add")?.focus(); // to add the next
      }
    } catch (error) {
      const sorry = "It could not be saved. Check the connection and try again.";
      if (editor) Alpine.$data(form).refused({ "": sorry });
      else document.getElementById("messages").innerHTML = `<div class="alert alert-warning" role="alert">${sorry}</div>`;
    } finally {
      saving = false;
    }
  });

  // --- a new step

  const dialog = () => document.getElementById("step-new");

  function blank(form) {
    form.reset();
    for (const field of form.elements) { // what follows the fields (a hint, "Clear") is told
      for (const type of ["input", "change"]) field.dispatchEvent(new Event(type, { bubbles: true }));
    }
  }

  document.addEventListener("click", (event) => {
    if (event.target.closest("#step-add")) {
      if (window.PlannerEditors.held()) return; // (an unsaved draft is saved or cancelled first)
      dialog().showModal();
      dialog().querySelector("[name=title]").focus();
    } else if (event.target.closest(".step-new-cancel")) {
      blank(dialog().querySelector("form"));
      dialog().close();
    } else if (event.target.closest(".step-new .modal-close") || event.target.matches(".step-new")) { // (or beside it)
      dialog().close();
    }
  });

  // --- moving a step

  const EDGE = 48; // px from the window's edge where a held step scrolls the page
  const FOCUS = "planner-moved-step"; // the page reloads: the handle keeps the focus, to press again
  let drag = null; // { step, y, target, after, frame }

  function save(step, index) {
    const form = document.getElementById("reorder-form");
    form.action = step.dataset.reorder;
    form.to.value = Number(list().dataset.finished) + index + 1; // the finished steps come first in the chain
    form.requestSubmit();
  }
  const clear = () => items().forEach((li) => li.classList.remove("drop-before", "drop-after", "dragging"));

  function aim() {
    const others = items().filter((li) => li.dataset.reorder && li !== drag.step);
    const below = others.find((li) => {
      const box = li.getBoundingClientRect();
      return drag.y < box.top + box.height / 2;
    });
    drag.target = below || others.at(-1) || null;
    drag.after = !below;
    clear();
    drag.step.classList.add("dragging");
    if (drag.target) drag.target.classList.add(drag.after ? "drop-after" : "drop-before");
  }

  function scroll() {
    if (!drag) return;
    const by = drag.y < EDGE ? -8 : drag.y > window.innerHeight - EDGE ? 8 : 0;
    if (by && drag.target) {
      window.scrollBy(0, by);
      aim();
    }
    drag.frame = requestAnimationFrame(scroll);
  }

  const escape = (event) => { if (event.key === "Escape") stop(); };
  function stop() {
    const ended = drag;
    document.removeEventListener("keydown", escape);
    cancelAnimationFrame(drag.frame);
    drag = null;
    clear();
    return ended;
  }

  document.addEventListener("pointerdown", (event) => {
    const handle = event.target.closest?.("#steps .step-handle");
    if (!handle || event.button !== 0 || drag) return;
    handle.setPointerCapture(event.pointerId);
    drag = { step: handle.closest(".step"), pointer: event.pointerId, from: event.clientY, y: event.clientY, target: null };
    drag.frame = requestAnimationFrame(scroll);
    document.addEventListener("keydown", escape);
  });
  document.addEventListener("pointermove", (event) => {
    if (!drag || event.pointerId !== drag.pointer) return;
    drag.y = event.clientY;
    if (drag.target || Math.abs(drag.y - drag.from) > 4) aim(); // a click is not a drag
  });
  document.addEventListener("pointerup", (event) => {
    if (!drag || event.pointerId !== drag.pointer) return;
    const { step, target, after } = stop();
    if (!target) return;
    const before = items();
    const order = before.filter((li) => li !== step);
    order.splice(order.indexOf(target) + (after ? 1 : 0), 0, step);
    if (order.indexOf(step) !== before.indexOf(step)) save(step, order.indexOf(step));
  });
  document.addEventListener("pointercancel", () => { if (drag) stop(); });

  document.addEventListener("keydown", (event) => {
    const by = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    const step = event.target.closest?.("#steps .step-handle")?.closest(".step");
    if (!by || !step || drag) return;
    event.preventDefault();
    const order = items();
    const place = order.indexOf(step) + by;
    if (event.repeat || !order[place]?.dataset.reorder) return;
    sessionStorage.setItem(FOCUS, step.dataset.reorder);
    save(step, place);
  });
  const moved = sessionStorage.getItem(FOCUS);
  sessionStorage.removeItem(FOCUS);
  if (moved) items().find((li) => li.dataset.reorder === moved)?.querySelector(".step-handle").focus();

  // --- a link to one step (a tick of the year page, the title in the week's dialog) opens it

  const linked = () => location.hash.match(/^#step-(\d+)$/)?.[1];
  if (linked()) line(linked())?.setAttribute("open", "");
  window.addEventListener("hashchange", () => { if (linked()) line(linked())?.setAttribute("open", ""); });
})();
