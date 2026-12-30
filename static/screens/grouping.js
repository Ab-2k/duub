/* Grouping puzzle plug-in renderer (4x4 Connections-style grid). */

window.DuubScreens = window.DuubScreens || {};

window.DuubScreens.grouping = function renderGroupingScreen({
  container,
  resultContainer,
  publicSpec,
  onCheck,
  onSubmit,
}) {
  const maxMistakes = publicSpec.max_mistakes || 4;
  const state = {
    remaining: publicSpec.items.slice(),
    selected: new Set(),
    solvedGroups: [],
    mistakes: 0,
    locked: false,
    feedback: "",
  };

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function shuffleRemaining() {
    const arr = state.remaining.slice();
    for (let i = arr.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [arr[i], arr[j]] = [arr[j], arr[i]];
    }
    state.remaining = arr;
    draw();
  }

  async function finishGame() {
    state.locked = true;
    draw();
    const result = await onSubmit({
      solved_group_ids: state.solvedGroups.map((g) => g.id),
      mistakes: state.mistakes,
    });
    renderResult(result);
  }

  function draw() {
    const solvedHtml = state.solvedGroups
      .map(
        (g) => `
        <div class="group-banner group-banner--d${g.difficulty}">
          <div class="group-banner-title">${escapeHtml(g.name)}</div>
          <div class="group-banner-items">${g.items.map(escapeHtml).join(" · ")}</div>
        </div>
      `
      )
      .join("");

    const dotsHtml = Array.from({ length: maxMistakes })
      .map(
        (_, idx) =>
          `<span class="mistake-dot ${idx < maxMistakes - state.mistakes ? "is-alive" : ""}"></span>`
      )
      .join("");

    const tilesHtml = state.remaining
      .map((item) => {
        const isSel = state.selected.has(item);
        return `
          <button
            type="button"
            class="group-tile ${isSel ? "is-selected" : ""}"
            data-item="${escapeHtml(item)}"
            ${state.locked ? "disabled" : ""}
          >
            ${escapeHtml(item)}
          </button>
        `;
      })
      .join("");

    container.innerHTML = `
      <div class="solved-stack">${solvedHtml}</div>
      ${state.remaining.length ? `<div class="group-grid">${tilesHtml}</div>` : ""}
      <div class="mistakes-row">
        <span>Mistakes left:</span>
        <div class="mistake-dots">${dotsHtml}</div>
      </div>
      ${state.feedback ? `<p class="group-feedback">${escapeHtml(state.feedback)}</p>` : ""}
      ${
        state.locked
          ? ""
          : `
        <div class="group-actions">
          <button id="grp-shuffle" class="btn btn--sm" type="button">Shuffle</button>
          <button id="grp-clear" class="btn btn--sm" type="button" ${state.selected.size === 0 ? "disabled" : ""}>Deselect</button>
          <button id="grp-submit" class="btn btn--primary" type="button" ${state.selected.size !== 4 ? "disabled" : ""}>
            Submit group (${state.selected.size}/4)
          </button>
        </div>
      `
      }
    `;

    container.querySelectorAll(".group-tile").forEach((tile) => {
      tile.addEventListener("click", () => {
        if (state.locked) return;
        const item = tile.dataset.item;
        if (state.selected.has(item)) {
          state.selected.delete(item);
        } else if (state.selected.size < 4) {
          state.selected.add(item);
        }
        state.feedback = "";
        draw();
      });
    });

    const shuffleBtn = container.querySelector("#grp-shuffle");
    if (shuffleBtn) shuffleBtn.addEventListener("click", shuffleRemaining);

    const clearBtn = container.querySelector("#grp-clear");
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        state.selected.clear();
        state.feedback = "";
        draw();
      });
    }

    const submitBtn = container.querySelector("#grp-submit");
    if (submitBtn) {
      submitBtn.addEventListener("click", async () => {
        if (state.selected.size !== 4 || state.locked) return;
        submitBtn.disabled = true;
        submitBtn.textContent = "Checking…";
        try {
          const items = Array.from(state.selected);
          const check = await onCheck({ items });
          if (check.correct) {
            state.solvedGroups.push(check.group);
            const matchedSet = new Set(check.group.items);
            state.remaining = state.remaining.filter((it) => !matchedSet.has(it));
            state.selected.clear();
            state.feedback = `Found: ${check.group.name}!`;
            if (state.solvedGroups.length === 4) {
              await finishGame();
              return;
            }
          } else {
            state.mistakes += 1;
            state.feedback = check.is_one_away
              ? "So close — one away!"
              : "Not quite a hidden group. Try another combination.";
            if (state.mistakes >= maxMistakes) {
              state.feedback = "Out of tries! Here are all four verified groups.";
              await finishGame();
              return;
            }
          }
          draw();
        } catch (err) {
          state.feedback = err.message || "Could not check that group.";
          draw();
        }
      });
    }
  }

  function renderResult(result) {
    resultContainer.classList.remove("hidden");
    const headline =
      result.score === result.max_score
        ? result.mistakes === 0
          ? "Flawless 4/4!"
          : "All 4 groups solved!"
        : `Solved ${result.score} of ${result.max_score} groups.`;

    const cards = result.groups
      .map(
        (g) => `
        <li class="reveal-card group-reveal--d${g.difficulty}">
          <div class="reveal-top">
            <strong>${escapeHtml(g.name)}</strong>
            <span class="date-pill">Level ${g.difficulty}</span>
          </div>
          <p class="event-desc"><strong>Items:</strong> ${g.items.map(escapeHtml).join(", ")}</p>
          <p class="event-desc" style="margin-top:4px;">${escapeHtml(g.explanation)}</p>
          <p class="evidence">“${escapeHtml(g.evidence_quote)}” — <em>${escapeHtml(g.source_title)}</em></p>
        </li>
      `
      )
      .join("");

    const funFactHtml = result.fun_fact
      ? `<div class="fun-fact"><strong>Bonus fact:</strong> ${escapeHtml(result.fun_fact)}</div>`
      : "";

    resultContainer.innerHTML = `
      <div class="score-banner ${result.score === result.max_score ? "score-banner--perfect" : ""}">
        <div>
          <div class="score-big">${result.score} / ${result.max_score}</div>
          <p class="event-desc" style="margin-top:6px;">${headline}</p>
        </div>
        <span class="badge">${result.mistakes} mistake${result.mistakes === 1 ? "" : "s"}</span>
      </div>
      <div class="reveal-section">
        <h2>Verified groups</h2>
        <ol class="reveal-list">${cards}</ol>
        ${funFactHtml}
      </div>
    `;
    resultContainer.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  draw();
};
