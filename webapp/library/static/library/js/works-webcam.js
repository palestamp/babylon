// Webcam capture for the "Use webcam" button on the works page. Desktop browsers ignore
// <input capture>, so frames are grabbed from a getUserMedia stream and posted
// to the same endpoint as the file input.
(() => {
  const photos = [];
  let stream = null;

  const $ = (id) => document.getElementById(id);

  const stop = () => {
    if (stream) stream.getTracks().forEach((track) => track.stop());
    stream = null;
    photos.length = 0;
    const panel = $("webcam-panel");
    if (panel) panel.hidden = true;
  };

  const showCount = () => {
    $("webcam-count").textContent = photos.length ? `${photos.length} photo(s) taken` : "";
    $("webcam-send").disabled = photos.length === 0;
  };

  const start = async (button) => {
    const status = $("webcam-status");
    status.textContent = "";
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    } catch (error) {
      stream = null;
      status.textContent = "Could not open the camera: " + error.message;
      $("webcam-panel").hidden = false;
      $("webcam-video").hidden = true;
      return;
    }
    $("webcam-video").hidden = false;
    $("webcam-video").srcObject = stream;
    $("webcam-panel").hidden = false;
    showCount();
  };

  const snap = () => {
    const video = $("webcam-video");
    if (!video.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    canvas.toBlob((blob) => {
      photos.push(blob);
      showCount();
    }, "image/jpeg", 0.92);
  };

  const send = async (button) => {
    const form = new FormData();
    photos.forEach((blob, i) => form.append("photos", blob, `toc-${i + 1}.jpg`));
    const headers = JSON.parse(document.body.getAttribute("hx-headers") || "{}");
    const target = $("works-lookup");
    const spinner = $("works-lookup-spinner");
    stop();
    spinner.classList.add("htmx-request");
    try {
      const response = await fetch(button.dataset.url, { method: "POST", body: form, headers });
      target.innerHTML = await response.text();
      htmx.process(target);
    } finally {
      spinner.classList.remove("htmx-request");
    }
  };

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-webcam]");
    if (!button) return;
    const action = button.dataset.webcam;
    if (action === "open") start(button);
    else if (action === "snap") snap();
    else if (action === "send") send(button);
    else if (action === "close") stop();
  });
})();
