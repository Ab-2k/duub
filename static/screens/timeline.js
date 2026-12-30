/* Timeline game plug-in renderer (desktop drag-and-drop + mobile up/down buttons). */

window.DuubScreens = window.DuubScreens || {};

window.DuubScreens.timeline = function renderTimelineScreen({
  container,
  resultContainer,
  publicSpec,
  onSubmit,
}) {
  const state = {
    order: publicSpec.events.map((e) => e.id),
    locked: false,
    draggingId: null,
  };

  const eventById = new Map(publicSpec.events.map((e) => [e.id, e]));

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function moveItem(fromIndex, toIndex) {
    if (state.locked) return;
    if (toIndex < 0 || toIndex >= state.order.length || fromIndex === toIndex) return;
    const copy = state.order.slice();
    const [moved] = copy.splice(fromIndex, 1);
    copy.splice(toIndex, 0, moved);
    state.order = copy;
    drawList();
  }

  function drawList(slotResults = null) {
    container.innerHTML = `
      <div class="timeline-ends">
        <span>↑ Earliest</span>
        <span>Latest ↓</span>
      </div>
      <ol class="timeline-list" id="tl-list"></ol>
      <div class="submit-row">
        <span class="drag-hint">
          ${state.locked ? "Locked in! See verified dates below." : "Drag cards or tap ↑ / ↓ to reorder."}
        </span>
        <button id="tl-submit-btn" class="btn btn--primary" type="button" ${state.locked ? "disabled" : ""}>
          ${state.locked ? "Submitted" : "Check my order"}
        </button>
      </div>
    `;

    const listEl = container.querySelector("#tl-list");
    state.order.forEach((eventId, idx) => {
      const event = eventById.get(eventId);
      const li = document.createElement("li");
      li.className = "timeline-item";
      li.dataset.id = eventId;
      li.dataset.index = String(idx);

      if (state.locked) {
        li.classList.add("is-locked");
        if (slotResults && slotResults[idx]) {
          li.classList.add(slotResults[idx].is_correct ? "is-correct" : "is-wrong");
        }
      } else {
        li.draggable = true;
      }

      li.innerHTML = `
        <div class="slot-index">${idx + 1}</div>
        <div class="event-body">
          <p class="event-label">${escapeHtml(event.label)}</p>
          <p class="event-desc">${escapeHtml(event.description)}</p>
        </div>
        ${
          state.locked
            ? ""
            : `
          <div class="event-controls">
            <button class="move-btn" type="button" data-dir="-1" aria-label="Move up" ${idx === 0 ? "disabled" : ""}>↑</button>
            <button class="move-btn" type="button" data-dir="1" aria-label="Move down" ${idx === state.order.length - 1 ? "disabled" : ""}>↓</button>
          </div>
        `
        }
      `;

      // Touch & keyboard-friendly buttons
      li.querySelectorAll(".move-btn").forEach((btn) => {
        btn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          const dir = Number(btn.dataset.dir);
          moveItem(idx, idx + dir);
        });
      });

      // Desktop drag-and-drop
      if (!state.locked) {
        li.addEventListener("dragstart", (ev) => {
          state.draggingId = eventId;
          li.classList.add("is-dragging");
          ev.dataTransfer.effectAllowed = "move";
          ev.dataTransfer.setData("text/plain", eventId);
        });
        li.addEventListener("dragend", () => {
          state.draggingId = null;
          li.classList.remove("is-dragging");
          listEl.querySelectorAll(".is-drop-target").forEach((el) => el.classList.remove("is-drop-target"));
        });
        li.addEventListener("dragover", (ev) => {
          ev.preventDefault();
          ev.dataTransfer.dropEffect = "move";
          if (state.draggingId && state.draggingId !== eventId) {
            li.classList.add("is-drop-target");
          }
        });
        li.addEventListener("dragleave", () => {
          li.classList.remove("is-drop-target");
        });
        li.addEventListener("drop", (ev) => {
          ev.preventDefault();
          li.classList.remove("is-drop-target");
          const fromId = state.draggingId || ev.dataTransfer.getData("text/plain");
          const fromIdx = state.order.indexOf(fromId);
          if (fromIdx !== -1 && fromIdx !== idx) {
            moveItem(fromIdx, idx);
          }
        });
      }

      listEl.appendChild(li);
    });

    const submitBtn = container.querySelector("#tl-submit-btn");
    submitBtn.addEventListener("click", async () => {
      if (state.locked) return;
      submitBtn.disabled = true;
      submitBtn.textContent = "Checking…";
      try {
        const result = await onSubmit({ ordered_event_ids: state.order.slice() });
        state.locked = true;
        drawList(result.per_slot);
        renderResult(result);
      } catch (err) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Check my order";
        resultContainer.classList.remove("hidden");
        resultContainer.innerHTML = `
          <div class="status-box status-box--error">
            <div>
              <p class="status-title">Could not submit your answer</p>
              <p class="status-sub">${escapeHtml(err.message || "Please try again.")}</p>
            </div>
          </div>
        `;
      }
    });
  }

  function renderResult(result) {
    resultContainer.classList.remove("hidden");
    const headline = result.is_perfect
      ? "Perfect timeline!"
      : result.score >= result.max_score - 2
      ? "So close!"
      : "Good run — check the verified order below.";

    const revealItems = result.correct_order
      .map(
        (ev, idx) => `
        <li class="reveal-card">
          <div class="reveal-top">
            <strong>${idx + 1}. ${escapeHtml(ev.label)}</strong>
            <span class="date-pill">${escapeHtml(ev.date_display)}</span>
          </div>
          <p class="event-desc">${escapeHtml(ev.description)}</p>
          <p class="evidence">
            “${escapeHtml(ev.evidence_quote)}” — <em>${escapeHtml(ev.source_title)}</em>
          </p>
        </li>
      `
      )
      .join("");

    const funFactHtml = result.fun_fact
      ? `<div class="fun-fact"><strong>Bonus fact:</strong> ${escapeHtml(result.fun_fact)}</div>`
      : "";

    const pairPct = Math.round((result.pairwise_accuracy || 0) * 100);

    resultContainer.innerHTML = `
      <div class="score-banner ${result.is_perfect ? "score-banner--perfect" : ""}">
        <div>
          <div class="score-big">${result.score} / ${result.max_score}</div>
          <p class="event-desc" style="margin-top:6px;">${headline}</p>
        </div>
        <span class="badge">${pairPct}% relative order</span>
      </div>

      <div class="reveal-section">
        <h2>Verified timeline</h2>
        <ol class="reveal-list">${revealItems}</ol>
        ${funFactHtml}
      </div>
    `;
    resultContainer.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  drawList();
};
