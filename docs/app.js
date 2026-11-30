"use strict";

(function initQuickStart() {
  const SNIPPETS = {
    claude: {
      lean: {
        label: "Claude Code \u00b7 Lean Edition",
        command: [
          "git clone -b claude https://github.com/gocgirardcb/agentic-command-system.git acs-claude",
          "python3 acs-claude/tools/uccs.py install --track lean --with-settings --with-hooks /path/to/your-project",
          "# In Claude Code:",
          "/uccs-start Project: my-app \u2014 Mode: Guided \u2014 Task: <your task>"
        ].join("\n")
      },
      pipeline: {
        label: "Claude Code \u00b7 Pipeline Track",
        command: [
          "git clone -b claude https://github.com/gocgirardcb/agentic-command-system.git acs-claude",
          "python3 acs-claude/tools/uccs.py install --track pipeline --pack build --with-settings --with-hooks /path/to/your-project",
          "claude --agent uccs-orchestrator"
        ].join("\n")
      }
    },
    gemini: {
      lean: {
        label: "Google Antigravity \u00b7 Lean Edition",
        command: [
          "git clone -b gemini https://github.com/gocgirardcb/agentic-command-system.git acs-gemini",
          "python3 acs-gemini/tools/uccs.py install --track lean --with-hooks /path/to/your-project",
          "# Optional plugin bundle: add --as-plugin",
          "# In Google Antigravity:",
          "Start UCCS \u2014 Project: my-app \u2014 Mode: Guided \u2014 Task: <your task>"
        ].join("\n")
      },
      pipeline: {
        label: "Google Antigravity \u00b7 Pipeline Track",
        command: [
          "git clone -b gemini https://github.com/gocgirardcb/agentic-command-system.git acs-gemini",
          "python3 acs-gemini/tools/uccs.py install --track pipeline --pack build --with-hooks /path/to/your-project",
          "# Commit docs/uccs/, then start uccs-orchestrator in Google Antigravity with: Start UCCS"
        ].join("\n")
      }
    }
  };

  const editionButtons = document.querySelectorAll("[data-edition]");
  const trackButtons = document.querySelectorAll("[data-track]");
  const codeEl = document.getElementById("quickstart-code");
  const labelEl = document.getElementById("snippet-label");
  const copyBtn = document.getElementById("copy-btn");
  const copyStatusEl = document.getElementById("copy-status");

  if (!codeEl || !labelEl || !copyBtn || !copyStatusEl) {
    return;
  }

  const state = {
    edition: "claude",
    track: "lean",
    statusTimer: null
  };

  function renderSnippet() {
    const editionGroup = SNIPPETS[state.edition];
    const entry = editionGroup ? editionGroup[state.track] : null;
    if (!entry) {
      return;
    }

    labelEl.textContent = entry.label;
    codeEl.textContent = entry.command;

    editionButtons.forEach(function updateEditionBtn(btn) {
      const isSelected = btn.getAttribute("data-edition") === state.edition;
      btn.classList.toggle("is-active", isSelected);
      btn.setAttribute("aria-pressed", String(isSelected));
    });

    trackButtons.forEach(function updateTrackBtn(btn) {
      const isSelected = btn.getAttribute("data-track") === state.track;
      btn.classList.toggle("is-active", isSelected);
      btn.setAttribute("aria-pressed", String(isSelected));
    });
  }

  function showCopyFeedback(message) {
    if (state.statusTimer !== null) {
      window.clearTimeout(state.statusTimer);
    }
    copyStatusEl.textContent = message;
    state.statusTimer = window.setTimeout(function clearStatus() {
      copyStatusEl.textContent = "";
      state.statusTimer = null;
    }, 2000);
  }

  function fallbackCopy(text) {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.className = "sr-only-copy";
    document.body.appendChild(textarea);
    textarea.focus({ preventScroll: true });
    textarea.select();

    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (_err) {
      copied = false;
    } finally {
      document.body.removeChild(textarea);
      if (copyBtn) {
        copyBtn.focus({ preventScroll: true });
      }
    }
    return copied;
  }

  function handleCopy() {
    const text = codeEl.textContent || "";
    if (!text) {
      return;
    }

    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).then(
        function onSuccess() {
          showCopyFeedback("Copied!");
        },
        function onReject() {
          const ok = fallbackCopy(text);
          showCopyFeedback(ok ? "Copied!" : "Copy failed — select manually");
        }
      );
      return;
    }

    const ok = fallbackCopy(text);
    showCopyFeedback(ok ? "Copied!" : "Copy failed — select manually");
  }

  editionButtons.forEach(function bindEdition(btn) {
    btn.addEventListener("click", function onEditionClick() {
      const next = btn.getAttribute("data-edition");
      if (next && Object.prototype.hasOwnProperty.call(SNIPPETS, next)) {
        state.edition = next;
        renderSnippet();
      }
    });
  });

  trackButtons.forEach(function bindTrack(btn) {
    btn.addEventListener("click", function onTrackClick() {
      const next = btn.getAttribute("data-track");
      if (next && Object.prototype.hasOwnProperty.call(SNIPPETS[state.edition], next)) {
        state.track = next;
        renderSnippet();
      }
    });
  });

  copyBtn.addEventListener("click", handleCopy);

  renderSnippet();
})();
