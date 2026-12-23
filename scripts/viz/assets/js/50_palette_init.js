/* 50_palette_init.js — Win32 handles, Ctrl+K actions, render loop & listeners */

  function buildResizeHandles() {
    const frag = document.createDocumentFragment();
    ["top", "bottom", "left", "right", "top-left", "top-right", "bottom-left", "bottom-right"].forEach(function (edge) {
      frag.appendChild(el("div", {
        className: "resize-handle resize-" + edge,
        "data-resize-edge": edge,
        onMousedown: function (ev) {
          if (ev.button !== 0) return;
          ev.preventDefault();
          ev.stopPropagation();
          callWindowAction("window_start_resize", edge);
        }
      }));
    });
    return frag;
  }

  function buildPaletteActions() {
    const goal = getActiveGoal();
    const api = getDesktopApi();
    const actions = [];
    if (goal) {
      actions.push({ id: "act-tab-today", title: t("palette.actTabToday"), keywords: "today plan сегодня план", priority: 4, run: function () { state.activeTab = "today"; render(); } });
      actions.push({ id: "act-copy-handoff", title: t("palette.actCopyHandoff"), keywords: "handoff prompt copy agent промт старт сессии", priority: 4, run: function () { copySessionHandoff(goal); } });
      actions.push({ id: "act-anti-stupor", title: t("palette.actAntiStupor"), keywords: "start anti stupor начать", priority: 3, run: function () { triggerAntiStupor(goal); } });
      actions.push({ id: "act-tab-structure", title: t("palette.actTabStructure"), keywords: "roadmap map структура", run: function () { state.activeTab = "structure"; render(); } });
      actions.push({ id: "act-tab-cards", title: t("palette.actTabCards"), keywords: "cards fsrs карточки", run: function () { state.activeTab = "cards"; render(); } });
      if (hasActiveFilters()) {
        actions.push({ id: "act-reset-filters", title: t("palette.actResetFilters"), keywords: "filter reset сброс", run: function () { resetAllFilters(); render(); } });
      }
      if (api && typeof api.export_obsidian === "function") {
        actions.push({ id: "act-obsidian", title: t("palette.actObsidian"), keywords: "obsidian export vault экспорт", priority: 2, run: function () { runObsidianExport(goal, null); } });
        if (typeof api.choose_obsidian_folder === "function") {
          actions.push({ id: "act-obsidian-folder", title: t("palette.actObsidianFolder"), keywords: "obsidian folder vault папка", run: function () { chooseFolderAndExportObsidian(goal); } });
        }
      }
    }
    if (api) {
      actions.push({ id: "act-refresh", title: t("palette.actRefresh"), shortcut: "R", keywords: "refresh reload обновить", run: function () { triggerRefresh({ manual: true }); } });
    }
    actions.push({ id: "act-theme", title: t("palette.actTheme"), keywords: "theme dark light тема", run: function () { setTheme(state.theme === "dark" ? "light" : "dark"); } });
    actions.push({ id: "act-lang", title: t("palette.actLang"), keywords: "language ru en язык", run: function () { setLang(state.lang === "ru" ? "en" : "ru"); } });
    return actions;
  }

  function render() {
    syncDocumentPrefs();
    const app = document.getElementById("app");
    app.textContent = "";
    if (isFramelessRuntime()) app.appendChild(buildResizeHandles());

    const goal = getActiveGoal();
    app.appendChild(buildTopbar(goal));

    const ws = el("div", { className: "workspace" });
    const stage = el("main", { className: "stage" });
    if (!goal) {
      stage.appendChild(buildEmptyStage());
      ws.appendChild(stage);
    } else if (state.activeTab === "today") {
      stage.appendChild(buildTodayStage(goal));
      ws.appendChild(stage);
    } else if (state.activeTab === "cards") {
      stage.appendChild(buildCardsStage(goal));
      ws.appendChild(stage);
    } else {
      stage.appendChild(buildRoadmapStage(goal));
      ws.appendChild(stage);
      if (state.selectedNodeId) ws.appendChild(buildInspector(goal));
    }
    app.appendChild(ws);
    app.appendChild(buildStatusbar(goal));
    renderToastSlot();
  }

  /* Global Listeners */
  document.addEventListener("mousedown", function (ev) {
    if (!activePopoverEl) return;
    if (activePopoverEl.contains(ev.target)) return;
    if (ev.target && ev.target.closest && ev.target.closest("[aria-haspopup='menu']")) return;
    closePopover();
  });

  window.addEventListener("resize", function () {
    if (state.popover) closePopover();
  });

  document.addEventListener("keydown", function (ev) {
    if ((ev.ctrlKey || ev.metaKey) && ev.code === "KeyK") {
      ev.preventDefault();
      closePopover();
      if (commandPalette) {
        if (commandPalette.isOpen()) commandPalette.close();
        else commandPalette.open();
      }
      return;
    }
    if (commandPalette && commandPalette.isOpen()) {
      if (ev.key === "Escape") { ev.preventDefault(); commandPalette.close(); }
      return;
    }
    if (ev.key === "F5" || ((ev.ctrlKey || ev.metaKey) && ev.code === "KeyR")) {
      ev.preventDefault();
      triggerRefresh({ manual: true });
      return;
    }
    if (ev.key === "Escape") {
      if (state.popover) { ev.preventDefault(); closePopover(); return; }
      if (isEditableTarget(ev.target)) { ev.target.blur(); return; }
      if (state.editingCardId || state.confirmDeleteCardId) {
        ev.preventDefault();
        state.editingCardId = null;
        state.confirmDeleteCardId = null;
        state.editCardError = "";
        render();
        return;
      }
      if (state.obsidianToast) { ev.preventDefault(); clearToastTimer(); state.obsidianToast = null; renderToastSlot(); return; }
      if (state.compassTargetId) { ev.preventDefault(); state.compassTargetId = null; render(); return; }
      if (state.selectedNodeId && state.activeTab === "structure") {
        ev.preventDefault();
        const g = getActiveGoal();
        if (g) selectNode(g, null, false);
        return;
      }
    }
    if (isEditableTarget(ev.target)) return;
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && ev.code === "KeyZ") {
      if (state.activeTab === "cards" && getDesktopApi() && !state.editingCardId && !state.confirmDeleteCardId && !cardBusy) {
        const goalUndo = getActiveGoal();
        const sessionUndo = goalUndo ? ensureCardSession(goalUndo) : null;
        if (sessionUndo && sessionUndo.undoStack.length && typeof getDesktopApi().undo_last_review === "function") {
          ev.preventDefault();
          undoLastReview();
        }
      }
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.code === "KeyR") { ev.preventDefault(); triggerRefresh({ manual: true }); return; }

    if (state.activeTab === "cards" && getDesktopApi() && !state.editingCardId && !state.confirmDeleteCardId) {
      const goal = getActiveGoal();
      if (!goal) return;
      const session = ensureCardSession(goal);
      if (!session) return;
      if (ev.code === "KeyZ" && !cardBusy && session.undoStack.length && typeof getDesktopApi().undo_last_review === "function") {
        ev.preventDefault();
        undoLastReview();
        return;
      }
      const card = getCurrentSessionCard(goal);
      if (!card) return;
      if (ev.code === "KeyF" && !cardBusy) { ev.preventDefault(); flagCurrentCard(); }
      else if (!session.revealed && (ev.code === "Space" || ev.key === "Enter")) {
        if (ev.target && String(ev.target.tagName || "").toUpperCase() === "BUTTON") return;
        ev.preventDefault();
        revealCurrentCard();
      } else if (session.revealed && ev.key >= "1" && ev.key <= "4" && !cardBusy) {
        ev.preventDefault();
        submitCardReview(Number(ev.key));
      }
    }
  });

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") pollStateStamp();
  });

  window.addEventListener("pywebviewready", function () {
    syncDocumentPrefs();
    if (!lastSyncLabel) lastSyncLabel = formatClockNow();
    startAutoPolling();
    render();
  });

  commandPalette = createCommandPalette({
    getGoal: getActiveGoal,
    getActions: buildPaletteActions,
    t: t,
    statusLabel: statusLabel,
    errorTypeLabel: errorTypeLabel,
    onSelectNode: function (nodeId) {
      const g = getActiveGoal();
      if (g) selectNode(g, nodeId, true);
    },
    onSelectCard: function (cardId, nodeId) {
      state.activeTab = "cards";
      state.cardsTableOpen = true;
      state.highlightedCardId = cardId;
      state.highlightedErrorId = null;
      if (nodeId) state.selectedNodeId = nodeId;
      render();
      requestAnimationFrame(function () {
        const rows = document.querySelectorAll("tr[data-card-id]");
        const targetId = String(cardId);
        for (let i = 0; i < rows.length; i += 1) {
          if (rows[i].getAttribute("data-card-id") === targetId && rows[i].scrollIntoView) {
            rows[i].scrollIntoView({ behavior: "smooth", block: "center" });
            break;
          }
        }
      });
    },
    onSelectError: function (errorId, nodeId) {
      const g = getActiveGoal();
      state.highlightedErrorId = errorId;
      state.highlightedCardId = null;
      state.inspectorDetailsOpen = true;
      if (g && nodeId) selectNode(g, nodeId, true);
    }
  });

  syncDocumentPrefs();
  if (getDesktopApi()) {
    lastSyncLabel = formatClockNow();
    startAutoPolling();
  }
  render();
