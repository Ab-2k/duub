/* Guess-from-Clues plug-in renderer (progressive clues, fewer used = higher score). */

window.DuubScreens = window.DuubScreens || {};

window.DuubScreens.clues = function renderCluesScreen({
  container,
  resultContainer,
  publicSpec,
  onCheck,
  onSubmit,
}) {
  const totalClues = publicSpec.clues.length;
  const ptsPerClue = publicSpec.points_per_clue || 100;

  const state = {
    revealed: 1,
    locked: false,
    feedback: "",
    lastGuess: "",
  };

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function pointsAvailable() {
    return (totalClues - state.revealed + 1) * ptsPerClue;
  }

  async function finalize(guess, gaveUp) {
    state.locked = true;
    draw();
    const result = await onSubmit({
      guess,
      clues_used: state.revealed,
      gave_up: gaveUp,
    });
    renderResult(result);
  }

  function draw() {
    const cluesHtml = publicSpec.clues
      .slice(0, state.revealed)
      .map(
        (c) => `
        <li class="clue-card">
          <span class="clue-num">CLUE ${c.order}</span>
          <p class="clue-text">${escapeHtml(c.text)}</p>
        </li>
      `
      )
      .join("");

    const canRevealMore = state.revealed < totalClues && !state.locked;

    container.innerHTML = `
      <div class="clues-meter">
        <span class="badge">Clue ${state.revealed} of ${totalClues}</span>
        <span class="badge badge--verified">${pointsAvailable()} pts available</span>
      </div>
      <ol class="clue-list">${cluesHtml}</ol>
      ${state.feedback ? `<p class="group-feedback">${escapeHtml(state.feedback)}</p>` : ""}
      ${
        state.locked
          ? ""
          : `
        <form id="clue-form" class="clue-form">
          <div class="input-row">
            <input
              id="clue-guess"
              class="interest-input"
              type="text"
              placeholder="Type your guess…"
              value="${escapeHtml(state.lastGuess)}"
              autocomplete="off"
              maxlength="120"
            >
            <button id="clue-submit" class="btn btn--primary" type="submit">Guess</button>
          </div>
          <div class="group-actions" style="justify-content: space-between;">
            <button id="clue-next" class="btn btn--sm" type="button" ${canRevealMore ? "" : "disabled"}>
              ${canRevealMore ? `Reveal next clue (−${ptsPerClue} pts)` : "All clues revealed"}
            </button>
            <button id="clue-giveup" class="btn btn--sm" type="button">Give up &amp; reveal</button>
          </div>
        </form>
      `
      }
    `;

    const form = container.querySelector("#clue-form");
    const input = container.querySelector("#clue-guess");
    const nextBtn = container.querySelector("#clue-next");
    const giveUpBtn = container.querySelector("#clue-giveup");

    if (form) {
      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const guess = input.value.trim();
        if (!guess) {
          state.feedback = "Enter a guess first, or reveal another clue.";
          draw();
          return;
        }
        state.lastGuess = guess;
        const submitBtn = container.querySelector("#clue-submit");
        submitBtn.disabled = true;
        submitBtn.textContent = "Checking…";
        try {
          const check = await onCheck({ guess });
          if (check.correct) {
            await finalize(guess, false);
          } else {
            state.feedback =
              state.revealed < totalClues
                ? "Not quite! Try another guess or reveal the next clue."
                : "Not quite! Try again or click 'Give up & reveal'.";
            draw();
          }
        } catch (err) {
          state.feedback = err.message || "Could not check guess.";
          draw();
        }
      });
    }

    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        if (state.revealed < totalClues) {
          state.revealed += 1;
          state.feedback = "";
          draw();
        }
      });
    }

    if (giveUpBtn) {
      giveUpBtn.addEventListener("click", async () => {
        await finalize(state.lastGuess, true);
      });
    }
  }

  function renderResult(result) {
    resultContainer.classList.remove("hidden");
    const headline = result.solved
      ? result.clues_used === 1
        ? "Incredible! Solved on Clue 1!"
        : `Solved using ${result.clues_used} clue${result.clues_used === 1 ? "" : "s"}!`
      : `The answer was ${result.answer}.`;

    const allCluesHtml = result.clues
      .map(
        (c) => `
        <li class="reveal-card">
          <div class="reveal-top"><strong>Clue ${c.order}</strong></div>
          <p class="event-desc">${escapeHtml(c.text)}</p>
          <p class="evidence">“${escapeHtml(c.evidence_quote)}” — <em>${escapeHtml(c.source_title)}</em></p>
        </li>
      `
      )
      .join("");

    const funFactHtml = result.fun_fact
      ? `<div class="fun-fact"><strong>Bonus fact:</strong> ${escapeHtml(result.fun_fact)}</div>`
      : "";

    resultContainer.innerHTML = `
      <div class="score-banner ${result.solved ? "score-banner--perfect" : ""}">
        <div>
          <div class="score-big">${result.score} / ${result.max_score}</div>
          <p class="event-desc" style="margin-top:6px;">${escapeHtml(headline)}</p>
        </div>
        <span class="badge">${escapeHtml(result.answer)}</span>
      </div>
      <div class="reveal-section">
        <h2>Answer: ${escapeHtml(result.answer)}</h2>
        <p class="game-prompt" style="margin-bottom:14px;">${escapeHtml(result.summary)}</p>
        <ol class="reveal-list">${allCluesHtml}</ol>
        ${funFactHtml}
      </div>
    `;
    resultContainer.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  draw();
};
