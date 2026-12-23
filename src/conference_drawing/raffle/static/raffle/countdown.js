// Booth display: tick the countdown between the panel's 2-second polls.
//
// The server sends when the drawing starts (seconds since 1970) and draws the
// first clock itself, so with no JavaScript the countdown still moves with
// each poll. Every poll swaps in a fresh line, repainted here at once so the
// seconds never jump back. Covered by tests/e2e/test_display_countdown.py.
"use strict";
(function () {
  const two = (n) => String(n).padStart(2, "0");
  function paint() {
    const line = document.querySelector("#panel [data-starts-at]");
    if (!line) {
      return;
    }
    const now = Date.now() / 1000;
    const left = Math.max(0, Math.ceil(Number(line.dataset.startsAt) - now));
    const hours = Math.floor(left / 3600);
    const minutes = Math.floor(left / 60) % 60;
    line.querySelector(".clock").textContent =
      `${hours}:${two(minutes)}:${two(left % 60)}`;
    line.querySelector(".left").hidden = left === 0;
    line.querySelector(".soon").hidden = left > 0;
  }
  document.addEventListener("htmx:afterSwap", paint);
  setInterval(paint, 250);
  paint();
})();
