/* Home page & Game page orchestration (no build step required). */

(function () {
  const page = document.body.dataset.page;

  async function parseErrorMessage(response) {
    try {
      const data = await response.json();
      if (typeof data.detail === "string") return data.detail;
      if (Array.isArray(data.detail) && data.detail[0]?.msg) return data.detail[0].msg;
    } catch {
      // Fallback below
    }
    if (response.status === 429) return "You've hit the rate limit for now. Please try again shortly.";
    return "Something went wrong while talking to the server. Please try again.";
  }

  function initHomePage() {
    const form = document.getElementById("create-form");
    const input = document.getElementById("interest-input");
    const submitBtn = document.getElementById("create-btn");
    const loadingBox = document.getElementById("loading-box");
    const loadingTitle = document.getElementById("loading-title");
    const errorBox = document.getElementById("error-box");
    const errorMessage = document.getElementById("error-message");

    const loadingSteps = [
      "Profiling your interest…",
      "Searching Wikipedia for grounded facts…",
      "Designing your puzzle…",
      "Fact-checking every claim against the source…",
      "Blind-solving the puzzle to make sure it's fair…",
    ];
    let stepTimer = null;

    function startLoading() {
      errorBox.classList.add("hidden");
      loadingBox.classList.remove("hidden");
      submitBtn.disabled = true;
      input.disabled = true;
      submitBtn.textContent = "Building…";
      let stepIdx = 0;
      loadingTitle.textContent = loadingSteps[stepIdx];
      stepTimer = window.setInterval(() => {
        stepIdx = Math.min(stepIdx + 1, loadingSteps.length - 1);
        loadingTitle.textContent = loadingSteps[stepIdx];
      }, 2400);
    }

    function stopLoading() {
      if (stepTimer) {
        window.clearInterval(stepTimer);
        stepTimer = null;
      }
      loadingBox.classList.add("hidden");
      submitBtn.disabled = false;
      input.disabled = false;
      submitBtn.textContent = "Make a game →";
    }

    function showError(msg) {
      errorMessage.textContent = msg;
      errorBox.classList.remove("hidden");
    }

    document.querySelectorAll("[data-example]").forEach((chip) => {
      chip.addEventListener("click", () => {
        input.value = chip.dataset.example || "";
        input.focus();
      });
    });

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const interest = input.value.trim();
      if (interest.length < 2) {
        showError("Please enter a topic with at least a couple of characters.");
        return;
      }

      startLoading();
      try {
        const res = await fetch("/api/games", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ interest }),
        });
        if (!res.ok) {
          throw new Error(await parseErrorMessage(res));
        }
        const data = await res.json();
        window.location.href = data.path || `/g/${data.game_id}`;
      } catch (err) {
        stopLoading();
        showError(err.message || "Could not generate a game right now.");
      }
    });
  }

  async function initGamePage() {
    const loadingEl = document.getElementById("game-loading");
    const errorEl = document.getElementById("game-error");
    const errorMsgEl = document.getElementById("game-error-message");
    const shellEl = document.getElementById("game-shell");

    const parts = window.location.pathname.split("/").filter(Boolean);
    const gameId = parts[parts.length - 1];

    try {
      const res = await fetch(`/api/games/${encodeURIComponent(gameId)}`);
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      const game = await res.json();
      loadingEl.classList.add("hidden");
      shellEl.classList.remove("hidden");

      document.title = `${game.public_spec.title} — Duub`;
      const fmtBadge = document.getElementById("format-badge");
      fmtBadge.textContent = game.format.toUpperCase();
      fmtBadge.className = `badge badge--${game.format}`;
      document.getElementById("interest-badge").textContent = game.interest;
      document.getElementById("game-title").textContent = game.public_spec.title;
      document.getElementById("game-prompt").textContent = game.public_spec.prompt;

      const shareUrl = window.location.href;
      document.getElementById("share-url-text").textContent = shareUrl;
      const copyBtn = document.getElementById("copy-link-btn");
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(shareUrl);
          copyBtn.textContent = "Copied!";
          window.setTimeout(() => (copyBtn.textContent = "Copy link"), 1800);
        } catch {
          copyBtn.textContent = "Select URL above";
        }
      });

      // Populate Wikipedia sources
      const sourceList = document.getElementById("source-list");
      sourceList.innerHTML = "";
      (game.sources || []).forEach((src) => {
        const li = document.createElement("li");
        const a = document.createElement("a");
        a.href = src.url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = `${src.title} ↗`;
        li.appendChild(a);
        sourceList.appendChild(li);
      });

      // Wire 1-5 rating buttons
      const rateStatus = document.getElementById("rate-status");
      const rateButtons = Array.from(document.querySelectorAll(".rate-btn"));
      rateButtons.forEach((btn) => {
        btn.addEventListener("click", async () => {
          const rating = Number(btn.dataset.rating);
          rateButtons.forEach((b) => b.classList.toggle("is-selected", b === btn));
          rateStatus.textContent = "Saving…";
          try {
            const r = await fetch(`/api/games/${encodeURIComponent(gameId)}/rate`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ rating }),
            });
            if (!r.ok) throw new Error();
            rateStatus.textContent = `Thanks! You rated this ${rating}/5.`;
          } catch {
            rateStatus.textContent = "Couldn't save rating right now.";
          }
        });
      });

      // Mount format plug-in screen
      const renderer = window.DuubScreens && window.DuubScreens[game.format];
      if (!renderer) {
        throw new Error(`No browser screen registered for format "${game.format}".`);
      }

      renderer({
        container: document.getElementById("game-stage"),
        resultContainer: document.getElementById("result-stage"),
        publicSpec: game.public_spec,
        onCheck: async (movePayload) => {
          const checkRes = await fetch(`/api/games/${encodeURIComponent(gameId)}/check`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(movePayload),
          });
          if (!checkRes.ok) {
            throw new Error(await parseErrorMessage(checkRes));
          }
          return checkRes.json();
        },
        onSubmit: async (submission) => {
          const submitRes = await fetch(`/api/games/${encodeURIComponent(gameId)}/submit`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(submission),
          });
          if (!submitRes.ok) {
            throw new Error(await parseErrorMessage(submitRes));
          }
          return submitRes.json();
        },
      });
    } catch (err) {
      loadingEl.classList.add("hidden");
      errorEl.classList.remove("hidden");
      errorMsgEl.textContent = err.message || "Game not found.";
    }
  }

  if (page === "home") {
    initHomePage();
  } else if (page === "game") {
    initGamePage();
  }
})();
