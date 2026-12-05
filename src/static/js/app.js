/* Global UI behaviour: theme toggle, the phone navigation drawer, toasts, confirmations, auto-submitting
   filters, the task panel and its comment edit forms, and keyboard shortcuts. No framework, progressive
   enhancement only: every action still works as a plain HTML form without JavaScript. */
(function () {
  "use strict";
  var root = document.documentElement;
  var DISCARD = "You have unsaved changes in this task. Discard them?";

  /* Theme toggle (persisted per browser) */
  document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem("lanes-theme", next); } catch (e) {}
    });
  });

  /* Phone navigation drawer (below 900 px). While it is open the page behind it (and the skip link to it) is
     inert and focus starts on its first link; closing it (Esc, its close button or the scrim) returns focus to
     the menu button. */
  var shell = document.querySelector("[data-shell]");
  var navButton = document.querySelector("[data-nav-open]");
  var skipLink = document.querySelector("[data-skip-link]");
  var navOpen = function () { return !!shell && shell.classList.contains("nav-open"); };
  var setNav = function (open, returnFocus) {
    shell.classList.toggle("nav-open", open);
    shell.querySelector(".main").inert = open;
    if (skipLink) skipLink.inert = open;
    navButton.setAttribute("aria-expanded", String(open));
    if (open) document.querySelector("#sidebar a[href]").focus();
    else if (returnFocus) navButton.focus();
  };
  if (shell && navButton) {
    navButton.addEventListener("click", function () { setNav(true); });
    document.querySelectorAll("[data-nav-close]").forEach(function (el) {
      el.addEventListener("click", function () { setNav(false, true); });
    });
    var phone = window.matchMedia("(max-width: 900px)");
    phone.addEventListener("change", function () { if (!phone.matches && navOpen()) setNav(false); });
  }

  /* Toasts: dismiss on click, auto-hide after 5 s */
  document.querySelectorAll(".toast").forEach(function (toast) {
    var hide = function () { toast.remove(); };
    var btn = toast.querySelector("[data-dismiss]");
    if (btn) btn.addEventListener("click", hide);
    setTimeout(hide, toast.classList.contains("error") ? 8000 : 5000);
  });

  window.LanesToast = function (message, kind) {
    var box = document.querySelector(".toasts");
    if (!box) return;
    var el = document.createElement("div");
    el.className = "toast " + (kind || "");
    el.setAttribute("role", "status");
    el.textContent = message;
    box.appendChild(el);
    setTimeout(function () { el.remove(); }, 6000);
  };

  /* A refused form comes back at its section (the URL's #fragment), where browsers skip autofocus and give the
     focus to the page: once they have, the field that holds what was typed gets it all the same. */
  var refusedField = document.querySelector("main [autofocus]");
  if (refusedField && location.hash) {
    window.addEventListener("load", function () {
      if (document.activeElement === document.body) refusedField.focus();  // unless the user moved it already
    });
  }

  /* Confirm destructive forms */
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.getAttribute("data-confirm"))) event.preventDefault();
    });
  });

  /* Filters apply as soon as a box is ticked or an option is picked with the mouse or by touch. Edge and Chrome
     change a closed select's value on every arrow key, so a select browsed with the keyboard waits for Enter
     (or the form's Apply button) instead of reloading the page on each option. */
  var BROWSE_KEYS = /^(Arrow(Up|Down|Left|Right)|Page(Up|Down)|Home|End)$/;
  document.querySelectorAll("[data-autosubmit]").forEach(function (input) {
    var submit = function () { if (input.form) input.form.requestSubmit(); };
    if (input.tagName !== "SELECT") {
      input.addEventListener("change", submit);
      return;
    }
    var browsing = false;
    input.addEventListener("pointerdown", function () { browsing = false; });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        submit();
        return;
      }
      // Arrows and type-ahead letters step through the options; Alt+Arrow and Space open the list instead.
      browsing = !event.altKey && (BROWSE_KEYS.test(event.key) || (event.key.length === 1 && event.key !== " "));
    });
    input.addEventListener("change", function () { if (!browsing) submit(); });
  });

  /* Close <details> menus when clicking elsewhere */
  document.addEventListener("click", function (event) {
    document.querySelectorAll("details.menu[open]").forEach(function (menu) {
      if (!menu.contains(event.target)) menu.removeAttribute("open");
    });
  });

  /* Keep the board's horizontal scroll position across page reloads */
  var scroller = document.querySelector("[data-board-scroll]");
  if (scroller) {
    var key = "lanes-scroll:" + location.pathname;
    try {
      var saved = sessionStorage.getItem(key);
      if (saved) scroller.scrollLeft = parseInt(saved, 10) || 0;
    } catch (e) {}
    window.addEventListener("beforeunload", function () {
      try { sessionStorage.setItem(key, String(scroller.scrollLeft)); } catch (e) {}
    });
  }

  /* Task panel, a modal dialog. The page behind it is inert and focus starts in it (on the section a link
     pointed to, such as #comments, or on the dialog itself); closing it goes back to the card that opened it.
     Each panel form posts only its own fields, so before one is sent, or the panel is closed, while another
     holds unsaved input, the user is asked first. A form that shows a refused save (data-unsaved) holds
     unsaved input from the start. */
  var panel = document.querySelector("[data-drawer]");
  var panelForms = panel ? Array.prototype.slice.call(panel.querySelectorAll("form")) : [];
  var formState = function (form) { return new URLSearchParams(new FormData(form)).toString(); };
  var savedStates = panelForms.map(function (form) {
    return form.hasAttribute("data-unsaved") ? null : formState(form);
  });
  var unsaved = function (except) {
    return panelForms.some(function (form, i) { return form !== except && formState(form) !== savedStates[i]; });
  };
  var leaving = false;  // the page is being replaced on purpose, after any question was answered
  var closePanel = function (href) {
    if (unsaved(null) && !window.confirm(DISCARD)) return;
    leaving = true;
    window.location.href = href;
  };
  if (panel) {
    document.querySelectorAll("[data-skip-link], .sidebar, .mobilebar, #main > *").forEach(function (el) {
      if (el !== panel && !el.hasAttribute("data-close-drawer")) el.inert = true;
    });
    var section = location.hash && document.getElementById(location.hash.slice(1));
    (section && panel.contains(section) ? section : panel).focus({ preventScroll: true });
    document.querySelectorAll("[data-close-drawer]").forEach(function (link) {
      link.addEventListener("click", function (event) {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return;  // a new tab or window
        event.preventDefault();
        closePanel(link.getAttribute("href"));
      });
    });
    document.addEventListener("submit", function (event) {  // capture: before the form's own confirmation
      if (unsaved(event.target) && !window.confirm(DISCARD)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
    document.addEventListener("submit", function (event) {  // bubble: only a submission that goes ahead
      if (!event.defaultPrevented) leaving = true;
    });
    window.addEventListener("pageshow", function (event) { if (event.persisted) leaving = false; });
    window.addEventListener("beforeunload", function (event) {  // any other way off the page
      if (!leaving && unsaved(null)) {
        event.preventDefault();
        event.returnValue = "";
      }
    });
  } else if (/^#task-\d+$/.test(location.hash)) {
    var card = document.getElementById(location.hash.slice(1));
    if (card) card.focus();
  }

  /* Editing one's own comment (FR-25): Edit opens an inline form, a <details> that works without JavaScript too.
     Here its text box takes the focus, and Cancel closes it in place, as Esc in it does (below). While it is open,
     what was typed into it is unsaved input like any other in the panel; closing it cancels the edit, and the form
     holds the comment's text again. */
  document.querySelectorAll("details.comment-edit").forEach(function (edit) {
    var form = edit.querySelector("form");
    var text = form.querySelector("textarea");
    edit.addEventListener("toggle", function () {
      if (!edit.open) {
        form.reset();
        return;
      }
      text.focus();
      text.setSelectionRange(text.value.length, text.value.length);
    });
    form.querySelector("[data-cancel-edit]").addEventListener("click", function (event) {
      event.preventDefault();
      edit.open = false;
      edit.querySelector("summary").focus();
    });
  });

  /* Keyboard. Esc closes the innermost open thing: the phone navigation; the <details> it is pressed in (a menu,
     the quick add, or a comment edit form, cancelling the edit); other open menus; then the task panel, which
     asks first while one of its forms holds unsaved input. In one of the panel's fields a first Esc only leaves
     the field and keeps what was typed. Ctrl/Cmd+Enter submits the form being edited, and "/" focuses the filter. */
  var FIELD = "textarea, select, input:not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button])";
  document.addEventListener("keydown", function (event) {
    var target = event.target;
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName || "") || target.isContentEditable;
    if (event.key === "Escape" && !event.isComposing && event.keyCode !== 229) {
      var details = target.closest && target.closest("details[open]");
      var menus = document.querySelectorAll("details.menu[open]");
      if (navOpen()) {
        setNav(false, true);
      } else if (details) {
        details.removeAttribute("open");
        details.querySelector("summary").focus();
      } else if (menus.length) {
        menus.forEach(function (menu) { menu.removeAttribute("open"); });
      } else if (panel && panel.contains(target) && target.matches(FIELD)) {
        panel.focus();
      } else if (panel) {
        closePanel(document.querySelector("[data-close-drawer]").getAttribute("href"));
      }
    }
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      var form = target.closest && target.closest("form");
      if (form) { event.preventDefault(); form.requestSubmit(); }
    }
    if (event.key === "/" && !typing) {
      var search = document.querySelector(".filterbar input[name=q], input[name=q]");
      if (search && !search.closest("[inert]")) { event.preventDefault(); search.focus(); }
    }
  });
})();
