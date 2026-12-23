// Entry form: the button works once every required field looks right.
//
// The page arrives with a working button, so with no JavaScript people can
// still enter and the server explains what is missing. This check is never
// stricter than the server's, or it would lock out someone who could enter.
// Covered by tests/e2e/test_entry_button.py.
"use strict";
(function () {
  const form = document.querySelector("form[data-entry]");
  const button = form.querySelector("button[type=submit]");
  const hint = document.getElementById("entry-hint");
  const email = form.elements.email;
  // The browser's own rule accepts "dana@example"; the server wants a dot.
  const ready = () =>
    form.checkValidity() &&
    form.elements.name.value.trim() !== "" &&
    /@.+\.[^.]+$/.test(email.value.trim());
  function update() {
    const off = !ready();
    button.disabled = off;
    hint.hidden = !off;
  }
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  // Autofill and the Back button can fill fields without an event.
  setInterval(update, 250);
  update();
})();
