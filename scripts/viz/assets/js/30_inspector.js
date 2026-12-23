/* 30_inspector.js — Collapsible Inspector, FIRe badges, sources & auto-saving notes */

  async function flushNotesSave(goal, nodeId, valueToSave) {
    const api = getDesktopApi();
    if (!api || !goal || typeof api.update_node_notes !== "function") return;
    if (notesSaveTimer !== null) {
      window.clearTimeout(notesSaveTimer);
      notesSaveTimer = null;
    }
    const targetNode = goal.nodes.find(function (n) { return n.id === nodeId; });
    if (!targetNode || (targetNode.notes || "") === valueToSave) {
      if (state.notesNodeId === nodeId && state.notesDraft === valueToSave) {
        state.notesServerValue = valueToSave;
        state.notesDirty = false;
      }
      return;
    }

    state.notesStatus = "saving";
    updateNotesStatusDom();
    try {
      const res = await api.update_node_notes(goal.goal_id, nodeId, valueToSave);
      if (state.notesNodeId === nodeId) {
        state.notesServerValue = valueToSave;
        state.notesDirty = state.notesDraft !== valueToSave;
      }
      if (res && res.payload) applyLivePayload(res.payload);
      if (state.notesNodeId === nodeId) {
        state.notesStatus = "saved";
        updateNotesStatusDom();
        if (notesIndicatorTimer !== null) window.clearTimeout(notesIndicatorTimer);
        notesIndicatorTimer = window.setTimeout(function () {
          if (state.notesStatus === "saved") {
            state.notesStatus = "";
            updateNotesStatusDom();
          }
        }, 2000);
      }
    } catch (_err) {
      if (state.notesNodeId === nodeId) {
        state.notesStatus = "error";
        updateNotesStatusDom();
      }
    }
  }

  function updateNotesStatusDom() {
    const elStatus = document.getElementById("notes-save-status");
    if (!elStatus) return;
    if (state.notesStatus === "saving") {
      elStatus.className = "notes-saved";
      elStatus.textContent = t("inspector.notesSaving");
    } else if (state.notesStatus === "saved") {
      elStatus.className = "notes-saved";
      elStatus.textContent = t("inspector.notesSaved");
    } else if (state.notesStatus === "error") {
      elStatus.className = "notes-saved error";
      elStatus.textContent = t("inspector.notesError");
    } else {
      elStatus.textContent = "";
    }
  }

  function autoResizeTextarea(ta) {
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = Math.max(80, Math.min(280, ta.scrollHeight)) + "px";
  }

  async function changeNodeStatus(goal, nodeId, nextStatus) {
    const api = getDesktopApi();
    if (!api || !goal || state.statusBusy || typeof api.update_node_status !== "function") return;
    state.statusBusy = true;
    state.statusError = "";
    render();
    try {
      const res = await api.update_node_status(goal.goal_id, nodeId, nextStatus);
      if (res && res.payload) applyLivePayload(res.payload);
    } catch (err) {
      state.statusError = err && err.message ? String(err.message) : t("inspector.statusError");
    } finally {
      state.statusBusy = false;
      render();
    }
  }

  async function openLocalSource(goal, relPath, page) {
    const api = getDesktopApi();
    if (!api || !goal || typeof api.open_source !== "function") return;
    state.sourceFeedback = "";
    state.sourceFeedbackError = false;
    try {
      const res = await api.open_source(goal.goal_id, relPath, page === undefined ? null : page);
      if (res && res.demo_mode) state.sourceFeedback = t("inspector.sourceDemoHint");
      else if (res && res.ok) state.sourceFeedback = t("inspector.sourceOpened", { path: res.path || relPath });
      else { state.sourceFeedback = t("inspector.sourceError"); state.sourceFeedbackError = true; }
    } catch (err) {
      state.sourceFeedback = err && err.message ? String(err.message) : t("inspector.sourceError");
      state.sourceFeedbackError = true;
    }
    updateInspectorDom(goal);
  }

  function updateInspectorDom(goal) {
    const ws = document.querySelector(".workspace");
    if (!ws) return;
    const oldInsp = ws.querySelector(".inspector");
    const nextInsp = state.selectedNodeId ? buildInspector(goal) : null;
    if (oldInsp && nextInsp) ws.replaceChild(nextInsp, oldInsp);
    else if (oldInsp && !nextInsp) ws.removeChild(oldInsp);
    else if (!oldInsp && nextInsp) ws.appendChild(nextInsp);
  }

  function buildInspector(goal) {
    const node = goal.nodes.find(function (n) { return n.id === state.selectedNodeId; });
    if (!node) return el("aside", { className: "inspector" });
    const api = getDesktopApi();
    const panel = el("aside", { className: "inspector", id: "inspector-panel" });

    // 1. Header
    const head = el("div", { className: "inspector-head" });
    const headRow = el("div", { className: "inspector-head-row" });
    const eyebrows = el("div", { className: "inspector-eyebrow-group" });
    eyebrows.appendChild(el("span", { className: "eyebrow" }, t("inspector.tier", { tier: tierCode(node.tier) }) + " · " + weightLabel(node.exam_weight)));
    if (node.red_flag) eyebrows.appendChild(el("span", { className: "flag-text" }, "· " + t("inspector.redFlag")));
    headRow.appendChild(eyebrows);
    const closeBtn = el("button", {
      type: "button",
      className: "inspector-close",
      title: t("inspector.close"),
      "aria-label": t("inspector.close"),
      onClick: function () { selectNode(goal, null, false); }
    });
    closeBtn.appendChild(makeIcon("close", "sm"));
    headRow.appendChild(closeBtn);
    head.appendChild(headRow);
    head.appendChild(el("h2", { className: "inspector-title" }, node.title));
    if (node.readiness && node.readiness.has_cards) {
      const rdRow = el("div", { className: "inspector-readiness" });
      rdRow.appendChild(el("span", { className: "mono" }, t("inspector.readinessLine", {
        r: Math.round((node.readiness.r_own || 0) * 100),
        q20: Math.round((node.readiness.q20 || 0) * 100),
        eff: Math.round((node.readiness.r_eff || 0) * 100)
      })));
      if (node.remedial) {
        rdRow.appendChild(el("span", { className: "remedial-badge" }, t("inspector.remedialBadge")));
      }
      head.appendChild(rdRow);
    }

    const ctrlRow = el("div", { className: "inspector-controls" });
    if (api && typeof api.update_node_status === "function") {
      const sel = el("select", {
        id: "inspector-status-select",
        className: "status-select",
        "aria-label": t("inspector.statusAria"),
        onChange: function (ev) { changeNodeStatus(goal, node.id, ev.target.value); }
      });
      STATUS_ORDER.forEach(function (st) {
        const opt = el("option", { value: st }, statusLabel(st));
        if (st === node.status) opt.selected = true;
        sel.appendChild(opt);
      });
      sel.disabled = state.statusBusy;
      ctrlRow.appendChild(sel);
    } else {
      const stStatic = el("span", { className: "status-pill-static" });
      const d = el("span", { className: "status-dot" });
      d.style.background = statusColorVar(node.status);
      stStatic.appendChild(d);
      stStatic.appendChild(el("span", null, statusLabel(node.status)));
      ctrlRow.appendChild(stStatic);
    }

    const isCompass = state.compassTargetId === node.id;
    const compassBtn = el("button", {
      type: "button",
      id: "compass-toggle-btn",
      className: "btn-key" + (isCompass ? " active" : ""),
      onClick: function () { toggleCompassTarget(goal, node.id); }
    });
    compassBtn.appendChild(makeIcon("compass", "sm"));
    compassBtn.appendChild(el("span", null, isCompass ? t("inspector.compassActive") : t("inspector.compass")));
    ctrlRow.appendChild(compassBtn);
    head.appendChild(ctrlRow);
    if (state.statusError) head.appendChild(el("div", { className: "notes-saved error" }, state.statusError));
    panel.appendChild(head);

    // Conditional callouts
    if (state.antiStuporFocusNodeId === node.id && goal.anti_stupor && goal.anti_stupor.node_id === node.id) {
      const rk = goal.anti_stupor.reason_code || "ready_next";
      panel.appendChild(el("div", { className: "inspector-callout accent" }, t("inspector.focusStep", { reason: t("antiStuporReasons." + rk) })));
    }
    if (node.red_flag) {
      const rf = el("div", { className: "inspector-callout danger" });
      rf.appendChild(el("div", { className: "flag-text" }, t("inspector.redFlag")));
      const reasons = Array.isArray(node.red_flag_reasons) ? node.red_flag_reasons : [];
      if (reasons.length) {
        const ul = el("ul");
        reasons.forEach(function (c) { ul.appendChild(el("li", null, t("redFlagReasons." + c))); });
        rf.appendChild(ul);
      }
      panel.appendChild(rf);
    }
    if (isCompass) {
      const sec = el("div", { className: "inspector-section" });
      const steps = Array.isArray(node.compass_steps) ? node.compass_steps : [];
      sec.appendChild(el("div", { className: "eyebrow" }, t("inspector.compassSteps", { count: steps.length })));
      if (!steps.length) sec.appendChild(el("p", { className: "soft-hint" }, t("inspector.compassReady")));
      else {
        const ol = el("ol", { className: "compass-steps" });
        steps.forEach(function (sid, idx) {
          const target = goal.nodes.find(function (x) { return x.id === sid; });
          const b = el("button", {
            type: "button",
            className: "compass-step-btn" + (sid === node.id ? " current" : ""),
            onClick: function () { selectNode(goal, sid, true); }
          });
          b.appendChild(el("span", { className: "compass-step-idx" }, tierCode(idx + 1)));
          b.appendChild(el("span", { className: "inspector-link-title" }, target ? target.title : sid));
          ol.appendChild(b);
        });
        sec.appendChild(ol);
      }
      panel.appendChild(sec);
    }

    // 2. Why (book quote)
    if (node.why) {
      const sec = el("div", { className: "inspector-section" });
      sec.appendChild(el("div", { className: "eyebrow" }, t("inspector.why")));
      const q = el("div", { className: "inspector-why" });
      renderRichBlock(q, node.why, goal);
      sec.appendChild(q);
      panel.appendChild(sec);
    }

    // 3. Soft Prerequisites (+ optional FIRe encompassings weights)
    const encMap = (node.encompassings && typeof node.encompassings === "object") ? node.encompassings : {};
    const prereqIds = Array.isArray(node.prerequisites) ? node.prerequisites.slice() : [];
    const seenBase = {};
    prereqIds.forEach(function (pid) { seenBase[pid] = true; });
    Object.keys(encMap).sort().forEach(function (eid) {
      if (!seenBase[eid]) {
        prereqIds.push(eid);
        seenBase[eid] = true;
      }
    });
    if (prereqIds.length) {
      const sec = el("div", { className: "inspector-section" });
      sec.appendChild(el("div", { className: "eyebrow" }, t("inspector.base", { count: prereqIds.length })));
      let hasOpen = false;
      const list = el("div", { className: "inspector-link-list" });
      prereqIds.forEach(function (pid) {
        const target = goal.nodes.find(function (x) { return x.id === pid; });
        const st = target ? target.status : "locked";
        if (st !== "mastered") hasOpen = true;
        const row = el("button", {
          type: "button",
          className: "inspector-link-row",
          title: statusLabel(st),
          onClick: function () { selectNode(goal, pid, true); }
        });
        const l = el("span", { className: "inspector-link-left" });
        const d = el("span", { className: "status-dot" });
        d.style.background = statusColorVar(st);
        l.appendChild(d);
        l.appendChild(el("span", { className: "inspector-link-title" }, target ? target.title : pid));
        row.appendChild(l);
        const rWrap = el("span", { className: "inspector-link-right" });
        if (Object.prototype.hasOwnProperty.call(encMap, pid)) {
          const wVal = Number(encMap[pid]);
          if (Number.isFinite(wVal) && wVal > 0) {
            rWrap.appendChild(el("span", { className: "fire-weight-badge" }, "FIRe " + wVal.toFixed(1).replace(/\.0$/, "")));
          }
        }
        rWrap.appendChild(el("span", { className: "inspector-link-arrow" }, "↗"));
        row.appendChild(rWrap);
        list.appendChild(row);
      });
      if (hasOpen) sec.appendChild(el("p", { className: "soft-hint" }, t("inspector.softHint")));
      sec.appendChild(list);
      panel.appendChild(sec);
    }

    // 4. Mental model & Misconceptions (strictly hidden when empty)
    if (Array.isArray(node.mental_model) && node.mental_model.length) {
      const sec = el("div", { className: "inspector-section" });
      sec.appendChild(el("div", { className: "eyebrow" }, t("inspector.mentalModel")));
      const ul = el("ul", { className: "inspector-reasoning-list" });
      node.mental_model.forEach(function (item) {
        const li = el("li", { className: "inspector-reasoning-item" });
        renderRichBlock(li, item, goal);
        ul.appendChild(li);
      });
      sec.appendChild(ul);
      panel.appendChild(sec);
    }
    if (Array.isArray(node.misconceptions) && node.misconceptions.length) {
      const sec = el("div", { className: "inspector-section" });
      sec.appendChild(el("div", { className: "eyebrow" }, t("inspector.misconceptions")));
      const ul = el("ul", { className: "inspector-reasoning-list" });
      node.misconceptions.forEach(function (item) {
        const li = el("li", { className: "inspector-reasoning-item misconception" });
        renderRichBlock(li, item, goal);
        ul.appendChild(li);
      });
      sec.appendChild(ul);
      panel.appendChild(sec);
    }

    // 5. Sources (hidden if empty)
    const canOpenSource = Boolean(api && typeof api.open_source === "function");
    const refs = Array.isArray(node.source_ref) ? node.source_ref : [];
    const seen = new Set();
    refs.forEach(function (r) { if (r && r.file) seen.add(r.file); });
    const legacy = [];
    (node.sources_user || []).forEach(function (s) { if (!seen.has(s)) legacy.push({ file: s, label: s, tag: t("inspector.srcUser") }); });
    (node.sources_auto || []).forEach(function (s) { if (!seen.has(s)) legacy.push({ file: s, label: s, tag: t("inspector.srcAuto") }); });
    if (refs.length || legacy.length) {
      const sec = el("div", { className: "inspector-section" });
      sec.appendChild(el("div", { className: "eyebrow" }, t("inspector.sources")));
      refs.forEach(function (r) {
        const tag = canOpenSource ? "button" : "div";
        const row = el(tag, {
          type: canOpenSource ? "button" : null,
          className: "source-row" + (canOpenSource ? " clickable" : ""),
          onClick: canOpenSource ? function () { openLocalSource(goal, r.file, r.page); } : null
        });
        const l = el("span", { className: "source-row-left" });
        l.appendChild(makeIcon("doc", "sm"));
        l.appendChild(el("span", { className: "source-row-title" }, r.label || r.file));
        row.appendChild(l);
        if (r.page !== null && r.page !== undefined && r.page !== "") {
          row.appendChild(el("span", { className: "source-row-page" }, typeof r.page === "number" ? t("inspector.pagePrefix", { page: r.page }) : "#" + String(r.page)));
        }
        sec.appendChild(row);
      });
      legacy.forEach(function (entry) {
        const tag = canOpenSource ? "button" : "div";
        const row = el(tag, {
          type: canOpenSource ? "button" : null,
          className: "source-row" + (canOpenSource ? " clickable" : ""),
          onClick: canOpenSource ? function () { openLocalSource(goal, entry.file, null); } : null
        });
        const l = el("span", { className: "source-row-left" });
        l.appendChild(makeIcon("doc", "sm"));
        l.appendChild(el("span", { className: "source-row-title" }, entry.label));
        row.appendChild(l);
        row.appendChild(el("span", { className: "source-row-page" }, entry.tag));
        sec.appendChild(row);
      });
      if (state.sourceFeedback) {
        sec.appendChild(el("div", { className: "notes-saved" + (state.sourceFeedbackError ? " error" : "") }, state.sourceFeedback));
      }
      panel.appendChild(sec);
    }

    // 6. Auto-saving Notes
    const canEditNotes = Boolean(api && typeof api.update_node_notes === "function");
    if (canEditNotes || node.notes) {
      const sec = el("div", { className: "inspector-section" });
      const nh = el("div", { className: "inspector-section-head" });
      nh.appendChild(el("div", { className: "eyebrow" }, t("inspector.notes")));
      nh.appendChild(el("span", { id: "notes-save-status", className: "notes-saved" + (state.notesStatus === "error" ? " error" : "") }));
      sec.appendChild(nh);
      if (canEditNotes) {
        const ta = el("textarea", {
          id: "node-notes-input",
          className: "notes-textarea",
          placeholder: t("inspector.notesPlaceholder"),
          onInput: function (ev) {
            state.notesDraft = ev.target.value;
            state.notesDirty = state.notesDraft !== state.notesServerValue;
            autoResizeTextarea(ev.target);
            if (notesSaveTimer !== null) window.clearTimeout(notesSaveTimer);
            notesSaveTimer = window.setTimeout(function () {
              flushNotesSave(goal, node.id, state.notesDraft);
            }, NOTES_DEBOUNCE_MS);
          },
          onBlur: function () {
            flushNotesSave(goal, node.id, state.notesDraft);
          },
          onKeydown: function (ev) {
            if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") {
              ev.preventDefault();
              flushNotesSave(goal, node.id, state.notesDraft);
              ev.target.blur();
            } else if (ev.key === "Escape") {
              ev.preventDefault();
              ev.stopPropagation();
              ev.target.blur();
            }
          }
        });
        ta.value = state.notesNodeId === node.id ? state.notesDraft : (node.notes || "");
        sec.appendChild(ta);
        requestAnimationFrame(function () { autoResizeTextarea(ta); });
      } else {
        const ro = el("div", { className: "notes-readonly" });
        renderRichBlock(ro, node.notes, goal);
        sec.appendChild(ro);
      }
      panel.appendChild(sec);
      requestAnimationFrame(updateNotesStatusDom);
    }

    // 7. Collapsible Mastery Gate & Details
    const gateDone = GATE_KEYS.filter(function (k) { return Boolean(node.gate && node.gate[k]); }).length;
    const detSec = el("div", { className: "inspector-section" });
    const detBtn = el("button", {
      type: "button",
      className: "disclosure-toggle",
      "aria-expanded": state.inspectorDetailsOpen ? "true" : "false",
      onClick: function () { state.inspectorDetailsOpen = !state.inspectorDetailsOpen; updateInspectorDom(goal); }
    });
    detBtn.appendChild(el("span", { className: "eyebrow" }, t("inspector.detailsToggle", { done: gateDone, total: GATE_KEYS.length })));
    detBtn.appendChild(makeIcon(state.inspectorDetailsOpen ? "chevron-down" : "chevron-right", "sm"));
    detSec.appendChild(detBtn);

    if (state.inspectorDetailsOpen) {
      const body = el("div", { className: "disclosure-body" });
      const mg = el("div", { className: "metric-pair-grid" });
      [
        [t("inspector.statBkt"), Math.round((node.bkt_p_mastery || 0) * 100) + "%"],
        [t("inspector.statStreak"), String(node.consecutive_correct || 0)],
        [t("inspector.statLast"), node.last_studied || "—"],
        [t("inspector.statNext"), node.next_review || "—"]
      ].forEach(function (pair) {
        const cell = el("div", { className: "metric-mini" });
        cell.appendChild(el("div", { className: "metric-mini-k" }, pair[0]));
        cell.appendChild(el("div", { className: "metric-mini-v" }, pair[1]));
        mg.appendChild(cell);
      });
      body.appendChild(mg);

      const gl = el("ul", { className: "gate-list" });
      GATE_KEYS.forEach(function (key) {
        const ok = Boolean(node.gate && node.gate[key]);
        const li = el("li", { className: "gate-item" + (ok ? " ok" : "") });
        const mk = el("span", { className: "gate-mark" });
        if (ok) mk.appendChild(makeIcon("check", "sm"));
        li.appendChild(mk);
        li.appendChild(el("span", null, t("gates." + key)));
        gl.appendChild(li);
      });
      body.appendChild(gl);

      if (node.dependents && node.dependents.length) {
        body.appendChild(el("div", { className: "eyebrow" }, t("inspector.unlocks")));
        const dl = el("div", { className: "inspector-link-list" });
        node.dependents.forEach(function (did) {
          const target = goal.nodes.find(function (x) { return x.id === did; });
          const row = el("button", { type: "button", className: "inspector-link-row", onClick: function () { selectNode(goal, did, true); } });
          row.appendChild(el("span", { className: "inspector-link-title" }, target ? target.title : did));
          row.appendChild(el("span", { className: "inspector-link-arrow" }, "↗"));
          dl.appendChild(row);
        });
        body.appendChild(dl);
      }

      const nodeErrors = (goal.errors || []).filter(function (e) { return e.node_id === node.id; });
      if (nodeErrors.length) {
        body.appendChild(el("div", { className: "eyebrow" }, t("inspector.errors", { count: nodeErrors.length })));
        nodeErrors.forEach(function (e) {
          const item = el("div", { className: "node-error-item" + (state.highlightedErrorId === e.id ? " highlight" : "") });
          const eh = el("div", { className: "node-error-head" });
          eh.appendChild(el("span", null, errorTypeLabel(e.type) + (e.cbm_confidence ? " · C=" + e.cbm_confidence : "")));
          eh.appendChild(el("span", null, e.resolved ? t("inspector.resolved") : (e.hypercorrection_due || t("inspector.open"))));
          item.appendChild(eh);
          item.appendChild(el("div", null, e.what_happened || e.root_cause || e.id));
          body.appendChild(item);
        });
      }

      if (node.benchmark_refs && node.benchmark_refs.length) {
        body.appendChild(el("div", { className: "eyebrow" }, t("inspector.benchmarks")));
        body.appendChild(el("div", { className: "mono", style: "font-size:11px;color:var(--text-secondary);" }, node.benchmark_refs.join(" · ")));
      }
      detSec.appendChild(body);
    }
    panel.appendChild(detSec);

    return panel;
  }
