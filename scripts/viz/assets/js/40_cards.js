/* 40_cards.js — Cards FSRS-6 trainer, FIRe/Undo, editor, forecast & calibration */

  function getSessionDueCards(goal, session) {
    const dueCards = (goal && goal.due && Array.isArray(goal.due.cards)) ? goal.due.cards : [];
    const allCards = (goal && Array.isArray(goal.cards)) ? goal.cards : dueCards;
    const planQueue = (goal && goal.daily_plan && Array.isArray(goal.daily_plan.queue)) ? goal.daily_plan.queue : null;
    let ordered;
    if (planQueue && planQueue.length) {
      const byId = {};
      allCards.forEach(function (c) { if (c && c.id) byId[c.id] = c; });
      dueCards.forEach(function (c) { if (c && c.id) byId[c.id] = c; });
      ordered = [];
      planQueue.forEach(function (item) {
        if (item && item.id && byId[item.id]) {
          ordered.push(Object.assign({}, byId[item.id], { pull_forward: Boolean(item.pull_forward) }));
        }
      });
      if (!ordered.length) ordered = dueCards;
    } else {
      ordered = dueCards;
    }
    const deferred = session && Array.isArray(session.deferredIds) ? session.deferredIds : [];
    const filtered = deferred.length ? ordered.filter(function (c) { return deferred.indexOf(c.id) === -1; }) : ordered.slice();
    const pinnedId = session && session.pinnedFrontCardId ? session.pinnedFrontCardId : null;
    if (pinnedId) {
      const idx = filtered.findIndex(function (c) { return c.id === pinnedId; });
      if (idx > 0) {
        const pinned = filtered.splice(idx, 1)[0];
        filtered.unshift(pinned);
      }
    }
    return filtered;
  }

  function ensureCardSession(goal) {
    if (!goal) return null;
    const defaultCap = Math.max(DAILY_CARD_LIMIT, Number(goal.daily_review_limit || 0) || DAILY_CARD_LIMIT);
    if (!Object.prototype.hasOwnProperty.call(state.cardSessions, goal.goal_id)) {
      state.cardSessions[goal.goal_id] = {
        reviewed: 0,
        cap: defaultCap,
        counts: { 1: 0, 2: 0, 3: 0, 4: 0 },
        againIds: [],
        flaggedIds: [],
        deferredIds: [],
        undoStack: [],
        pinnedFrontCardId: null,
        currentCardId: null,
        revealed: false,
        lastFeedback: null,
        error: ""
      };
    }
    const session = state.cardSessions[goal.goal_id];
    if (!Array.isArray(session.undoStack)) session.undoStack = [];
    const queue = getSessionDueCards(goal, session);
    if (!session.currentCardId || !queue.some(function (c) { return c.id === session.currentCardId; })) {
      session.currentCardId = queue.length ? queue[0].id : null;
      session.revealed = false;
    }
    return session;
  }

  function getCurrentSessionCard(goal) {
    const session = ensureCardSession(goal);
    if (!session) return null;
    const queue = getSessionDueCards(goal, session);
    if (!queue.length || session.reviewed >= session.cap) return null;
    return queue.find(function (c) { return c.id === session.currentCardId; }) || queue[0];
  }

  function collectAiReviewIds(goal, session) {
    const ids = [];
    function pushUnique(id) { if (id && ids.indexOf(id) === -1) ids.push(id); }
    if (session) {
      session.againIds.forEach(pushUnique);
      session.flaggedIds.forEach(pushUnique);
    }
    ((goal && goal.cards) || []).forEach(function (c) {
      if (c && c.flagged_for_review) pushUnique(c.id);
    });
    return ids;
  }

  function formatIntervalHint(card, ratingVal) {
    const map = card && card.rating_intervals;
    if (!map || !Object.prototype.hasOwnProperty.call(map, String(ratingVal))) return "";
    const days = Number(map[String(ratingVal)]);
    if (!Number.isFinite(days) || days <= 0) return t("intervals.today");
    return t("intervals.days", { n: Math.round(days) });
  }

  function revealCurrentCard() {
    const goal = getActiveGoal();
    if (!goal || !getDesktopApi()) return;
    const session = ensureCardSession(goal);
    const card = getCurrentSessionCard(goal);
    if (!card || !session || session.revealed) return;
    session.revealed = true;
    session.error = "";
    render();
  }

  async function submitCardReview(ratingValue) {
    const api = getDesktopApi();
    const goal = getActiveGoal();
    if (!api || !goal || cardBusy) return;
    const session = ensureCardSession(goal);
    const card = getCurrentSessionCard(goal);
    if (!card || !session || !session.revealed) return;

    cardBusy = true;
    session.error = "";
    render();
    try {
      const res = await api.review_card(goal.goal_id, card.id, ratingValue);
      const rev = res && res.review ? res.review : null;
      session.reviewed += 1;
      if (Object.prototype.hasOwnProperty.call(session.counts, ratingValue)) session.counts[ratingValue] += 1;
      if (ratingValue === 1 && session.againIds.indexOf(card.id) === -1) session.againIds.push(card.id);
      if (session.pinnedFrontCardId === card.id) session.pinnedFrontCardId = null;
      session.undoStack.push({ cardId: card.id, rating: ratingValue });
      session.revealed = false;
      session.currentCardId = null;
      session.lastFeedback = rev
        ? { kind: "review", rating: ratingValue, due: rev.new_due, days: rev.interval_days }
        : { kind: "review_fallback" };
      if (res && res.payload) applyLivePayload(res.payload);
      const fireMsg = formatFireToastMessage(res && res.fire_summary ? res.fire_summary : null);
      if (fireMsg) showInfoToast(fireMsg, "", 5000);
    } catch (err) {
      session.error = err && err.message ? String(err.message) : t("cardsTab.feedbackError");
    } finally {
      cardBusy = false;
      render();
    }
  }

  async function undoLastReview() {
    const api = getDesktopApi();
    const goal = getActiveGoal();
    if (!api || !goal || cardBusy || typeof api.undo_last_review !== "function") return;
    const session = ensureCardSession(goal);
    if (!session || !session.undoStack.length) return;

    cardBusy = true;
    session.error = "";
    render();
    try {
      const res = await api.undo_last_review(goal.goal_id);
      const undo = res && res.undo ? res.undo : null;
      if (undo && undo.reverted) {
        const last = session.undoStack.pop();
        if (session.reviewed > 0) session.reviewed -= 1;
        if (last && Object.prototype.hasOwnProperty.call(session.counts, last.rating) && session.counts[last.rating] > 0) {
          session.counts[last.rating] -= 1;
        }
        if (last && last.rating === 1) {
          session.againIds = session.againIds.filter(function (id) { return id !== last.cardId; });
        }
        const restoredId = undo.card_id || (last ? last.cardId : null);
        if (restoredId) {
          session.deferredIds = session.deferredIds.filter(function (id) { return id !== restoredId; });
          session.pinnedFrontCardId = restoredId;
          session.currentCardId = restoredId;
        }
        session.revealed = false;
        session.lastFeedback = { kind: "undone" };
        if (state.infoToast) {
          clearToastTimer();
          state.infoToast = null;
        }
      }
      if (res && res.payload) applyLivePayload(res.payload);
    } catch (err) {
      session.error = err && err.message ? String(err.message) : t("cardsTab.feedbackError");
    } finally {
      cardBusy = false;
      render();
    }
  }

  async function flagCurrentCard() {
    const api = getDesktopApi();
    const goal = getActiveGoal();
    if (!api || !goal || cardBusy || typeof api.flag_card !== "function") return;
    const session = ensureCardSession(goal);
    const card = getCurrentSessionCard(goal);
    if (!card || !session) return;

    const nextFlag = !card.flagged_for_review;
    cardBusy = true;
    session.error = "";
    render();
    try {
      const res = await api.flag_card(goal.goal_id, card.id, nextFlag);
      if (nextFlag) {
        if (session.flaggedIds.indexOf(card.id) === -1) session.flaggedIds.push(card.id);
        if (session.deferredIds.indexOf(card.id) === -1) session.deferredIds.push(card.id);
        session.revealed = false;
        session.currentCardId = null;
        session.lastFeedback = { kind: "flagged", cardId: card.id };
      } else {
        session.flaggedIds = session.flaggedIds.filter(function (id) { return id !== card.id; });
      }
      if (res && res.payload) applyLivePayload(res.payload);
    } catch (err) {
      session.error = err && err.message ? String(err.message) : t("cardsTab.feedbackError");
    } finally {
      cardBusy = false;
      render();
    }
  }

  async function saveEditedCard(goal, cardId) {
    const api = getDesktopApi();
    if (!api || !goal || cardBusy || typeof api.update_card !== "function") return;
    const front = state.editCardFront.trim();
    const back = state.editCardBack.trim();
    if (!front || !back) {
      state.editCardError = t("cardsTab.cardSaveError");
      render();
      return;
    }
    const session = ensureCardSession(goal);
    cardBusy = true;
    state.editCardError = "";
    render();
    try {
      const res = await api.update_card(goal.goal_id, cardId, front, back);
      state.editingCardId = null;
      state.editCardFront = "";
      state.editCardBack = "";
      if (session) session.lastFeedback = { kind: "card_updated" };
      if (res && res.payload) applyLivePayload(res.payload);
    } catch (err) {
      state.editCardError = err && err.message ? String(err.message) : t("cardsTab.cardSaveError");
    } finally {
      cardBusy = false;
      render();
    }
  }

  async function confirmDeleteCard(goal, cardId) {
    const api = getDesktopApi();
    if (!api || !goal || cardBusy || typeof api.delete_card !== "function") return;
    const session = ensureCardSession(goal);
    cardBusy = true;
    if (session) session.error = "";
    render();
    try {
      const res = await api.delete_card(goal.goal_id, cardId);
      state.confirmDeleteCardId = null;
      if (state.editingCardId === cardId) state.editingCardId = null;
      if (state.highlightedCardId === cardId) state.highlightedCardId = null;
      if (session) {
        if (session.currentCardId === cardId) { session.currentCardId = null; session.revealed = false; }
        session.lastFeedback = { kind: "card_deleted" };
      }
      if (res && res.payload) applyLivePayload(res.payload);
    } catch (err) {
      if (session) session.error = err && err.message ? String(err.message) : t("cardsTab.feedbackError");
    } finally {
      cardBusy = false;
      render();
    }
  }

  function buildStatsWidget(goal) {
    const box = el("div", { className: "cards-stats-panel", id: "cards-stats-widget" });
    const forecast = goal && goal.fsrs_forecast ? goal.fsrs_forecast : null;
    const dueCount = forecast ? Number(forecast.due_today || 0) : ((goal.due && goal.due.cards) ? goal.due.cards.length : 0);
    const overdue = forecast ? Number(forecast.overdue || 0) : 0;
    const total7d = forecast ? Number(forecast.total_7d || 0) : dueCount;
    const rfTotal = Number(goal.red_flag_nodes_total || 0);

    const head = el("div", { className: "stats-head" });
    head.appendChild(el("span", { className: "eyebrow" }, t("cardsTab.forecastTitle") + (overdue > 0 ? " · " + t("cardsTab.overdueBadge", { count: overdue }) : "")));
    const headRight = el("div", { className: "cards-toggles" });
    if (rfTotal > 0) {
      headRight.appendChild(el("button", {
        type: "button",
        className: "text-toggle",
        style: "color:var(--status-danger);",
        onClick: function () { state.redFlagOnly = true; state.activeTab = "structure"; render(); }
      }, t("cardsTab.redFlagLink", { count: rfTotal })));
    }
    headRight.appendChild(el("span", { className: "eyebrow" }, t("cardsTab.forecastTotal", { count: total7d })));
    head.appendChild(headRight);
    box.appendChild(head);

    const grid = el("div", { className: "stats-grid" });
    const days = forecast && Array.isArray(forecast.days) ? forecast.days : [];
    const maxVal = Math.max(1, Number((forecast && forecast.max_day_count) || 1));
    const svgW = 360;
    const svgH = 104;
    const svg = svgEl("svg", { class: "forecast-svg", id: "forecast-svg", viewBox: "0 0 " + svgW + " " + svgH, role: "img", "aria-label": t("cardsTab.forecastTitle") });
    const slotW = days.length ? svgW / days.length : svgW;
    const barMaxH = 56;
    const baseY = 80;
    svg.appendChild(svgEl("line", { x1: 6, y1: baseY, x2: svgW - 6, y2: baseY, stroke: "var(--border-hairline)", "stroke-width": 1 }));
    days.forEach(function (entry, idx) {
      const count = Number(entry.count || 0);
      const barW = Math.min(26, Math.max(12, slotW * 0.48));
      const cx = slotW * idx + slotW / 2;
      const barH = count > 0 ? Math.max(4, Math.round((count / maxVal) * barMaxH)) : 2;
      const x = cx - barW / 2;
      const y = baseY - barH;
      svg.appendChild(svgEl("rect", {
        x: x.toFixed(1), y: y.toFixed(1), width: barW.toFixed(1), height: barH.toFixed(1), rx: 2,
        fill: entry.is_today ? "var(--accent)" : (count > 0 ? "var(--border-strong)" : "var(--border-hairline)")
      }));
      if (count > 0) {
        svg.appendChild(svgEl("text", {
          x: cx.toFixed(1), y: (y - 6).toFixed(1),
          "text-anchor": "middle", "font-size": 10, "font-family": "var(--font-mono)",
          fill: entry.is_today ? "var(--accent)" : "var(--text-secondary)"
        }, String(count)));
      }
      svg.appendChild(svgEl("text", {
        x: cx.toFixed(1), y: (baseY + 15).toFixed(1),
        "text-anchor": "middle", "font-size": 10, "font-family": "var(--font-mono)",
        fill: entry.is_today ? "var(--text-primary)" : "var(--text-muted)"
      }, entry.is_today ? t("cardsTab.todayShort") : String(entry.date || "").slice(5)));
    });
    grid.appendChild(svg);

    const act = goal.activity_stats || {};
    const actStack = el("div", { className: "activity-stack" });
    [[t("cardsTab.activity7d"), act.last_7d || {}], [t("cardsTab.activity14d"), act.last_14d || {}]].forEach(function (pair) {
      const card = el("div", { className: "activity-item" });
      card.appendChild(el("div", { className: "eyebrow" }, pair[0]));
      card.appendChild(el("div", { className: "mono", style: "font-size:12.5px;color:var(--text-primary);" }, t("cardsTab.activityCards", { count: Number(pair[1].cards_reviewed || 0) })));
      card.appendChild(el("div", { className: "mono", style: "font-size:10.5px;color:var(--text-muted);" }, t("cardsTab.activityNodes", { studied: Number(pair[1].nodes_studied || 0), mastered: Number(pair[1].nodes_mastered || 0) })));
      actStack.appendChild(card);
    });
    grid.appendChild(actStack);
    box.appendChild(grid);

    const cal = goal && goal.calibration ? goal.calibration : null;
    if (cal && Number(cal.total_samples || 0) >= 5 && cal.levels) {
      const calBlock = el("div", { className: "calibration-block", id: "calibration-block" });
      const calHead = el("div", { className: "calibration-head" });
      calHead.appendChild(el("span", { className: "eyebrow" }, t("cardsTab.calTitle")));
      const fmtLvl = function (k) {
        const entry = cal.levels[k];
        return (entry && typeof entry.accuracy_pct === "number") ? Math.round(entry.accuracy_pct) + "%" : "—";
      };
      const summaryText =
        t("cardsTab.calConfident") + ": " + fmtLvl("3") + " · " +
        t("cardsTab.calUnsure") + ": " + fmtLvl("2") + " · " +
        t("cardsTab.calGuessed") + ": " + fmtLvl("1");
      calHead.appendChild(el("span", { className: "mono cal-summary" }, summaryText));
      calBlock.appendChild(calHead);

      const calRows = el("div", { className: "calibration-rows" });
      [
        ["3", t("cardsTab.calConfident")],
        ["2", t("cardsTab.calUnsure")],
        ["1", t("cardsTab.calGuessed")]
      ].forEach(function (pair) {
        const entry = cal.levels[pair[0]] || { accuracy_pct: null, correct: 0, total: 0 };
        const pct = typeof entry.accuracy_pct === "number" ? Math.max(0, Math.min(100, entry.accuracy_pct)) : 0;
        const row = el("div", { className: "calibration-row" });
        row.appendChild(el("span", { className: "cal-label" }, pair[1]));
        const track = el("div", { className: "calibration-track" });
        const fill = el("div", { className: "calibration-fill" + (pair[0] === "3" ? " confident" : "") });
        fill.style.width = pct.toFixed(1) + "%";
        track.appendChild(fill);
        row.appendChild(track);
        row.appendChild(el("span", { className: "cal-pct mono" }, typeof entry.accuracy_pct === "number" ? Math.round(entry.accuracy_pct) + "%" : "—"));
        calRows.appendChild(row);
      });
      calBlock.appendChild(calRows);
      if (Number(cal.false_confident_count || 0) > 0) {
        calBlock.appendChild(el("div", { className: "cal-note mono" }, t("cardsTab.calFalseConf", { n: Number(cal.false_confident_count) })));
      }
      box.appendChild(calBlock);
    }
    return box;
  }

  function buildCardEditForm(goal, card) {
    const form = el("div", { className: "card-edit-form" });
    form.appendChild(el("div", { className: "eyebrow" }, t("cardsTab.front")));
    const fArea = el("textarea", {
      className: "card-edit-textarea",
      onInput: function (ev) { state.editCardFront = ev.target.value; }
    });
    fArea.value = state.editCardFront;
    form.appendChild(fArea);

    form.appendChild(el("div", { className: "eyebrow" }, t("cardsTab.back")));
    const bArea = el("textarea", {
      className: "card-edit-textarea",
      onInput: function (ev) { state.editCardBack = ev.target.value; }
    });
    bArea.value = state.editCardBack;
    form.appendChild(bArea);

    if (state.editCardError) form.appendChild(el("div", { className: "deck-feedback error" }, state.editCardError));
    const acts = el("div", { className: "inline-actions" });
    const saveBtn = el("button", { type: "button", className: "btn-key primary", onClick: function () { saveEditedCard(goal, card.id); } }, t("cardsTab.save"));
    saveBtn.disabled = cardBusy;
    acts.appendChild(saveBtn);
    acts.appendChild(el("button", { type: "button", className: "btn-key", onClick: function () { state.editingCardId = null; state.editCardError = ""; render(); } }, t("cardsTab.cancel")));
    form.appendChild(acts);
    return form;
  }

  function buildCardDeleteConfirm(goal, cardId) {
    const box = el("div", { className: "inline-confirm" });
    box.appendChild(el("span", null, t("cardsTab.confirmDelete")));
    const acts = el("div", { className: "inline-actions" });
    const yes = el("button", { type: "button", className: "btn-key danger", onClick: function () { confirmDeleteCard(goal, cardId); } }, t("cardsTab.confirmYes"));
    yes.disabled = cardBusy;
    acts.appendChild(yes);
    acts.appendChild(el("button", { type: "button", className: "btn-key", onClick: function () { state.confirmDeleteCardId = null; render(); } }, t("cardsTab.cancel")));
    box.appendChild(acts);
    return box;
  }

  function buildCardsTable(cards, goal, allowEdit) {
    if (!cards.length) return el("p", { className: "muted-note" }, t("cardsTab.emptyCards"));
    const wrap = el("div", { className: "cards-table-wrap" });
    const tbl = el("table", { className: "clean-table" });
    const thead = el("thead");
    const hr = el("tr");
    const cols = [t("cardsTab.colNode"), t("cardsTab.colFront"), t("cardsTab.colBack"), t("cardsTab.colState"), t("cardsTab.colDue")];
    if (allowEdit) cols.push(t("cardsTab.colActions"));
    cols.forEach(function (c) { hr.appendChild(el("th", null, c)); });
    thead.appendChild(hr);
    tbl.appendChild(thead);

    const tbody = el("tbody");
    cards.forEach(function (c) {
      const tr = el("tr", { className: state.highlightedCardId === c.id ? "card-row-highlight" : "", "data-card-id": c.id });
      if (allowEdit && state.editingCardId === c.id) {
        const td = el("td", { colspan: String(cols.length) });
        td.appendChild(buildCardEditForm(goal, c));
        tr.appendChild(td);
        tbody.appendChild(tr);
        return;
      }
      const tdN = el("td");
      tdN.appendChild(el("button", {
        type: "button",
        className: "node-link-mono",
        onClick: function () { selectNode(goal, c.node_id, true); }
      }, c.node_id || "—"));
      tr.appendChild(tdN);

      const tdF = el("td", { className: "cell-rich" });
      renderRichBlock(tdF, c.front || c.id || "—", goal);
      tr.appendChild(tdF);

      const tdB = el("td", { className: "cell-rich" });
      renderRichBlock(tdB, c.back || "—", goal);
      tr.appendChild(tdB);

      const stLabel = cardStateLabel(c.state) + (c.flagged_for_review ? " · F" : "");
      tr.appendChild(el("td", { className: "mono", style: "font-size:11px;white-space:nowrap;" }, stLabel));
      tr.appendChild(el("td", { className: "mono", style: "font-size:11px;white-space:nowrap;color:var(--text-muted);" }, c.due || "—"));

      if (allowEdit) {
        const tdA = el("td");
        if (state.confirmDeleteCardId === c.id) {
          tdA.appendChild(buildCardDeleteConfirm(goal, c.id));
        } else {
          const rw = el("div", { className: "row-actions-quiet" });
          const eb = el("button", {
            type: "button",
            className: "micro-icon-btn",
            title: t("cardsTab.editTitle"),
            "aria-label": t("cardsTab.editTitle"),
            onClick: function () {
              state.editingCardId = c.id;
              state.editCardFront = c.front || "";
              state.editCardBack = c.back || "";
              state.editCardError = "";
              state.confirmDeleteCardId = null;
              render();
            }
          });
          eb.appendChild(makeIcon("edit", "sm"));
          rw.appendChild(eb);

          const db = el("button", {
            type: "button",
            className: "micro-icon-btn danger",
            title: t("cardsTab.deleteTitle"),
            "aria-label": t("cardsTab.deleteTitle"),
            onClick: function () { state.confirmDeleteCardId = c.id; state.editingCardId = null; render(); }
          });
          db.appendChild(makeIcon("trash", "sm"));
          rw.appendChild(db);
          tdA.appendChild(rw);
        }
        tr.appendChild(tdA);
      }
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    wrap.appendChild(tbl);
    return wrap;
  }

  function buildCardsStage(goal) {
    const stage = el("div", { className: "cards-stage" });
    const col = el("div", { className: "cards-column" });
    const api = getDesktopApi();
    const allCards = Array.isArray(goal.cards) ? goal.cards : goal.due.cards;
    const canEdit = Boolean(api && typeof api.update_card === "function" && typeof api.delete_card === "function");

    if (!api) {
      col.appendChild(el("p", { className: "muted-note" }, t("cardsTab.staticNote")));
      col.appendChild(buildStatsWidget(goal));
      col.appendChild(buildCardsTable(allCards, goal, false));
      stage.appendChild(col);
      return stage;
    }

    const session = ensureCardSession(goal);
    const queue = getSessionDueCards(goal, session);
    const remainingCap = Math.max(0, session.cap - session.reviewed);
    const target = session.reviewed + Math.min(queue.length, remainingCap);
    const pct = target > 0 ? Math.min(100, Math.round((session.reviewed / target) * 100)) : 100;
    const isEmptyQueue = !queue.length;
    const showStats = isEmptyQueue || state.cardsStatsOpen;

    // Quiet top progress line
    const topRow = el("div", { className: "cards-top-row" });
    const pg = el("div", { className: "cards-progress-group" });
    pg.appendChild(el("span", { className: "eyebrow" }, isEmptyQueue ? t("cardsTab.dueRemaining", { count: 0 }) : t("cardsTab.sessionProgress", { done: session.reviewed, target: target })));
    const hair = el("div", { className: "progress-hairline" });
    const fill = el("div", { className: "progress-hairline-fill" });
    fill.style.width = pct + "%";
    hair.appendChild(fill);
    pg.appendChild(hair);
    topRow.appendChild(pg);

    const toggles = el("div", { className: "cards-toggles" });
    if (!isEmptyQueue) {
      const sb = el("button", {
        type: "button",
        className: "text-toggle" + (state.cardsStatsOpen ? " active" : ""),
        onClick: function () { state.cardsStatsOpen = !state.cardsStatsOpen; render(); }
      });
      sb.appendChild(el("span", null, t("cardsTab.statsToggle")));
      sb.appendChild(makeIcon(state.cardsStatsOpen ? "chevron-down" : "chevron-right", "sm"));
      toggles.appendChild(sb);
    }
    const tb = el("button", {
      type: "button",
      className: "text-toggle" + (state.cardsTableOpen ? " active" : ""),
      onClick: function () { state.cardsTableOpen = !state.cardsTableOpen; render(); }
    });
    tb.appendChild(el("span", null, t("cardsTab.allCardsToggle", { count: allCards.length })));
    tb.appendChild(makeIcon(state.cardsTableOpen ? "chevron-down" : "chevron-right", "sm"));
    toggles.appendChild(tb);
    topRow.appendChild(toggles);
    col.appendChild(topRow);

    if (showStats) col.appendChild(buildStatsWidget(goal));

    const aiIds = collectAiReviewIds(goal, session);

    if (isEmptyQueue) {
      const sum = el("div", { className: "summary-sheet" });
      sum.appendChild(el("h2", { className: "summary-title" }, session.reviewed > 0 || session.flaggedIds.length > 0 ? t("cardsTab.allDoneTitle") : t("cardsTab.noneDueTitle")));
      if (aiIds.length) sum.appendChild(el("p", { className: "summary-sub mono" }, t("cardsTab.aiReviewList", { ids: aiIds.join(", ") })));
      if (session.undoStack.length && typeof api.undo_last_review === "function") {
        const ub = el("button", {
          type: "button",
          id: "undo-review-btn",
          className: "undo-toggle",
          onClick: function () { undoLastReview(); }
        });
        ub.appendChild(el("span", { className: "kbd-key" }, "Z"));
        ub.appendChild(el("span", null, t("cardsTab.undoBtn")));
        ub.disabled = cardBusy;
        sum.appendChild(ub);
      }
      col.appendChild(sum);
    } else if (session.reviewed >= session.cap) {
      const sum = el("div", { className: "summary-sheet" });
      sum.appendChild(el("h2", { className: "summary-title" }, t("cardsTab.capReachedTitle", { cap: session.cap })));
      sum.appendChild(el("p", { className: "summary-sub" }, t("cardsTab.capReachedSub", { left: queue.length })));
      if (aiIds.length) sum.appendChild(el("p", { className: "summary-sub mono" }, t("cardsTab.aiReviewList", { ids: aiIds.join(", ") })));
      sum.appendChild(el("button", {
        type: "button",
        className: "btn-key primary",
        onClick: function () { session.cap += DAILY_CARD_LIMIT; render(); }
      }, t("cardsTab.continueBtn", { step: DAILY_CARD_LIMIT })));
      col.appendChild(sum);
    } else {
      const card = getCurrentSessionCard(goal);
      const nodeTitleObj = goal.nodes.find(function (n) { return n.id === card.node_id; });
      const sheet = el("article", { className: "exam-sheet" });

      const meta = el("div", { className: "exam-sheet-meta" });
      const ml = el("div", { className: "exam-sheet-left" });
      ml.appendChild(el("button", {
        type: "button",
        className: "node-link-mono",
        onClick: function () { selectNode(goal, card.node_id, true); }
      }, (nodeTitleObj ? nodeTitleObj.title : card.node_id) + " · " + (card.type || "concept")));
      if (card.pull_forward) ml.appendChild(el("span", { className: "eyebrow" }, "· " + t("today.pullForwardBadge")));
      if (card.flagged_for_review) ml.appendChild(el("span", { className: "flag-text" }, "· " + t("cardsTab.flaggedBadge")));
      meta.appendChild(ml);

      if (canEdit) {
        const acts = el("div", { className: "exam-sheet-actions" });
        const eb = el("button", {
          type: "button",
          className: "micro-icon-btn",
          title: t("cardsTab.editTitle"),
          "aria-label": t("cardsTab.editTitle"),
          onClick: function () {
            state.editingCardId = card.id;
            state.editCardFront = card.front || "";
            state.editCardBack = card.back || "";
            state.editCardError = "";
            state.confirmDeleteCardId = null;
            render();
          }
        });
        eb.appendChild(makeIcon("edit", "sm"));
        acts.appendChild(eb);

        const db = el("button", {
          type: "button",
          className: "micro-icon-btn danger",
          title: t("cardsTab.deleteTitle"),
          "aria-label": t("cardsTab.deleteTitle"),
          onClick: function () { state.confirmDeleteCardId = card.id; state.editingCardId = null; render(); }
        });
        db.appendChild(makeIcon("trash", "sm"));
        acts.appendChild(db);
        meta.appendChild(acts);
      }
      sheet.appendChild(meta);

      if (canEdit && state.editingCardId === card.id) {
        sheet.appendChild(buildCardEditForm(goal, card));
      } else {
        const front = el("div", { className: "card-face-body" });
        renderRichBlock(front, card.front || "", goal);
        sheet.appendChild(front);

        if (session.revealed) {
          sheet.appendChild(el("div", { className: "exam-divider" }));
          const back = el("div", { className: "card-face-body answer" });
          renderRichBlock(back, card.back || "—", goal);
          sheet.appendChild(back);
        } else {
          const revRow = el("div", { className: "reveal-row" });
          const revBtn = el("button", {
            type: "button",
            className: "reveal-btn",
            onClick: function () { revealCurrentCard(); }
          });
          revBtn.appendChild(el("span", null, t("cardsTab.showAnswer")));
          revBtn.appendChild(el("span", { className: "kbd-key" }, "Space"));
          revBtn.disabled = cardBusy;
          revRow.appendChild(revBtn);
          sheet.appendChild(revRow);
        }
        if (canEdit && state.confirmDeleteCardId === card.id) {
          sheet.appendChild(buildCardDeleteConfirm(goal, card.id));
        }
      }
      col.appendChild(sheet);

      if (session.revealed && (!canEdit || state.editingCardId !== card.id)) {
        const deck = el("div", { className: "rating-deck" });
        [1, 2, 3, 4].forEach(function (val) {
          const kBtn = el("button", {
            type: "button",
            className: "rating-key " + RATING_CLASSES[val],
            onClick: function () { submitCardReview(val); }
          });
          const top = el("span", { className: "rating-key-top" });
          top.appendChild(el("span", { className: "kbd-key" }, String(val)));
          top.appendChild(el("span", null, ratingLabel(val)));
          kBtn.appendChild(top);
          const hint = formatIntervalHint(card, val);
          if (hint) kBtn.appendChild(el("span", { className: "rating-key-interval" }, hint));
          kBtn.disabled = cardBusy;
          deck.appendChild(kBtn);
        });
        col.appendChild(deck);
      }

      const df = el("div", { className: "deck-footer" });
      const dfLeft = el("div", { className: "deck-footer-left" });
      if (typeof api.flag_card === "function") {
        const fb = el("button", {
          type: "button",
          className: "flag-toggle" + (card.flagged_for_review ? " flagged" : ""),
          onClick: function () { flagCurrentCard(); }
        });
        fb.appendChild(makeIcon("flag", "sm"));
        fb.appendChild(el("span", null, card.flagged_for_review ? t("cardsTab.flagActive") : t("cardsTab.flagToggle")));
        fb.appendChild(el("span", { className: "kbd-key" }, "F"));
        fb.disabled = cardBusy;
        dfLeft.appendChild(fb);
      }
      if (session.undoStack.length && typeof api.undo_last_review === "function") {
        const ub = el("button", {
          type: "button",
          id: "undo-review-btn",
          className: "undo-toggle",
          onClick: function () { undoLastReview(); }
        });
        ub.appendChild(el("span", { className: "kbd-key" }, "Z"));
        ub.appendChild(el("span", null, t("cardsTab.undoBtn")));
        ub.disabled = cardBusy;
        dfLeft.appendChild(ub);
      }
      df.appendChild(dfLeft);

      let fbText = "";
      let fbCls = "deck-feedback";
      if (session.error) { fbText = session.error; fbCls += " error"; }
      else if (session.lastFeedback) {
        const lf = session.lastFeedback;
        if (lf.kind === "review") fbText = t("cardsTab.feedbackSaved", { label: ratingLabel(lf.rating), due: lf.due, days: lf.days });
        else if (lf.kind === "review_fallback") fbText = t("cardsTab.feedbackSavedFallback");
        else if (lf.kind === "undone") fbText = t("cardsTab.feedbackUndone");
        else if (lf.kind === "flagged") { fbText = t("cardsTab.feedbackFlagged", { id: lf.cardId }); fbCls += " flag"; }
        else if (lf.kind === "card_updated") fbText = t("cardsTab.cardUpdated");
        else if (lf.kind === "card_deleted") fbText = t("cardsTab.cardDeleted");
      }
      if (fbText) df.appendChild(el("span", { className: fbCls }, fbText));
      else df.appendChild(el("span", { className: "eyebrow" }, payload.demo_mode ? t("cardsTab.demoHint") : t("cardsTab.keysHint")));
      col.appendChild(df);
    }

    if (state.cardsTableOpen) {
      col.appendChild(buildCardsTable(allCards, goal, canEdit));
    }
    stage.appendChild(col);
    return stage;
  }
