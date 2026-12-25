function initChatbotModule(ctx = {}) {
  const promptInput = document.getElementById("prompt-input");
  const autocompleteBox = document.getElementById("dish-autocomplete-box");
  const plusMenu = document.getElementById("plus-menu");
  const attachmentsPreview = document.getElementById("attachments-preview");
  const chatForm = document.getElementById("chat-form");
  const thinkingIndicator = document.getElementById("thinking-indicator");
  const thinkingLabel = document.getElementById("thinking-label");

  let pendingFiles = [];

  function setThinkingState(isThinking, customText = "AI đang suy nghĩ...") {
    if (!thinkingIndicator) return;
    if (thinkingLabel && customText) {
      thinkingLabel.textContent = customText;
    }
    thinkingIndicator.classList.toggle("hidden", !isThinking);
    const list = document.getElementById("messages-list");
    if (list && isThinking) {
      list.scrollTop = list.scrollHeight;
    }
  }

  function autoResizeInput() {
    if (!promptInput) return;
    promptInput.style.height = "auto";
    promptInput.style.height = `${Math.min(promptInput.scrollHeight, 92)}px`;
  }

  function renderAutocomplete() {
    if (!promptInput || !autocompleteBox) return;
    const raw = (promptInput.value || "").trim().toLowerCase();
    if (raw.length < 2) {
      autocompleteBox.classList.add("hidden");
      return;
    }

    const cravingMatch = raw.match(/thèm\s+(.+)$/i);
    const query = (cravingMatch ? cravingMatch[1] : raw).trim();
    if (query.length < 2) {
      autocompleteBox.classList.add("hidden");
      return;
    }

    const dishes = typeof ctx.getDishes === "function" ? ctx.getDishes() : [];
    const cfg = window.NBConfig;
    const matches = dishes
      .map((d) => ({ dish: d, score: cfg ? cfg.scoreDishMatch(d, query) : 0 }))
      .filter((x) => x.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 6)
      .map((x) => x.dish);

    if (!matches.length) {
      autocompleteBox.classList.add("hidden");
      return;
    }

    autocompleteBox.classList.remove("hidden");
    autocompleteBox.innerHTML = matches
      .map((d) => {
        const safeName = ctx.escapeHtml ? ctx.escapeHtml(d.name) : d.name;
        const safePrice = ctx.formatVnd ? ctx.formatVnd(d.price) : `${d.price}đ`;
        return `
          <button type="button" class="autocomplete-item" data-name="${safeName}">
            <span><strong>${safeName}</strong> • ${Math.round(d.kcal)} kcal</span>
            <span>${safePrice}</span>
          </button>
        `;
      })
      .join("");

    autocompleteBox.querySelectorAll(".autocomplete-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const picked = btn.dataset.name || "";
        promptInput.value = `Hôm nay tôi thèm ${picked}`;
        autocompleteBox.classList.add("hidden");
        autoResizeInput();
        promptInput.focus();
      });
    });
  }

  promptInput?.addEventListener("input", () => {
    autoResizeInput();
    renderAutocomplete();
  });

  promptInput?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      chatForm?.requestSubmit();
    }
  });

  function renderPending() {
    if (!attachmentsPreview) return;
    if (!pendingFiles.length) {
      attachmentsPreview.innerHTML = "";
      attachmentsPreview.classList.add("hidden");
      return;
    }
    attachmentsPreview.classList.remove("hidden");
    attachmentsPreview.innerHTML = pendingFiles
      .map((f, i) => {
        const safeName = ctx.escapeHtml ? ctx.escapeHtml(f.name) : f.name;
        return `
          <span class="preview-item">
            ${f.isImage && f.previewUrl ? `<img src="${f.previewUrl}" alt="${safeName}" />` : "<span>📎</span>"}
            <span>${safeName}</span>
            <button type="button" class="preview-remove" data-idx="${i}" title="Xóa tệp">×</button>
          </span>
        `;
      })
      .join("");

    attachmentsPreview.querySelectorAll(".preview-remove").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.idx);
        const removed = pendingFiles[idx];
        if (removed?.previewUrl) URL.revokeObjectURL(removed.previewUrl);
        pendingFiles.splice(idx, 1);
        renderPending();
      });
    });
  }

  function addFiles(list) {
    if (!list?.length) return;
    Array.from(list).forEach((file) => {
      const isImage = file.type.startsWith("image/");
      pendingFiles.push({
        name: file.name,
        size: file.size,
        type: file.type,
        isImage,
        previewUrl: isImage ? URL.createObjectURL(file) : "",
      });
    });
    renderPending();
  }

  function triggerSend(text, filesCopy) {
    const cleanText = String(text || "").trim();
    if (!cleanText && !filesCopy.length) return;

    const lower = cleanText.toLowerCase();
    const thinkingMsg =
      lower.includes("thèm") || lower.includes("tối ưu") || lower.includes("thực đơn") || lower.includes("đổi") || lower.includes("thay")
        ? "AI đang tối ưu thực đơn & ngân sách..."
        : "AI đang phân tích câu hỏi...";

    setThinkingState(true, thinkingMsg);

    if (typeof ctx.onSendMessage === "function") {
      ctx.onSendMessage(cleanText, filesCopy);
    }
  }

  document.getElementById("plus-btn")?.addEventListener("click", (e) => {
    e.stopPropagation();
    plusMenu?.classList.toggle("hidden");
  });

  document.addEventListener("click", (e) => {
    if (plusMenu && !plusMenu.contains(e.target) && e.target.id !== "plus-btn") {
      plusMenu.classList.add("hidden");
    }
    if (autocompleteBox && !autocompleteBox.contains(e.target) && e.target !== promptInput) {
      autocompleteBox.classList.add("hidden");
    }
  });

  document.getElementById("pick-image-btn")?.addEventListener("click", () => {
    plusMenu?.classList.add("hidden");
    document.getElementById("image-picker")?.click();
  });

  document.getElementById("pick-file-btn")?.addEventListener("click", () => {
    plusMenu?.classList.add("hidden");
    document.getElementById("file-picker")?.click();
  });

  document.getElementById("image-picker")?.addEventListener("change", (e) => {
    addFiles(e.target.files);
    e.target.value = "";
  });

  document.getElementById("file-picker")?.addEventListener("change", (e) => {
    addFiles(e.target.files);
    e.target.value = "";
  });

  document.querySelectorAll(".quick-prompt-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const promptText = chip.dataset.prompt || chip.textContent?.trim() || "";
      triggerSend(promptText, []);
    });
  });

  chatForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    autocompleteBox?.classList.add("hidden");
    const text = (promptInput?.value || "").trim();
    if (!text && !pendingFiles.length) return;

    const filesCopy = [...pendingFiles];
    if (promptInput) {
      promptInput.value = "";
      promptInput.style.height = "auto";
    }
    pendingFiles = [];
    renderPending();
    triggerSend(text, filesCopy);
  });

  document.getElementById("clear-btn")?.addEventListener("click", () => {
    pendingFiles.forEach((f) => {
      if (f.previewUrl) URL.revokeObjectURL(f.previewUrl);
    });
    pendingFiles = [];
    renderPending();
    setThinkingState(false);
    if (typeof ctx.onClearChat === "function") {
      ctx.onClearChat();
    }
  });

  return {
    setThinking: setThinkingState,
    focusInput: () => promptInput?.focus(),
    sendPrompt: (text) => triggerSend(text, []),
  };
}
