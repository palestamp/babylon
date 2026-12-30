// The add page's barcode scanner. It owns one camera stream: acquired here, handed to ZXing, and stopped here,
// however the scan ends. `attempt` names the current scan, so that what arrives for a cancelled one is dropped.
(function () {
  const button = document.getElementById("scan-isbn-btn");
  const video = document.getElementById("video");
  const status = document.getElementById("scan-result");
  const input = document.getElementById("id_isbn");

  let attempt = 0;
  let scanning = false; // also while the camera is opening: a second tap cancels
  let stream = null;
  let reader = null;

  function release(media) {
    media.getTracks().forEach((track) => track.stop());
  }

  function stop(message = "") {
    attempt += 1;
    scanning = false;
    reader?.reset();
    reader = null;
    if (stream) release(stream);
    stream = null;
    video.srcObject = null;
    video.style.display = "none";
    button.textContent = "scan isbn";
    status.textContent = message;
  }

  function why(error) {
    const known = {
      NotAllowedError: "The camera wasn't allowed",
      NotFoundError: "No camera was found",
      NotReadableError: "The camera is busy in another app",
    };
    return `${known[error?.name] ?? "The camera couldn't be opened"}: type the ISBN instead.`;
  }

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia) {
      stop("This browser can't use the camera here: type the ISBN instead.");
      return;
    }
    const mine = ++attempt;
    scanning = true;
    button.textContent = "stop scanning";
    status.textContent = "Opening the camera…";
    let own = null;
    try {
      const media = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      if (mine !== attempt) {
        release(media);
        return;
      }
      stream = media;
      own = reader = new ZXing.BrowserMultiFormatReader();
      video.style.display = "block";
      status.textContent = "Point the camera at the ISBN barcode…";
      await own.decodeFromStream(media, video, (result) => {
        if (mine !== attempt || !result) return;
        const isbn = result.text.replace(/\D/g, "");
        if (isbn.length === 13) {
          input.value = isbn;
          stop();
        }
      });
      if (mine !== attempt) own.reset(); // cancelled while ZXing was still starting
    } catch (error) {
      if (mine === attempt) stop(why(error));
    }
  }

  button.addEventListener("click", () => (scanning ? stop() : start()));
  window.addEventListener("pagehide", () => stop());
})();
