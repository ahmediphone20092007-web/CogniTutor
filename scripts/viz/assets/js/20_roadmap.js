/* 20_roadmap.js — Structure map, SVG layout, Compass, filters & zoom */

  let layoutCache = { width: 1000, height: 500, tierNums: [], padX: 40, nodeW: 228, colGap: 76, positions: {} };
  let currentSvgViewport = null;
  let currentSvgRoot = null;

  function computeCompassHighlight(goal) {
    const empty = { active: false, targetId: null, targetNode: null, steps: [], nodeSet: new Set(), edgeSet: new Set(), stepIndex: {} };
    if (!goal || !state.compassTargetId) return empty;
    const targetNode = goal.nodes.find(function (n) { return n.id === state.compassTargetId; });
    if (!targetNode) return empty;
    const steps = Array.isArray(targetNode.compass_steps) ? targetNode.compass_steps : [];
    const nodeIds = steps.length ? steps : [targetNode.id];
    const nodeSet = new Set(nodeIds);
    const stepIndex = {};
    steps.forEach(function (nid, idx) { stepIndex[nid] = idx + 1; });
    const edgeSet = new Set();
    goal.edges.forEach(function (e) {
      if (nodeSet.has(e.from) && nodeSet.has(e.to)) edgeSet.add(e.from + "->" + e.to);
    });
    return { active: true, targetId: targetNode.id, targetNode: targetNode, steps: steps, nodeSet: nodeSet, edgeSet: edgeSet, stepIndex: stepIndex };
  }

  function collectRelated(goal, startId) {
    const nodeMap = {};
    goal.nodes.forEach(function (n) { nodeMap[n.id] = n; });
    const anc = new Set();
    const desc = new Set();
    function walk(id, field, visited) {
      // Iterative traversal with cycle guard prevents stack overflow on cyclic roadmaps.
      const stack = [id];
      while (stack.length > 0) {
        const currentId = stack.pop();
        const item = nodeMap[currentId];
        if (!item) continue;
        const neighbors = item[field] || [];
        for (let i = 0; i < neighbors.length; i += 1) {
          const nextId = neighbors[i];
          if (nextId !== startId && !visited.has(nextId)) {
            visited.add(nextId);
            stack.push(nextId);
          }
        }
      }
    }
    if (startId && nodeMap[startId]) {
      walk(startId, "prerequisites", anc);
      walk(startId, "dependents", desc);
    }
    return { anc: anc, desc: desc };
  }

  function nodeMatchesFilters(node) {
    if (state.statusFilter !== "all" && node.status !== state.statusFilter) return false;
    if (state.highWeightOnly && !node.high_weight && node.exam_weight !== "high") return false;
    if (state.redFlagOnly && !node.red_flag) return false;
    if (state.flaggedOnly && !node.has_flagged_cards) return false;
    if (state.stale14dOnly && !node.stale_14d) return false;
    if (state.search.trim()) {
      const q = state.search.trim().toLowerCase();
      const hay = [
        node.title || "",
        node.id || "",
        node.why || "",
        node.notes || "",
        Array.isArray(node.mental_model) ? node.mental_model.join(" ") : "",
        Array.isArray(node.misconceptions) ? node.misconceptions.join(" ") : "",
        Array.isArray(node.tags) ? node.tags.join(" ") : "",
        statusLabel(node.status)
      ].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return false;
    }
    return true;
  }

  function wrapLines(text, maxChars, maxLines) {
    const words = String(text || "").split(/\s+/).filter(Boolean);
    const lines = [];
    let current = "";
    for (let i = 0; i < words.length; i += 1) {
      const w = words[i];
      const next = current ? current + " " + w : w;
      if (next.length <= maxChars) current = next;
      else {
        if (current) lines.push(current);
        current = w.length > maxChars ? w.slice(0, maxChars - 1) + "…" : w;
      }
      if (lines.length === maxLines) break;
    }
    if (lines.length < maxLines && current) lines.push(current);
    const joined = lines.join(" ").length;
    if (String(text || "").length > joined && lines.length > 0) {
      const last = lines[lines.length - 1];
      if (!last.endsWith("…")) lines[lines.length - 1] = last.length >= maxChars ? last.slice(0, maxChars - 1) + "…" : last + "…";
    }
    return lines;
  }

  function computeLayout(goal) {
    const nodeW = 228;
    const nodeH = 68;
    const colGap = 76;
    const rowGap = 16;
    const padX = 48;
    const padY = 64;

    const tiers = {};
    goal.nodes.forEach(function (n) {
      if (!tiers[n.tier]) tiers[n.tier] = [];
      tiers[n.tier].push(n);
    });
    const tierNums = Object.keys(tiers).map(Number).sort(function (a, b) { return a - b; });
    const weightRank = { high: 0, medium: 1, low: 2 };
    let maxRows = 1;
    tierNums.forEach(function (tNum) {
      tiers[tNum].sort(function (a, b) {
        const wa = ownGet(weightRank, a.exam_weight, 3);
        const wb = ownGet(weightRank, b.exam_weight, 3);
        return wa !== wb ? wa - wb : a.id.localeCompare(b.id);
      });
      if (tiers[tNum].length > maxRows) maxRows = tiers[tNum].length;
    });

    const contentH = maxRows * nodeH + Math.max(0, maxRows - 1) * rowGap;
    const positions = {};
    tierNums.forEach(function (tNum, colIdx) {
      const list = tiers[tNum];
      const colH = list.length * nodeH + Math.max(0, list.length - 1) * rowGap;
      const startY = padY + (contentH - colH) / 2;
      const x = padX + colIdx * (nodeW + colGap);
      list.forEach(function (n, rowIdx) {
        positions[n.id] = { x: x, y: startY + rowIdx * (nodeH + rowGap), w: nodeW, h: nodeH, tier: tNum };
      });
    });

    return {
      width: Math.max(520, padX * 2 + tierNums.length * nodeW + Math.max(0, tierNums.length - 1) * colGap),
      height: Math.max(360, padY + contentH + 48),
      tierNums: tierNums,
      padX: padX,
      nodeW: nodeW,
      colGap: colGap,
      positions: positions
    };
  }

  function applyTransform() {
    if (!currentSvgRoot) return;
    currentSvgRoot.setAttribute(
      "transform",
      "translate(" + state.panX.toFixed(1) + "," + state.panY.toFixed(1) + ") scale(" + state.zoom.toFixed(3) + ")"
    );
    const readout = document.getElementById("zoom-readout");
    if (readout) readout.textContent = Math.round(state.zoom * 100) + "%";
  }

  function fitGraph() {
    if (!currentSvgViewport) return;
    const rect = currentSvgViewport.getBoundingClientRect();
    const vw = rect.width || 900;
    const vh = rect.height || 600;
    const sx = (vw - 64) / layoutCache.width;
    const sy = (vh - 88) / layoutCache.height;
    state.zoom = Math.max(0.32, Math.min(1.08, Math.min(sx, sy)));
    state.panX = (vw - layoutCache.width * state.zoom) / 2;
    state.panY = (vh - layoutCache.height * state.zoom) / 2 + 12;
    state.hasManualView = true;
    applyTransform();
  }

  function centerOnNode(nodeId) {
    const pos = layoutCache.positions[nodeId];
    if (!pos || !currentSvgViewport) return;
    const rect = currentSvgViewport.getBoundingClientRect();
    const vw = rect.width || 800;
    const vh = rect.height || 560;
    state.zoom = Math.max(0.76, Math.min(1.05, state.zoom));
    state.panX = vw / 2 - (pos.x + pos.w / 2) * state.zoom;
    state.panY = vh / 2 - (pos.y + pos.h / 2) * state.zoom;
    state.hasManualView = true;
    applyTransform();
  }

  function triggerAntiStupor(goal) {
    if (!goal) return;
    closePopover();
    const step = goal.anti_stupor;
    if (!step || !step.node_id) {
      state.antiStuporFocusNodeId = null;
      state.antiStuporDoneFlash = true;
      render();
      return;
    }
    state.antiStuporDoneFlash = false;
    state.activeTab = "structure";
    state.compassTargetId = null;
    resetAllFilters();
    state.antiStuporFocusNodeId = step.node_id;
    selectNode(goal, step.node_id, true);
  }

  function toggleCompassTarget(goal, nodeId) {
    if (!goal || !nodeId) return;
    state.compassTargetId = state.compassTargetId === nodeId ? null : nodeId;
    state.antiStuporDoneFlash = false;
    render();
    if (state.compassTargetId) requestAnimationFrame(function () { centerOnNode(state.compassTargetId); });
  }

  function selectNode(goal, nodeId, shouldCenter) {
    if (nodeId !== state.selectedNodeId) {
      if (state.notesNodeId && state.notesStatus !== "saving") {
        flushNotesSave(goal, state.notesNodeId, state.notesDraft);
      }
      state.statusError = "";
      state.sourceFeedback = "";
      state.sourceFeedbackError = false;
      state.inspectorDetailsOpen = false;
      state.highlightedErrorId = null;
      if (nodeId) {
        const nextNode = goal.nodes.find(function (n) { return n.id === nodeId; });
        const nextNotes = nextNode ? (nextNode.notes || "") : "";
        state.notesNodeId = nodeId;
        state.notesDraft = nextNotes;
        state.notesServerValue = nextNotes;
        state.notesDirty = false;
        state.notesStatus = "";
      } else {
        state.notesNodeId = null;
        state.notesDraft = "";
        state.notesServerValue = "";
        state.notesDirty = false;
        state.notesStatus = "";
      }
    }
    state.selectedNodeId = nodeId;
    if (nodeId !== state.antiStuporFocusNodeId) state.antiStuporFocusNodeId = null;
    state.activeTab = "structure";
    render();
    if (shouldCenter && nodeId) requestAnimationFrame(function () { centerOnNode(nodeId); });
  }

  function renderFilterChipsOnly(goal) {
    const slot = document.getElementById("filter-chips-slot");
    if (!slot) return;
    slot.textContent = "";
    const chips = [];
    if (state.highWeightOnly) chips.push({ label: t("canvas.highWeight"), cls: "", clear: function () { state.highWeightOnly = false; } });
    if (state.redFlagOnly) chips.push({ label: t("canvas.redFlag"), cls: "danger", clear: function () { state.redFlagOnly = false; } });
    if (state.flaggedOnly) chips.push({ label: t("canvas.flaggedF"), cls: "progress", clear: function () { state.flaggedOnly = false; } });
    if (state.stale14dOnly) chips.push({ label: t("canvas.stale14d"), cls: "", clear: function () { state.stale14dOnly = false; } });
    if (state.statusFilter !== "all") chips.push({ label: statusLabel(state.statusFilter), cls: "", clear: function () { state.statusFilter = "all"; } });
    if (state.search.trim()) chips.push({ label: "“" + state.search.trim() + "”", cls: "", clear: function () { state.search = ""; } });

    chips.forEach(function (ch) {
      slot.appendChild(el("button", {
        type: "button",
        className: "filter-chip" + (ch.cls ? " " + ch.cls : ""),
        onClick: function () { ch.clear(); refreshGraphSvgOnly(goal); renderFilterChipsOnly(goal); }
      }, "× " + ch.label));
    });
  }

  function refreshGraphSvgOnly(goal) {
    if (!currentSvgViewport) return;
    const oldSvg = currentSvgViewport.querySelector("svg.roadmap-svg");
    if (oldSvg) currentSvgViewport.removeChild(oldSvg);
    const oldEmpty = currentSvgViewport.querySelector(".empty-canvas-msg");
    if (oldEmpty) currentSvgViewport.removeChild(oldEmpty);

    if (!goal.nodes.length) {
      currentSvgRoot = null;
      currentSvgViewport.appendChild(el("div", { className: "empty-canvas-msg empty-stage" }, t("canvas.emptyNodes")));
      return;
    }

    layoutCache = computeLayout(goal);
    const svg = svgEl("svg", { class: "roadmap-svg" });
    const rootG = svgEl("g");
    currentSvgRoot = rootG;

    layoutCache.tierNums.forEach(function (tNum, idx) {
      const colX = layoutCache.padX + idx * (layoutCache.nodeW + layoutCache.colGap);
      const centerX = colX + layoutCache.nodeW / 2;
      rootG.appendChild(svgEl("line", {
        x1: centerX, y1: 44, x2: centerX, y2: layoutCache.height - 20,
        stroke: "var(--guide-line)", "stroke-width": 1, "stroke-dasharray": "3 5"
      }));
      rootG.appendChild(svgEl("text", {
        x: centerX, y: 28,
        "text-anchor": "middle",
        "font-size": 11,
        "font-family": "var(--font-mono)",
        fill: "var(--text-muted)"
      }, tierCode(tNum)));
    });

    const related = collectRelated(goal, state.selectedNodeId);
    const compass = computeCompassHighlight(goal);
    const hasSelection = Boolean(state.selectedNodeId);
    const hasFilter = hasActiveFilters();
    const visibleMap = {};
    goal.nodes.forEach(function (n) { visibleMap[n.id] = nodeMatchesFilters(n); });

    goal.edges.forEach(function (edge) {
      const fromPos = layoutCache.positions[edge.from];
      const toPos = layoutCache.positions[edge.to];
      if (!fromPos || !toPos) return;
      const x1 = fromPos.x + fromPos.w;
      const y1 = fromPos.y + fromPos.h / 2;
      const x2 = toPos.x;
      const y2 = toPos.y + toPos.h / 2;
      const dx = Math.max(30, (x2 - x1) * 0.46);
      const d = "M " + x1 + " " + y1 + " C " + (x1 + dx) + " " + y1 + ", " + (x2 - dx) + " " + y2 + ", " + x2 + " " + y2;

      let cls = "edge-path";
      if (compass.active) {
        cls += compass.edgeSet.has(edge.from + "->" + edge.to) ? " compass" : " dimmed";
      } else if (hasSelection) {
        const inAnc = (edge.to === state.selectedNodeId || related.anc.has(edge.to)) && related.anc.has(edge.from);
        const inDesc = (edge.from === state.selectedNodeId || related.desc.has(edge.from)) && related.desc.has(edge.to);
        if (inAnc) cls += " anc";
        else if (inDesc) cls += " desc";
        else cls += " dimmed";
      } else if (hasFilter && (!visibleMap[edge.from] || !visibleMap[edge.to])) {
        cls += " dimmed";
      }
      rootG.appendChild(svgEl("path", { d: d, class: cls, "data-from": edge.from, "data-to": edge.to }));
    });

    goal.nodes.forEach(function (n) {
      const pos = layoutCache.positions[n.id];
      if (!pos) return;
      const isSelected = n.id === state.selectedNodeId;
      const isCompassNode = compass.active && compass.nodeSet.has(n.id);
      const isCompassTarget = compass.active && n.id === compass.targetId;
      const isAnc = related.anc.has(n.id);
      const isDesc = related.desc.has(n.id);
      const isRel = isSelected || isAnc || isDesc;

      let gCls = "node-group";
      if (isCompassTarget) gCls += " compass-target";
      else if (isCompassNode) gCls += " compass";
      if (isSelected) gCls += " selected";
      else if (!compass.active && isAnc) gCls += " anc";
      else if (!compass.active && isDesc) gCls += " desc";
      if (compass.active) { if (!isCompassNode) gCls += " dimmed"; }
      else if ((hasSelection && !isRel) || (!hasSelection && hasFilter && !visibleMap[n.id])) gCls += " dimmed";

      const g = svgEl("g", {
        transform: "translate(" + pos.x + "," + pos.y + ")",
        class: gCls,
        "data-node-id": n.id
      });
      g.addEventListener("mouseenter", function () {
        if (compass.active || hasSelection) return;
        rootG.querySelectorAll(".edge-path").forEach(function (ep) {
          if (ep.getAttribute("data-from") === n.id || ep.getAttribute("data-to") === n.id) ep.classList.add("hover-rel");
        });
      });
      g.addEventListener("mouseleave", function () {
        rootG.querySelectorAll(".edge-path.hover-rel").forEach(function (ep) { ep.classList.remove("hover-rel"); });
      });
      g.addEventListener("click", function (ev) {
        ev.stopPropagation();
        closePopover();
        selectNode(goal, state.selectedNodeId === n.id ? null : n.id, false);
      });

      g.appendChild(svgEl("rect", { class: "node-rect", x: 0, y: 0, width: pos.w, height: pos.h, rx: 6 }));
      if (isSelected) {
        g.appendChild(svgEl("rect", { class: "node-accent-bar", x: 0, y: 10, width: 2, height: pos.h - 20, rx: 1 }));
      }

      g.appendChild(svgEl("circle", { cx: 15, cy: 19, r: 3, fill: statusColorVar(n.status) }));

      const hasStepIdx = isCompassNode && Object.prototype.hasOwnProperty.call(compass.stepIndex, n.id);
      if (hasStepIdx) {
        g.appendChild(svgEl("text", {
          x: pos.w - 12, y: 20,
          "text-anchor": "end",
          "font-size": 10,
          "font-family": "var(--font-mono)",
          fill: "var(--accent)"
        }, tierCode(compass.stepIndex[n.id])));
      }

      const maxChars = hasStepIdx ? 21 : 25;
      const lines = wrapLines(n.title, maxChars, 2);
      lines.forEach(function (line, i) {
        g.appendChild(svgEl("text", {
          x: 26, y: 22 + i * 16,
          "font-size": 13,
          "font-weight": 500,
          "font-family": "var(--font-sans)",
          fill: n.status === "locked" ? "var(--text-secondary)" : "var(--text-primary)"
        }, line));
      });

      // Quiet bottom metadata: only real markers & progress > 0
      const markers = [];
      if (n.high_weight || n.exam_weight === "high") markers.push({ text: t("highBadge"), color: "var(--status-priority)" });
      if (n.red_flag) markers.push({ text: t("flagBadge"), color: "var(--status-danger)" });
      let mx = 26;
      markers.forEach(function (m) {
        g.appendChild(svgEl("text", {
          x: mx, y: pos.h - 10,
          "font-size": 10,
          "font-family": "var(--font-mono)",
          "letter-spacing": "0.06em",
          fill: m.color
        }, m.text));
        mx += m.text.length * 7 + 10;
      });
      const pct = Math.round((n.bkt_p_mastery || 0) * 100);
      if (pct > 0) {
        g.appendChild(svgEl("text", {
          x: pos.w - 12, y: pos.h - 10,
          "text-anchor": "end",
          "font-size": 10,
          "font-family": "var(--font-mono)",
          fill: "var(--text-muted)"
        }, pct + "%"));
      }
      rootG.appendChild(g);
    });

    svg.appendChild(rootG);
    currentSvgViewport.insertBefore(svg, currentSvgViewport.firstChild);
    if (!state.hasManualView) requestAnimationFrame(fitGraph);
    else applyTransform();
  }

  function buildRoadmapStage(goal) {
    const viewport = el("div", { className: "roadmap-stage", id: "graph-viewport" });
    currentSvgViewport = viewport;

    let dragging = false;
    let didDrag = false;
    let activePointerId = null;
    let dragStartX = 0;
    let dragStartY = 0;
    let startPanX = 0;
    let startPanY = 0;

    function releaseDrag() {
      if (activePointerId !== null) {
        try {
          if (viewport.hasPointerCapture && viewport.hasPointerCapture(activePointerId)) viewport.releasePointerCapture(activePointerId);
        } catch (_err) {}
        activePointerId = null;
      }
    }

    viewport.addEventListener("pointerdown", function (ev) {
      if (ev.button !== 0) return;
      if (ev.target && ev.target.closest && ev.target.closest(".node-group, .canvas-hud-top, .zoom-pill")) return;
      dragging = true;
      didDrag = false;
      activePointerId = ev.pointerId;
      dragStartX = ev.clientX;
      dragStartY = ev.clientY;
      startPanX = state.panX;
      startPanY = state.panY;
      try { viewport.setPointerCapture(ev.pointerId); } catch (_err) {}
    });
    viewport.addEventListener("pointermove", function (ev) {
      if (!dragging) return;
      const dx = ev.clientX - dragStartX;
      const dy = ev.clientY - dragStartY;
      if (!didDrag && Math.hypot(dx, dy) > 4) { didDrag = true; viewport.classList.add("dragging"); }
      if (!didDrag) return;
      state.panX = startPanX + dx;
      state.panY = startPanY + dy;
      state.hasManualView = true;
      applyTransform();
    });
    viewport.addEventListener("pointerup", function () {
      if (!dragging) return;
      const wasClick = !didDrag;
      dragging = false;
      didDrag = false;
      viewport.classList.remove("dragging");
      releaseDrag();
      // Handle background deselect on pointerup because setPointerCapture redirects click to viewport.
      if (wasClick && state.selectedNodeId) selectNode(goal, null, false);
    });
    viewport.addEventListener("pointercancel", function () {
      dragging = false;
      didDrag = false;
      viewport.classList.remove("dragging");
      releaseDrag();
    });
    viewport.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      const rect = viewport.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      const my = ev.clientY - rect.top;
      const factor = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
      const nextZoom = Math.max(0.28, Math.min(2.2, state.zoom * factor));
      state.panX = mx - ((mx - state.panX) / state.zoom) * nextZoom;
      state.panY = my - ((my - state.panY) / state.zoom) * nextZoom;
      state.zoom = nextZoom;
      state.hasManualView = true;
      applyTransform();
    }, { passive: false });

    const hud = el("div", { className: "canvas-hud-top" });
    const filterBtn = el("button", {
      type: "button",
      id: "filters-popover-btn",
      className: "hud-pill" + (hasActiveFilters() ? " active-filter" : ""),
      "aria-haspopup": "menu",
      "aria-expanded": state.popover === "filters" ? "true" : "false",
      onClick: function (ev) { ev.stopPropagation(); openPopover("filters", filterBtn, false); }
    });
    filterBtn.appendChild(makeIcon("filter", "sm"));
    filterBtn.appendChild(el("span", null, t("canvas.filters")));
    hud.appendChild(filterBtn);

    const antiBtn = el("button", {
      type: "button",
      id: "anti-stupor-btn",
      className: "hud-pill",
      onClick: function () { triggerAntiStupor(goal); }
    });
    antiBtn.appendChild(makeIcon("compass", "sm"));
    antiBtn.appendChild(el("span", null, state.antiStuporDoneFlash ? t("canvas.antiStuporDone") : t("canvas.antiStupor")));
    hud.appendChild(antiBtn);

    const compass = computeCompassHighlight(goal);
    if (compass.active && compass.targetNode) {
      const cPill = el("button", {
        type: "button",
        className: "hud-pill accent",
        onClick: function () { state.compassTargetId = null; render(); }
      }, t("canvas.compassLabel", { title: compass.targetNode.title }) + "  ×");
      hud.appendChild(cPill);
    }

    hud.appendChild(el("div", { id: "filter-chips-slot", style: "display:inline-flex;flex-wrap:wrap;gap:6px;" }));
    viewport.appendChild(hud);

    const zoomPill = el("div", { className: "zoom-pill" });
    zoomPill.appendChild(el("button", {
      type: "button",
      className: "zoom-btn",
      title: t("canvas.zoomOut"),
      onClick: function () { state.zoom = Math.max(0.28, state.zoom / 1.16); state.hasManualView = true; applyTransform(); }
    }, "−"));
    zoomPill.appendChild(el("button", {
      type: "button",
      id: "zoom-readout",
      className: "zoom-btn zoom-readout",
      title: t("canvas.zoomFit"),
      onClick: function () { fitGraph(); }
    }, Math.round(state.zoom * 100) + "%"));
    zoomPill.appendChild(el("button", {
      type: "button",
      className: "zoom-btn",
      title: t("canvas.zoomIn"),
      onClick: function () { state.zoom = Math.min(2.2, state.zoom * 1.16); state.hasManualView = true; applyTransform(); }
    }, "+"));
    viewport.appendChild(zoomPill);

    refreshGraphSvgOnly(goal);
    renderFilterChipsOnly(goal);
    return viewport;
  }
