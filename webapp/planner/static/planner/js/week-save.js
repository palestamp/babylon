/* Saving in the background, one change at a time: a dropped block, and the forms of the dialog, the day budgets, the
   Undo button and Cmd/Ctrl+Z. The answer replaces the week (`week-view.js`). */
(() => {
  const week = window.PlannerWeek;

  async function send(address, body, form) {
    const editor = form?.dataset.editor !== undefined; // of a step (`step-panel.js`): it stays open when it can't be saved
    const headers = editor ? { "X-Planner-Editor": "1" } : {};
    let response;
    try {
      response = await fetch(address, { method: "POST", body, headers, credentials: "same-origin" });
      if (editor && response.status !== 422 && !response.ok) throw new Error(`HTTP ${response.status}`);
    } catch (error) {
      if (!editor) throw error;
      Alpine.$data(form).refused({ "": "It could not be saved. Check the connection and try again." });
      return;
    }
    if (editor && response.status === 422) {
      Alpine.$data(form).refused(await response.json());
      return;
    }
    const errors = form?.querySelector(".add-errors");
    if (response.status === 422 && errors) {
      errors.innerHTML = await response.text(); // the dialog stays, with what was typed
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    await week.show(response);
  }

  function failed() {
    const note = document.createElement("div");
    note.className = "alert alert-warning";
    note.textContent = "That change could not be saved. Reload the page and try again.";
    document.getElementById("messages").replaceChildren(note);
    setTimeout(() => location.reload(), 1200); // show what is really stored
  }

  // a block that was dragged, at its new time (the same "place" view as the forms, unless `address` says otherwise)
  week.save = async (block, values, address) => {
    const form = week.root.querySelector("#week-move");
    const body = new FormData(form);
    for (const [name, value] of Object.entries(values)) body.set(name, value);
    week.saving = true;
    block.classList.add("saving");
    try {
      await send(address || form.action, body);
    } catch (error) {
      block.classList.remove("saving", "away");
      if (block.parentElement === week.root) block.remove();
      block.style.transform = "";
      Object.assign(block.style, { top: block.dataset.top, height: block.dataset.height });
      failed();
    } finally {
      week.saving = false;
    }
  };

  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!form.closest(".week-modal, .week-budget, #messages, #undo-form")) return;
    event.preventDefault();
    if (week.saving) return;
    week.saving = true;
    try {
      await send(form.action, new FormData(form, event.submitter), form);
    } catch (error) {
      failed();
    } finally {
      week.saving = false;
    }
  });
})();
