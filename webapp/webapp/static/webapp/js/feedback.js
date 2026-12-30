// Screenshots in the feedback box: pasted, dropped on the card, or chosen. The file input holds what will be sent.
document.addEventListener("DOMContentLoaded", () => {
  const form = document.querySelector(".feedback-card");
  if (!form) return;
  const input = form.querySelector("input[name=screenshots]");
  const list = form.querySelector(".feedback-shots");
  const note = form.querySelector(".feedback-note");
  const hint = form.querySelector(".feedback-hint");
  const attach = form.querySelector(".feedback-attach");
  const most = Number(input.dataset.most);
  let files = [];

  const pictures = (transfer) => [...(transfer?.files ?? [])].filter((file) => file.type.startsWith("image/"));

  function show(next) {
    files = next.slice(0, most);
    hint.textContent = next.length > most ? `At most ${most} screenshots fit in one message.` : "";
    const held = new DataTransfer();
    files.forEach((file) => held.items.add(file));
    input.files = held.files;

    list.querySelectorAll("img").forEach((img) => URL.revokeObjectURL(img.src));
    list.replaceChildren(
      ...files.map((file, index) => {
        const item = document.createElement("li");
        const img = document.createElement("img");
        img.src = URL.createObjectURL(file);
        img.alt = `Screenshot ${index + 1}`;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "\u00d7";
        remove.setAttribute("aria-label", `remove screenshot ${index + 1}`);
        remove.addEventListener("click", () => {
          show(files.filter((other) => other !== file));
          attach.focus();
        });
        item.append(img, remove);
        return item;
      }),
    );
    list.hidden = note.hidden = files.length === 0;
  }

  attach.addEventListener("click", () => input.click());
  // choosing replaces what the input held: put it back in front
  input.addEventListener("change", () => show([...files, ...input.files]));
  form.addEventListener("reset", () => show([]));

  document.addEventListener("paste", (event) => {
    const here = form.contains(event.target) || event.target === document.body;
    if (!here || !form.getClientRects().length) return; // another field's paste, or the box is closed
    const pasted = pictures(event.clipboardData);
    // text copied from a document may bring a picture of itself: the text is what was meant
    if (!pasted.length || event.clipboardData.getData("text/plain")) return;
    event.preventDefault();
    show([...files, ...pasted]);
  });

  const carriesFiles = (event) => event.dataTransfer?.types.includes("Files");
  form.addEventListener("dragover", (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    form.classList.add("is-dropping");
  });
  form.addEventListener("dragleave", (event) => {
    if (!form.contains(event.relatedTarget)) form.classList.remove("is-dropping");
  });
  form.addEventListener("drop", (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    form.classList.remove("is-dropping");
    show([...files, ...pictures(event.dataTransfer)]);
  });
});
