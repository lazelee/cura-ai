/* Cura nurse dashboard — vanilla JS, no build step, no alert() or confirm() */

/* ── Mark-as-done form: show/hide discreet mode warning and required note hints ── */
(function () {
  "use strict";

  var form = document.getElementById("mark-done-form");
  if (!form) return;

  var noteHint = document.getElementById("note-required-hint");
  var noteField = document.getElementById("close-note");
  var voicemailWarning = document.getElementById("voicemail-discreet-warning");
  var confirmNeutralLabel = document.getElementById("confirm-neutral-label");

  var needsNote = ["referred_emergency", "referred_crisis", "no_answer"];

  form.addEventListener("change", function (e) {
    var checked = form.querySelector("input[name='outcome']:checked");
    if (!checked) return;
    var val = checked.value;

    // Required-note hint
    if (noteHint) {
      noteHint.style.display = needsNote.indexOf(val) !== -1 ? "inline" : "none";
    }
    if (noteField) {
      noteField.required = needsNote.indexOf(val) !== -1;
    }

    // Discreet-mode voicemail warning
    if (voicemailWarning) {
      var show = val === "left_message";
      voicemailWarning.style.display = show ? "block" : "none";
      if (confirmNeutralLabel) confirmNeutralLabel.style.display = show ? "flex" : "none";
    }
  });
}());
