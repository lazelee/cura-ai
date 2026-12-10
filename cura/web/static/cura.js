/* Cura nurse dashboard — vanilla JS, no build step, no alert() or confirm() */

/* ═══════════════════════════════════════════════════════════════════════════
   Fix 1: Async Granite summary loader
   Polls /api/item/<id>/summary once after the page loads.
   Shows the quick summary immediately; swaps in Granite when ready.
   ═══════════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  var meta = document.getElementById("summary-item-id");
  if (!meta) return;
  if (meta.dataset.hasGranite !== "true") return;

  var itemId = meta.dataset.itemId;
  var label   = document.getElementById("summary-label");
  var textEl  = document.getElementById("summary-text");
  var hint    = document.getElementById("summary-granite-hint");

  function fetchSummary() {
    fetch("/api/item/" + itemId + "/summary")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data.status === "ready") {
          if (textEl) textEl.textContent = data.note;
          if (label)  label.textContent  = "Summary by " + (data.source || "Granite");
          if (hint)   hint.style.display = "none";
        } else {
          // unavailable — keep quick summary, update label
          if (label) label.textContent = "Quick summary (Granite summary unavailable)";
          if (hint)  hint.textContent  = "Granite summary unavailable. Showing the quick summary.";
        }
      })
      .catch(function () {
        if (label) label.textContent = "Quick summary (Granite summary unavailable)";
        if (hint)  hint.style.display = "none";
      });
  }

  // Delay slightly so the page paints first
  setTimeout(fetchSummary, 300);
}());


/* ═══════════════════════════════════════════════════════════════════════════
   Fix 1: Mark-as-done form — show/hide hints and discreet mode warning
   ═══════════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  var form = document.getElementById("mark-done-form");
  if (!form) return;

  var noteHint            = document.getElementById("note-required-hint");
  var noteField           = document.getElementById("close-note");
  var voicemailWarning    = document.getElementById("voicemail-discreet-warning");
  var confirmNeutralLabel = document.getElementById("confirm-neutral-label");

  var needsNote = ["referred_emergency", "referred_crisis", "no_answer"];

  form.addEventListener("change", function () {
    var checked = form.querySelector("input[name='outcome']:checked");
    if (!checked) return;
    var val = checked.value;

    if (noteHint) {
      noteHint.style.display = needsNote.indexOf(val) !== -1 ? "inline" : "none";
    }
    if (noteField) {
      noteField.required = needsNote.indexOf(val) !== -1;
    }
    if (voicemailWarning) {
      var show = val === "left_message";
      voicemailWarning.style.display = show ? "block" : "none";
      if (confirmNeutralLabel) confirmNeutralLabel.style.display = show ? "flex" : "none";
    }
  });
}());


/* ═══════════════════════════════════════════════════════════════════════════
   Fix 2: Bell notification panel
   - Opens/closes on bell button click
   - Esc closes it; click outside closes it
   - Fetches /api/notifications when opened, refreshes every 15 s while open
   - Arrow keys and Tab move through entries
   - Mark all as read calls /api/notifications/mark-read
   - Clicking an entry calls /api/notifications/mark-one then navigates
   ═══════════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  var btn      = document.getElementById("bell-btn");
  var panel    = document.getElementById("bell-panel");
  var entries  = document.getElementById("bell-entries");
  var markAll  = document.getElementById("bell-mark-all");
  var badge    = document.getElementById("bell-badge");

  if (!btn || !panel) return;

  var refreshTimer = null;

  /* Current badge counts, seeded from the server-rendered badge */
  var badgeUnread = badge ? (parseInt(badge.dataset.unread, 10) || 0) : 0;
  var badgeUnreadRed = badge ? (parseInt(badge.dataset.unreadRed, 10) || 0) : 0;

  /* ── helpers ── */
  function relativeTime(isoString) {
    if (!isoString) return "";
    var then = new Date(isoString);
    var nowMs = Date.now();
    var mins = Math.max(0, Math.floor((nowMs - then.getTime()) / 60000));
    if (mins < 1)  return "just now";
    if (mins < 60) return mins + " min ago";
    var hrs = Math.floor(mins / 60);
    if (hrs < 24)  return hrs + " h ago";
    return Math.floor(hrs / 24) + " day" + (Math.floor(hrs / 24) !== 1 ? "s" : "") + " ago";
  }

  function tierTag(tier) {
    var map = {
      red:    ["tag-red",    "&#9679; RED"],
      yellow: ["tag-yellow", "&#9650; YELLOW"],
      green:  ["tag-green",  "&#10003; GREEN"],
    };
    var t = map[tier] || map.green;
    return '<span class="tag ' + t[0] + '">' + t[1] + '</span>';
  }

  function renderEntries(data) {
    if (typeof data.unread === "number") {
      updateBadge(data.unread, data.unread_red || 0);
    }
    var list = data.entries || [];
    if (list.length === 0) {
      entries.innerHTML = '<p class="bell-empty">No new replies.</p>';
      return;
    }
    var html = "";
    list.forEach(function (e) {
      var readClass = e.read ? "read" : "unread";
      var href = e.item_id
        ? "/item/" + e.item_id
        : "/mother/" + e.mother_id;
      html += '<a class="bell-entry ' + readClass + '" href="' + href + '"'
            + ' role="listitem"'
            + ' data-msg-id="' + e.message_id + '"'
            + ' data-tier="' + _esc(e.tier) + '"'
            + ' data-read="' + (e.read ? "1" : "0") + '">'
            + '<div class="bell-entry-line1">'
            + (e.read ? "" : '<span class="bell-entry-dot" aria-hidden="true"></span>')
            + tierTag(e.tier)
            + ' <span class="bell-entry-name">' + _esc(e.first_name) + '</span>'
            + ' <span class="bell-entry-ago">' + relativeTime(e.at) + '</span>'
            + '</div>'
            + '<div class="bell-entry-line2">' + _esc(e.summary) + '</div>'
            + '</a>';
    });
    entries.innerHTML = html;

    // Attach click handlers to mark-one before navigating
    entries.querySelectorAll(".bell-entry").forEach(function (el) {
      el.addEventListener("click", function (ev) {
        ev.preventDefault();
        var msgId = parseInt(el.dataset.msgId, 10);
        var dest = el.getAttribute("href");
        // Only this entry becomes read: drop the badge by one, not to zero
        if (el.dataset.read !== "1") {
          el.dataset.read = "1";
          el.classList.remove("unread");
          el.classList.add("read");
          updateBadge(badgeUnread - 1,
                      badgeUnreadRed - (el.dataset.tier === "red" ? 1 : 0));
        }
        function go() { window.location.href = dest; }
        fetch("/api/notifications/mark-one", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({message_id: msgId}),
        }).then(go, go);
      });
    });

    // Update the unmatched link visibility (we show it if there are any unmatched)
    var unmatchedLink = document.getElementById("bell-unmatched-link");
    if (unmatchedLink) unmatchedLink.style.display = "";
  }

  function _esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function loadPanel() {
    fetch("/api/notifications?limit=30")
      .then(function (r) { return r.json(); })
      .then(renderEntries)
      .catch(function () {
        entries.innerHTML = '<p class="bell-empty">Could not load replies.</p>';
      });
  }

  function updateBadge(unread, unreadRed) {
    if (!badge) return;
    unread = Math.max(0, unread);
    unreadRed = Math.max(0, Math.min(unreadRed, unread));
    badgeUnread = unread;
    badgeUnreadRed = unreadRed;
    badge.dataset.unread = unread;
    badge.dataset.unreadRed = unreadRed;
    if (unread > 0) {
      badge.textContent = unread;
      badge.style.background = unreadRed > 0 ? "#da1e28" : "#6f6f6f";
      badge.classList.remove("bell-dot-hidden");
      badge.removeAttribute("aria-hidden");
      badge.setAttribute("aria-label", unread + " unread repl" + (unread !== 1 ? "ies" : "y"));
    } else {
      badge.textContent = "";
      badge.classList.add("bell-dot-hidden");
      badge.setAttribute("aria-hidden", "true");
    }
  }

  /* ── open / close ── */
  function openPanel() {
    panel.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    loadPanel();
    var firstEntry = panel.querySelector(".bell-entry, button, a");
    if (firstEntry) firstEntry.focus();
    refreshTimer = setInterval(function () {
      if (!panel.hidden) loadPanel();
    }, 15000);
  }

  function closePanel() {
    panel.hidden = true;
    btn.setAttribute("aria-expanded", "false");
    clearInterval(refreshTimer);
    btn.focus();
  }

  btn.addEventListener("click", function (ev) {
    ev.stopPropagation();
    if (panel.hidden) {
      openPanel();
    } else {
      closePanel();
    }
  });

  /* Esc closes the panel */
  document.addEventListener("keydown", function (ev) {
    if (!panel.hidden && (ev.key === "Escape" || ev.key === "Esc")) {
      closePanel();
    }
  });

  /* Click outside closes the panel */
  document.addEventListener("click", function (ev) {
    if (!panel.hidden && !panel.contains(ev.target) && ev.target !== btn) {
      closePanel();
    }
  });

  /* Arrow key navigation within the panel */
  panel.addEventListener("keydown", function (ev) {
    var focusable = Array.from(panel.querySelectorAll(".bell-entry, button, a[href]"));
    var idx = focusable.indexOf(document.activeElement);
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      var next = focusable[idx + 1] || focusable[0];
      if (next) next.focus();
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      var prev = focusable[idx - 1] || focusable[focusable.length - 1];
      if (prev) prev.focus();
    }
  });

  /* Mark all as read */
  if (markAll) {
    markAll.addEventListener("click", function () {
      fetch("/api/notifications/mark-read", {method: "POST"})
        .then(function () {
          loadPanel();
          updateBadge(0, 0);
        });
    });
  }

  /* ── Poll queue-version every 15 s to keep the badge fresh ── */
  function refreshBadge() {
    return fetch("/api/queue-version")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        updateBadge(data.unread || 0, data.unread_red || 0);
      });
  }

  setInterval(function () {
    refreshBadge()
      .then(function () { if (!panel.hidden) loadPanel(); })
      .catch(function () {});
  }, 15000);

  /* Back/forward cache restores the old page: refresh so the badge is not stale */
  window.addEventListener("pageshow", function (ev) {
    if (ev.persisted) refreshBadge().catch(function () {});
  });
}());


/* ═══════════════════════════════════════════════════════════════════════════
   Typed date fields (enrol form)
   Browsers check year, month and day separately, so a native date box accepts
   2026-11-31 and then submits nothing. These fields take digits, add the dashes,
   keep the month at 01-12 and the day within that month's length (30 for
   April, June, September and November; 28 or 29 for February), and re-check
   the day when the month or year changes. The calendar button opens the
   browser's own picker. The server still rejects any date that does not exist.
   ═══════════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  var fields = document.querySelectorAll("input[data-date-field]");
  if (!fields.length) return;

  function daysInMonth(year, month) {          // month is 1-12
    return new Date(year, month, 0).getDate();
  }

  /* Rebuild "yyyy-mm-dd" from what is in the box. Dashes (or slashes) already there keep
     each part in place, so editing the month does not shift digits into the day; digits
     typed at the end flow on to the next part. */
  var WIDTH = [4, 2, 2];

  function shape(raw) {
    var text = String(raw || "");
    var parts = ["", "", ""];
    var seg = 0;
    for (var i = 0; i < text.length; i++) {
      var c = text.charAt(i);
      if (c < "0" || c > "9") {                       // a separator closes a started part
        if (parts[seg] !== "" && seg < 2) seg++;
        continue;
      }
      if (parts[seg].length === WIDTH[seg]) {         // part full: move on, or stop at the day
        if (seg === 2) break;
        seg++;
      }
      parts[seg] += c;
      if (seg === 1) parts[1] = fixMonth(parts[1]);
      if (parts[seg].length === WIDTH[seg] && seg < 2 && i + 1 < text.length &&
          text.charAt(i + 1) >= "0" && text.charAt(i + 1) <= "9") {
        seg++;
      }
    }
    if (parts[2]) parts[2] = fixDay(parts[2], parts[0], parts[1]);
    return parts[0] + (parts[1] || parts[2] ? "-" + parts[1] : "") + (parts[2] ? "-" + parts[2] : "");
  }

  function fixMonth(m) {
    if (m.length === 1 && m > "1") return "0" + m;   // 2-9 can only be 02-09
    if (m.length === 2) {
      if (m === "00") return "01";
      if (parseInt(m, 10) > 12) return "12";
    }
    return m;
  }

  function fixDay(d, y, m) {
    if (d.length === 1 && d > "3") return "0" + d;   // 4-9 can only be 04-09
    if (d.length === 2) {
      var max = (y.length === 4 && m.length === 2)
        ? daysInMonth(parseInt(y, 10), parseInt(m, 10)) : 31;
      if (d === "00") return "01";
      if (parseInt(d, 10) > max) return String(max);
    }
    return d;
  }

  /* On leaving the field, a single-digit month or day ("2026-4", "2026-11-3") gets its 0. */
  function finish(value) {
    var parts = shape(value).split("-");
    if (parts[1] && parts[1].length === 1 && parts[1] !== "0") parts[1] = "0" + parts[1];
    if (parts[2] && parts[2].length === 1 && parts[2] !== "0") parts[2] = "0" + parts[2];
    return parts.join("-");
  }

  function digitsBefore(value, pos) {
    return value.slice(0, pos).replace(/\D/g, "").length;
  }

  function caretAfterDigits(value, n) {
    if (n <= 0) return 0;
    var seen = 0;
    for (var i = 0; i < value.length; i++) {
      if (/\d/.test(value.charAt(i)) && ++seen === n) return i + 1;
    }
    return value.length;
  }

  function isComplete(value) {
    return /^\d{4}-\d{2}-\d{2}$/.test(value);
  }

  Array.prototype.forEach.call(fields, function (input) {
    var box    = input.closest(".date-field");
    var picker = box && box.querySelector(".date-field-picker");
    var button = box && box.querySelector(".date-field-btn");

    function reshape() {
      var before = input.value;
      var atEnd  = input.selectionStart === before.length;
      var n      = digitsBefore(before, input.selectionStart || 0);
      var after  = shape(before);
      if (after === before) return;
      input.value = after;
      if (document.activeElement === input) {
        var pos = atEnd ? after.length : caretAfterDigits(after, n);
        input.setSelectionRange(pos, pos);
      }
    }

    input.addEventListener("input", reshape);
    input.addEventListener("blur", function () {
      var done = finish(input.value);
      if (done !== input.value) input.value = done;
    });
    if (input.value) input.value = finish(input.value);

    /* Calendar button: uses the browser's picker where it can be opened from script. */
    if (picker && button && typeof picker.showPicker === "function") {
      button.hidden = false;
      button.addEventListener("click", function () {
        picker.value = isComplete(input.value) ? input.value : "";
        try {
          picker.showPicker();
        } catch (e) {
          input.focus();
        }
      });
      picker.addEventListener("change", function () {
        if (picker.value) {
          input.value = shape(picker.value);
          input.dispatchEvent(new Event("input", {bubbles: true}));
          input.focus();
        }
      });
    }
  });
}());
