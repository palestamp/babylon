// A request made by htmx that fails says so, instead of leaving the page as it was.
(() => {
  const box = () => document.getElementById("request-error");

  function say(text) {
    const words = document.createElement("span");
    words.textContent = text;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "request-error-close";
    close.setAttribute("aria-label", "dismiss");
    close.textContent = "\u00d7";
    close.addEventListener("click", () => box().replaceChildren());
    box().replaceChildren(words, close);
  }

  // what the server said, when it is a short line of text; an error page is not
  function said(xhr) {
    const text = (xhr.responseText || "").trim();
    if (text && text.length <= 200 && !text.startsWith("<")) return text;
    return `That didn\u2019t work (error ${xhr.status}). Reload the page and try again.`;
  }

  document.addEventListener("htmx:responseError", (event) => say(said(event.detail.xhr)));
  document.addEventListener("htmx:sendError", () => say("No connection to the server. Check it and try again."));
  document.addEventListener("htmx:beforeRequest", () => box()?.replaceChildren());
})();
