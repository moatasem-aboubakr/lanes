/* Kanban drag-and-drop (FR-12).
   Uses the native HTML5 Drag and Drop API. The DOM is updated optimistically, then POST /api/tasks/<id>/move
   saves the new stage and position. If the server refuses the move (e.g. WIP limit, permissions) the card
   snaps back.

   The board may hide tasks (filters, archived tasks), so places are counted in the server's order of the
   whole stage: each card carries its place there (data-position) and each column its number of tasks
   (data-task-count). A drop names the place of the card it lands above, so a reload shows exactly what the
   user saw. WIP limits count every active task of the stage, as the server does (data-active-count).

   Cards are dragged only by those who may move tasks, and only while the board shows the manual order
   (FR-27): the server marks the board data-editable="1" then. */
(function () {
  "use strict";
  var board = document.querySelector("[data-board]");
  if (!board || board.getAttribute("data-editable") !== "1") return;

  var FAILED = "Could not move the task. Reload the page and try again.";
  var csrf = document.querySelector("meta[name=csrf-token]").getAttribute("content");
  var dragged = null;
  var origin = null; // { parent, next } to restore on failure
  var placeholder = document.createElement("div");
  placeholder.className = "drop-placeholder";

  function number(el, name) {
    return parseInt(el.getAttribute(name), 10) || 0;
  }

  function cardsIn(zone) {
    return Array.prototype.filter.call(zone.querySelectorAll(".task-card"), function (c) { return c !== dragged; });
  }

  function indexFor(zone, y) {
    var cards = cardsIn(zone);
    for (var i = 0; i < cards.length; i++) {
      var box = cards[i].getBoundingClientRect();
      if (y < box.top + box.height / 2) return i;
    }
    return cards.length;
  }

  function wipBlocked(column) {
    var wip = number(column, "data-wip");
    return !!wip && !column.contains(dragged) && number(column, "data-active-count") >= wip;
  }

  /* The column after a move: the counter, the WIP meter (segments up to 12 slots, a bar above), the active-task
     count the WIP check uses, and whether it is full (no quick add then). */
  function setCount(column, count) {
    var wip = number(column, "data-wip");
    column.setAttribute("data-active-count", count);
    column.classList.toggle("at-limit", !!wip && count >= wip);
    var counter = column.querySelector("[data-count]");
    counter.textContent = wip ? count + "/" + wip : String(count);
    counter.classList.toggle("over", !!wip && count > wip);
    counter.classList.toggle("full", !!wip && count === wip);
    var meter = column.querySelector("[data-wip-meter]");
    if (!meter) return;
    meter.classList.toggle("over", count > wip);
    meter.classList.toggle("full", count === wip);
    meter.setAttribute("aria-label", count + " of " + wip + " work-in-progress slots used");
    if (meter.classList.contains("wip-bar")) {
      meter.firstElementChild.style.width = Math.min(count * 100 / wip, 100) + "%";
    } else {
      Array.prototype.forEach.call(meter.children, function (slot, i) { slot.classList.toggle("on", i < count); });
    }
  }

  /* A column's story points (FR-23): the total of its active tasks' estimates, shown only above zero. */
  function addPoints(column, delta) {
    var total = column.querySelector("[data-points]");
    var points = number(total, "data-points") + delta;
    total.setAttribute("data-points", points);
    total.textContent = points + (points === 1 ? " pt" : " pts");
    total.hidden = points <= 0;
  }

  /* The card's due date takes the due state the server computed after the move (FR-14). */
  function setDueState(card, status) {
    var chip = card.querySelector("[data-due-chip]");
    if (!chip) return;
    chip.classList.remove("overdue", "soon", "complete");
    var state = { overdue: "overdue", soon: "soon", done: "complete" }[status];
    if (state) chip.classList.add(state);
  }

  /* Where the server should put a dropped card: the place of the card now below it, one less when the card
     moved down its own column (it leaves its old place first); after the last card, the column's task count,
     which the server reads as its end. */
  function dropPosition(card, column, source, oldPosition) {
    var below = card.nextElementSibling;
    while (below && !below.classList.contains("task-card")) below = below.nextElementSibling;
    if (!below) return number(column, "data-task-count");
    var position = number(below, "data-position");
    return column === source && oldPosition < position ? position - 1 : position;
  }

  /* The server numbered both columns 0..n again: the card left its old place and took the new one. */
  function renumber(card, source, oldPosition, column, newPosition) {
    function shift(within, from, step) {
      within.querySelectorAll(".task-card").forEach(function (other) {
        var position = number(other, "data-position");
        if (other !== card && position >= from) other.setAttribute("data-position", position + step);
      });
    }
    shift(source, oldPosition + 1, -1);
    shift(column, newPosition, 1);
    card.setAttribute("data-position", newPosition);
    if (column !== source) {
      source.setAttribute("data-task-count", number(source, "data-task-count") - 1);
      column.setAttribute("data-task-count", number(column, "data-task-count") + 1);
    }
  }

  board.addEventListener("dragstart", function (event) {
    var card = event.target.closest && event.target.closest(".task-card[draggable=true]");
    if (!card) return;
    dragged = card;
    origin = { parent: card.parentNode, next: card.nextSibling };
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", card.getAttribute("data-task-id"));
    requestAnimationFrame(function () { card.classList.add("dragging"); });
  });

  /* Only the column under the pointer is marked: a drop there would be accepted (drag-over) or refused for its
     WIP limit (drag-blocked). Over anything else no column is marked, so a column still marked drag-blocked when
     the drag ends is the full stage the card was released over. */
  function markOnly(column) {
    board.querySelectorAll(".column").forEach(function (c) {
      if (c !== column) c.classList.remove("drag-over", "drag-blocked");
    });
    if (!column) placeholder.remove();
  }

  board.addEventListener("dragend", function (event) {
    var blocked = board.querySelector(".column.drag-blocked");
    if (blocked && event.dataTransfer.dropEffect === "none" && window.LanesToast) {  // dropped on a full stage
      window.LanesToast("“" + blocked.getAttribute("aria-label") + "” has reached its WIP limit of " +
                        blocked.getAttribute("data-wip") + ". Finish or move a task first, or raise the limit.",
                        "error");
    }
    if (dragged) dragged.classList.remove("dragging");
    markOnly(null);
    dragged = null;
  });

  document.addEventListener("dragover", function (event) {  // outside every column (filter bar, page head, ...)
    if (dragged && !(event.target.closest && event.target.closest(".column"))) markOnly(null);
  });

  board.addEventListener("dragover", function (event) {
    if (!dragged) return;
    var column = event.target.closest(".column");
    if (!column) return;
    var zone = column.querySelector("[data-dropzone]");
    markOnly(column);
    if (wipBlocked(column)) {
      column.classList.add("drag-blocked");
      placeholder.remove();
      return; // no preventDefault -> drop not allowed
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    column.classList.add("drag-over");
    var cards = cardsIn(zone);
    var index = indexFor(zone, event.clientY);
    if (index >= cards.length) zone.appendChild(placeholder);
    else zone.insertBefore(placeholder, cards[index]);
  });

  board.addEventListener("drop", function (event) {
    if (!dragged) return;
    var column = event.target.closest(".column");
    if (!column || wipBlocked(column)) return;
    event.preventDefault();
    var card = dragged;
    var undo = origin;
    var source = card.closest(".column");
    var oldPosition = number(card, "data-position");
    var zone = column.querySelector("[data-dropzone]");
    zone.insertBefore(card, placeholder.parentNode === zone ? placeholder : null);
    placeholder.remove();
    var position = dropPosition(card, column, source, oldPosition);
    if (column === source && position === oldPosition) return; // dropped where it was
    card.classList.toggle("done", !!column.querySelector(".stage-done"));

    fetch("/api/tasks/" + card.getAttribute("data-task-id") + "/move", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf, "Accept": "application/json" },
      body: JSON.stringify({ stage_id: number(column, "data-stage-id"), position: position }),
      credentials: "same-origin"
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) throw new Error(data.error || FAILED);
        return data;
      });
    }, function () {
      throw new Error(FAILED);
    }).then(function (data) {
      renumber(card, source, oldPosition, column, data.task.position);
      setDueState(card, data.task.due_status);
      if (column !== source && data.task.estimate) {  // the card took its estimate along
        addPoints(source, -data.task.estimate);
        addPoints(column, data.task.estimate);
      }
      var counts = data.stage_counts || {};
      board.querySelectorAll(".column").forEach(function (c) {
        var id = c.getAttribute("data-stage-id");
        if (counts[id] !== undefined) setCount(c, counts[id]);
      });
    }).catch(function (error) {
      undo.parent.insertBefore(card, undo.next);
      card.classList.toggle("done", !!source.querySelector(".stage-done"));
      if (window.LanesToast) window.LanesToast(error.message, "error");
    });
  });
})();
