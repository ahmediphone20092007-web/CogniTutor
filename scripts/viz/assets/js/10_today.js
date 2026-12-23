/* 10_today.js — Today tab, exam settings popover & AI handoff prompt */

  function copySessionHandoff(goal) {
    if (!goal || !goal.daily_plan) return;
    const prompt = state.lang === "en"
      ? (goal.daily_plan.handoff_prompt_en || goal.daily_plan.handoff_prompt_ru || "")
      : (goal.daily_plan.handoff_prompt_ru || goal.daily_plan.handoff_prompt_en || "");
    if (!prompt) return;
    copyTextWithFallback(prompt).then(function () {
      showInfoToast(t("today.handoffCopied"), t("today.handoffHint"));
    });
  }

  function buildTodayStage(goal) {
    const stage = el("div", { className: "today-stage", id: "today-stage" });
    const col = el("div", { className: "today-column" });
    const plan = goal.daily_plan || {};
    const api = getDesktopApi();
    const canEditExam = Boolean(api && typeof api.update_exam_config === "function");

    // Header: serif title + exam date trigger + single quiet mono telemetry line
    const header = el("header", { className: "today-header" });
    const titleRow = el("div", { className: "today-title-row" });
    titleRow.appendChild(el("h1", { className: "today-title" }, goal.title));

    let examLabel = t("today.setExamDate");
    if (plan.exam_date && typeof plan.tau_days === "number") {
      if (plan.tau_days > 0) examLabel = t("today.examDaysLeft", { n: plan.tau_days });
      else if (plan.tau_days === 0) examLabel = t("today.examToday");
      else examLabel = t("today.examPassed");
    }
    if (canEditExam) {
      const examBtn = el("button", {
        type: "button",
        id: "exam-date-btn",
        className: "today-exam-trigger",
        "aria-haspopup": "menu",
        "aria-expanded": state.popover === "exam" ? "true" : "false",
        onClick: function (ev) { ev.stopPropagation(); openPopover("exam", examBtn, true); }
      }, examLabel);
      titleRow.appendChild(examBtn);
    } else if (plan.exam_date) {
      titleRow.appendChild(el("span", { className: "today-exam-static" }, examLabel));
    }
    header.appendChild(titleRow);

    const mode = plan.mode || "normal";
    let modeText = t("today.modeNormal");
    let modeCls = "mode-badge normal";
    if (mode === "catch_up") { modeText = t("today.modeCatchUp"); modeCls = "mode-badge catch-up"; }
    else if (mode === "triage") { modeText = t("today.modeTriage"); modeCls = "mode-badge triage"; }

    const tele = el("div", { className: "today-telemetry" });
    tele.appendChild(el("span", { className: modeCls }, modeText));
    tele.appendChild(el("span", { className: "status-sep" }, "·"));
    tele.appendChild(el("span", null, t("today.burden", {
      val: Math.round(Number(plan.burden || 0)),
      limit: Number(plan.daily_review_limit || goal.daily_review_limit || 60)
    })));
    tele.appendChild(el("span", { className: "status-sep" }, "·"));
    tele.appendChild(el("span", null, t("today.newLimit", { n: Number(plan.new_cards_limit || 0) })));

    const pace = plan.pace_forecast || {};
    if (plan.exam_date && Number(pace.hw_total || 0) > 0) {
      tele.appendChild(el("span", { className: "status-sep" }, "·"));
      tele.appendChild(el("span", null, t("today.hwProgress", {
        done: Number(pace.hw_mastered || 0),
        total: Number(pace.hw_total || 0)
      })));
      if (pace.status && pace.status !== "none") {
        const paceCls = pace.status === "behind" ? "pace-behind" : (pace.status === "tight" ? "pace-tight" : "pace-ok");
        const paceLabel = pace.status === "behind"
          ? t("today.paceBehind")
          : (pace.status === "tight" ? t("today.paceTight") : t("today.paceOnTrack"));
        tele.appendChild(el("span", { className: "status-sep" }, "·"));
        tele.appendChild(el("span", { className: paceCls }, paceLabel));
      }
    }
    header.appendChild(tele);
    col.appendChild(header);

    // Card 01: Review (0 tokens)
    const todayCount = Number(plan.today_count || 0);
    const estMin = Number(plan.est_minutes || 0);
    const card01 = el("section", { className: "today-card", id: "today-review-card" });
    card01.appendChild(el("div", { className: "eyebrow" }, t("today.card01Eyebrow")));
    if (todayCount > 0) {
      card01.appendChild(el("div", { className: "today-card-metric" }, t("today.cardsCount", { n: todayCount, min: estMin })));
      const orderMsg = mode === "triage" ? t("today.orderTriage") : (mode === "catch_up" ? t("today.orderCatchUp") : t("today.orderNormal"));
      card01.appendChild(el("p", { className: "today-card-desc" }, orderMsg));
      const c1Actions = el("div", { className: "today-card-actions" });
      c1Actions.appendChild(el("button", {
        type: "button",
        id: "today-start-review-btn",
        className: "btn-key primary",
        onClick: function () {
          closePopover();
          state.activeTab = "cards";
          render();
        }
      }, t("today.startReview")));
      card01.appendChild(c1Actions);
    } else {
      card01.appendChild(el("div", { className: "today-card-title" }, t("today.allReviewedTitle")));
      card01.appendChild(el("p", { className: "today-card-desc" }, t("today.allReviewedSub")));
      card01.appendChild(buildStatsWidget(goal));
    }
    col.appendChild(card01);

    // Card 02: Single Focus Step (Anti-stupor)
    const rec = plan.next_recommended_node || null;
    const isRepair = Boolean(rec && rec.remedial);
    const card02 = el("section", { className: "today-card", id: "today-focus-card" });
    card02.appendChild(el("div", { className: "eyebrow" + (isRepair ? " eyebrow-danger" : "") }, isRepair ? t("today.card02RepairEyebrow") : t("today.card02Eyebrow")));
    if (rec && rec.node_id) {
      card02.appendChild(el("h2", { className: "today-card-title" }, rec.title || rec.node_id));
      if (rec.why) card02.appendChild(el("p", { className: "today-card-desc" }, rec.why));
      const metaParts = [statusLabel(rec.status || "available")];
      if (typeof rec.r_eff === "number" && rec.r_eff > 0) metaParts.push(t("today.baseEff", { pct: Math.round(rec.r_eff * 100) }));
      card02.appendChild(el("div", { className: "today-focus-meta" }, metaParts.join(" · ")));
      const c2Actions = el("div", { className: "today-card-actions" });
      c2Actions.appendChild(el("button", {
        type: "button",
        id: "today-open-node-btn",
        className: "btn-key",
        onClick: function () {
          closePopover();
          selectNode(goal, rec.node_id, true);
        }
      }, t("today.openInStructure")));
      card02.appendChild(c2Actions);
    } else {
      card02.appendChild(el("h2", { className: "today-card-title" }, t("today.allMasteredTitle")));
      card02.appendChild(el("p", { className: "today-card-desc" }, t("today.allMasteredSub")));
    }
    col.appendChild(card02);

    // Card 03: UI -> AI Agent Bridge
    const card03 = el("section", { className: "today-card", id: "today-handoff-card" });
    card03.appendChild(el("div", { className: "eyebrow" }, t("today.card03Eyebrow")));
    const flaggedCount = Number(plan.flagged_cards_total || 0);
    const urgentCount = Array.isArray(plan.urgent_node_ids) ? plan.urgent_node_ids.length : 0;
    const summaryParts = [];
    if (flaggedCount > 0) summaryParts.push(t("today.flaggedSummary", { n: flaggedCount }));
    if (urgentCount > 0) summaryParts.push(t("today.urgentSummary", { n: urgentCount }));
    if (rec && rec.node_id) summaryParts.push(t("today.nextLearnSummary", { title: rec.title || rec.node_id }));
    if (summaryParts.length) {
      const ul = el("ul", { className: "today-bridge-list" });
      summaryParts.forEach(function (line) { ul.appendChild(el("li", null, line)); });
      card03.appendChild(ul);
    }
    const c3Actions = el("div", { className: "today-card-actions" });
    c3Actions.appendChild(el("button", {
      type: "button",
      id: "today-copy-handoff-btn",
      className: "btn-key primary",
      onClick: function () { copySessionHandoff(goal); }
    }, t("today.copyHandoff")));
    card03.appendChild(c3Actions);
    col.appendChild(card03);

    stage.appendChild(col);
    return stage;
  }

  function buildExamPopoverContent(pop, goal) {
    const api = getDesktopApi();
    const curDate = goal.exam_date || goal.deadline || "";
    const curLimit = Number(goal.daily_review_limit || 60);
    pop.appendChild(el("div", { className: "popover-section-label" }, t("today.examConfigTitle")));
    const form = el("div", { className: "exam-popover-form" });
    form.appendChild(el("label", { className: "eyebrow", for: "exam-date-input" }, t("today.examDateLabel")));
    const dateInput = el("input", {
      type: "date",
      id: "exam-date-input",
      className: "popover-search-input",
      value: curDate
    });
    form.appendChild(dateInput);
    form.appendChild(el("label", { className: "eyebrow", for: "exam-limit-input" }, t("today.dailyLimitLabel")));
    const limitInput = el("input", {
      type: "number",
      id: "exam-limit-input",
      className: "popover-search-input",
      min: "1",
      max: "500",
      value: String(curLimit)
    });
    form.appendChild(limitInput);
    const errSlot = el("div", { className: "notes-saved error" });
    form.appendChild(errSlot);

    const actRow = el("div", { className: "inline-actions" });
    const saveBtn = el("button", {
      type: "button",
      id: "exam-save-btn",
      className: "btn-key primary",
      onClick: function () {
        if (!api || typeof api.update_exam_config !== "function") return;
        const nextDate = dateInput.value.trim() || "none";
        const nextLimit = parseInt(limitInput.value, 10);
        if (!Number.isFinite(nextLimit) || nextLimit < 1 || nextLimit > 500) {
          errSlot.textContent = "1..500";
          return;
        }
        saveBtn.disabled = true;
        api.update_exam_config(goal.goal_id, nextDate, nextLimit).then(function (res) {
          if (res && res.payload) applyLivePayload(res.payload);
          closePopover();
          render();
        }).catch(function (err) {
          errSlot.textContent = err && err.message ? String(err.message) : "Error";
          saveBtn.disabled = false;
        });
      }
    }, t("today.save"));
    actRow.appendChild(saveBtn);
    if (curDate) {
      actRow.appendChild(el("button", {
        type: "button",
        className: "btn-key",
        onClick: function () {
          if (!api || typeof api.update_exam_config !== "function") return;
          api.update_exam_config(goal.goal_id, "none", null).then(function (res) {
            if (res && res.payload) applyLivePayload(res.payload);
            closePopover();
            render();
          }).catch(function (err) {
            errSlot.textContent = err && err.message ? String(err.message) : "Error";
          });
        }
      }, t("today.clearDate")));
    }
    form.appendChild(actRow);
    pop.appendChild(form);
    requestAnimationFrame(function () { dateInput.focus(); });
  }
