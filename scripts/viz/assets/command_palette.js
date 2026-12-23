function createCommandPalette(opts) {
  "use strict";

  const getGoal = opts.getGoal;
  const getActions = typeof opts.getActions === "function" ? opts.getActions : function () { return []; };
  const t = opts.t;
  const statusLabel = opts.statusLabel;
  const errorTypeLabel = opts.errorTypeLabel;
  const onSelectNode = opts.onSelectNode;
  const onSelectCard = opts.onSelectCard;
  const onSelectError = opts.onSelectError;

  let backdrop = null;
  let inputEl = null;
  let listEl = null;
  let flatItems = [];
  let activeIndex = 0;

  function makeSnippet(text, maxLen) {
    const clean = String(text || "").replace(/\s+/g, " ").trim();
    if (!clean) return "";
    if (clean.length <= maxLen) return clean;
    return clean.slice(0, maxLen - 1) + "…";
  }

  function buildIndex(goal) {
    const entries = [];
    const nodeTitleMap = {};
    if (goal) {
      (goal.nodes || []).forEach(function (n) { nodeTitleMap[n.id] = n.title || n.id; });

      (goal.nodes || []).forEach(function (n) {
        const tagsText = Array.isArray(n.tags) ? n.tags.join(" ") : "";
        const mmText = Array.isArray(n.mental_model) ? n.mental_model.join(" ") : "";
        const mcText = Array.isArray(n.misconceptions) ? n.misconceptions.join(" ") : "";
        const stLabel = statusLabel(n.status);
        const metaParts = [stLabel];
        if (n.red_flag) metaParts.push(t("inspector.redFlag"));
        if (n.high_weight) metaParts.push(t("highBadge"));
        entries.push({
          section: "nodes",
          kind: "node",
          id: n.id,
          nodeId: n.id,
          title: n.title || n.id,
          sub: makeSnippet(n.why || n.notes || mmText || tagsText || "", 80),
          meta: metaParts.join(" · "),
          titleLower: String(n.title || "").toLowerCase(),
          idLower: String(n.id || "").toLowerCase(),
          bodyLower: [n.why || "", n.notes || "", mmText, mcText, tagsText, n.status || "", stLabel].join(" ").toLowerCase(),
          priority: (goal.anti_stupor && goal.anti_stupor.node_id === n.id ? 3 : 0) + (n.red_flag ? 2 : 0) + (n.high_weight ? 1 : 0)
        });
      });

      const cards = Array.isArray(goal.cards) ? goal.cards : (goal.due && Array.isArray(goal.due.cards) ? goal.due.cards : []);
      cards.forEach(function (c) {
        const nodeTitle = nodeTitleMap[c.node_id] || c.node_id || "";
        const badges = [];
        if (c.flagged_for_review) badges.push("F");
        if (c.is_due) badges.push(t("palette.dueBadge"));
        if (nodeTitle) badges.push(makeSnippet(nodeTitle, 24));
        entries.push({
          section: "cards",
          kind: "card",
          id: c.id,
          nodeId: c.node_id,
          title: makeSnippet(c.front || c.id, 68),
          sub: makeSnippet(c.back || "", 80),
          meta: badges.join(" · "),
          titleLower: String(c.front || "").toLowerCase(),
          idLower: String(c.id || "").toLowerCase(),
          bodyLower: [c.back || "", c.node_id || "", nodeTitle, c.type || ""].join(" ").toLowerCase(),
          priority: (c.flagged_for_review ? 3 : 0) + (c.is_due ? 2 : 0)
        });
      });

      (goal.errors || []).forEach(function (e) {
        const nodeTitle = nodeTitleMap[e.node_id] || e.node_id || "";
        entries.push({
          section: "cards",
          kind: "error",
          id: e.id,
          nodeId: e.node_id,
          title: makeSnippet(e.what_happened || e.root_cause || e.id, 68),
          sub: makeSnippet(e.root_cause || e.fix_action || "", 80),
          meta: [t("palette.kindError"), errorTypeLabel(e.type), makeSnippet(nodeTitle, 20)].filter(Boolean).join(" · "),
          titleLower: String(e.what_happened || "").toLowerCase(),
          idLower: String(e.id || "").toLowerCase(),
          bodyLower: [e.root_cause || "", e.fix_action || "", e.node_id || "", nodeTitle, e.type || ""].join(" ").toLowerCase(),
          priority: e.resolved ? 0 : 1
        });
      });
    }

    const actions = getActions() || [];
    actions.forEach(function (act) {
      if (!act || typeof act.run !== "function") return;
      entries.push({
        section: "actions",
        kind: "action",
        id: act.id,
        title: act.title,
        sub: act.sub || "",
        meta: act.shortcut || "",
        run: act.run,
        titleLower: String(act.title || "").toLowerCase(),
        idLower: String(act.id || "").toLowerCase(),
        bodyLower: [act.keywords || "", act.sub || ""].join(" ").toLowerCase(),
        priority: act.priority || 0
      });
    });

    return entries;
  }

  function scoreEntry(entry, query) {
    if (!query) return 10 + (entry.priority || 0);
    if (entry.titleLower === query || entry.idLower === query) return 1000;
    if (entry.titleLower.indexOf(query) === 0 || entry.idLower.indexOf(query) === 0) return 800;
    if (entry.titleLower.indexOf(query) !== -1) return 600 + (entry.priority || 0);
    if (entry.idLower.indexOf(query) !== -1) return 500 + (entry.priority || 0);
    if (entry.bodyLower.indexOf(query) !== -1) return 300 + (entry.priority || 0);
    return -1;
  }

  function sectionTitle(key) {
    if (key === "nodes") return t("palette.sectionNodes");
    if (key === "cards") return t("palette.sectionCards");
    return t("palette.sectionActions");
  }

  function renderResults(grouped) {
    if (!listEl) return;
    listEl.textContent = "";
    flatItems = [];

    const order = ["nodes", "cards", "actions"];
    let totalRendered = 0;

    order.forEach(function (secKey) {
      const bucket = grouped[secKey];
      if (!bucket || !bucket.length) return;

      const label = document.createElement("div");
      label.className = "cmdk-section-label";
      label.textContent = sectionTitle(secKey);
      listEl.appendChild(label);

      bucket.forEach(function (entry) {
        const idx = flatItems.length;
        flatItems.push(entry);
        totalRendered += 1;

        const row = document.createElement("button");
        row.type = "button";
        row.className = "cmdk-item" + (idx === activeIndex ? " active" : "");
        row.setAttribute("role", "option");
        row.setAttribute("aria-selected", idx === activeIndex ? "true" : "false");

        const main = document.createElement("div");
        main.className = "cmdk-item-main";
        const title = document.createElement("div");
        title.className = "cmdk-item-title";
        title.textContent = entry.title;
        main.appendChild(title);
        if (entry.sub) {
          const sub = document.createElement("div");
          sub.className = "cmdk-item-sub";
          sub.textContent = entry.sub;
          main.appendChild(sub);
        }
        row.appendChild(main);

        if (entry.meta) {
          const meta = document.createElement("span");
          meta.className = "cmdk-item-meta";
          meta.textContent = entry.meta;
          row.appendChild(meta);
        }

        row.addEventListener("mouseenter", function () {
          if (activeIndex !== idx) {
            activeIndex = idx;
            updateActiveClass();
          }
        });
        row.addEventListener("click", function () {
          chooseItem(entry);
        });
        listEl.appendChild(row);
      });
    });

    if (!totalRendered) {
      const empty = document.createElement("div");
      empty.className = "cmdk-empty";
      empty.textContent = t("palette.empty");
      listEl.appendChild(empty);
    }
  }

  function updateActiveClass() {
    if (!listEl) return;
    const rows = listEl.querySelectorAll(".cmdk-item");
    for (let i = 0; i < rows.length; i += 1) {
      const isActive = i === activeIndex;
      rows[i].classList.toggle("active", isActive);
      rows[i].setAttribute("aria-selected", isActive ? "true" : "false");
      if (isActive && rows[i].scrollIntoView) {
        rows[i].scrollIntoView({ block: "nearest" });
      }
    }
  }

  function filterAndRender() {
    const goal = getGoal();
    const q = inputEl ? inputEl.value.trim().toLowerCase() : "";
    const allEntries = buildIndex(goal);
    const grouped = { nodes: [], cards: [], actions: [] };

    const scored = [];
    for (let i = 0; i < allEntries.length; i += 1) {
      const s = scoreEntry(allEntries[i], q);
      if (s >= 0) scored.push({ entry: allEntries[i], score: s });
    }
    scored.sort(function (a, b) {
      if (b.score !== a.score) return b.score - a.score;
      return String(a.entry.title).localeCompare(String(b.entry.title));
    });

    const limits = q ? { nodes: 12, cards: 12, actions: 10 } : { nodes: 6, cards: 5, actions: 8 };
    scored.forEach(function (item) {
      const sec = item.entry.section;
      if (grouped[sec] && grouped[sec].length < limits[sec]) {
        grouped[sec].push(item.entry);
      }
    });

    activeIndex = 0;
    renderResults(grouped);
  }

  function chooseItem(entry) {
    close();
    if (!entry) return;
    if (entry.kind === "action" && typeof entry.run === "function") {
      entry.run();
    } else if (entry.kind === "node") {
      onSelectNode(entry.nodeId);
    } else if (entry.kind === "card") {
      onSelectCard(entry.id, entry.nodeId);
    } else if (entry.kind === "error") {
      onSelectError(entry.id, entry.nodeId);
    }
  }

  function onKeyDown(ev) {
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      close();
      return;
    }
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      if (!flatItems.length) return;
      activeIndex = (activeIndex + 1) % flatItems.length;
      updateActiveClass();
      return;
    }
    if (ev.key === "ArrowUp") {
      ev.preventDefault();
      if (!flatItems.length) return;
      activeIndex = (activeIndex - 1 + flatItems.length) % flatItems.length;
      updateActiveClass();
      return;
    }
    if (ev.key === "Enter") {
      ev.preventDefault();
      if (flatItems.length && flatItems[activeIndex]) {
        chooseItem(flatItems[activeIndex]);
      }
    }
  }

  function open() {
    if (backdrop) {
      if (inputEl) {
        inputEl.focus();
        inputEl.select();
      }
      return;
    }
    backdrop = document.createElement("div");
    backdrop.className = "cmdk-backdrop";
    backdrop.addEventListener("mousedown", function (ev) {
      if (ev.target === backdrop) close();
    });

    const modal = document.createElement("div");
    modal.className = "cmdk-modal";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    modal.setAttribute("aria-label", t("palette.title"));

    const inputWrap = document.createElement("div");
    inputWrap.className = "cmdk-input-wrap";
    inputEl = document.createElement("input");
    inputEl.type = "text";
    inputEl.className = "cmdk-input";
    inputEl.placeholder = t("palette.placeholder");
    inputEl.setAttribute("autocomplete", "off");
    inputEl.addEventListener("input", filterAndRender);
    inputEl.addEventListener("keydown", onKeyDown);
    inputWrap.appendChild(inputEl);

    const kbd = document.createElement("span");
    kbd.className = "kbd-key";
    kbd.textContent = "ESC";
    inputWrap.appendChild(kbd);
    modal.appendChild(inputWrap);

    listEl = document.createElement("div");
    listEl.className = "cmdk-list";
    listEl.setAttribute("role", "listbox");
    modal.appendChild(listEl);

    const footer = document.createElement("div");
    footer.className = "cmdk-footer";
    footer.textContent = t("palette.footerHint");
    modal.appendChild(footer);

    backdrop.appendChild(modal);
    document.body.appendChild(backdrop);

    filterAndRender();
    requestAnimationFrame(function () {
      if (inputEl) inputEl.focus();
    });
  }

  function close() {
    if (backdrop && backdrop.parentNode) {
      backdrop.parentNode.removeChild(backdrop);
    }
    backdrop = null;
    inputEl = null;
    listEl = null;
    flatItems = [];
    activeIndex = 0;
  }

  function isOpen() {
    return Boolean(backdrop);
  }

  function refresh() {
    if (backdrop) {
      filterAndRender();
    }
  }

  return {
    open: open,
    close: close,
    isOpen: isOpen,
    refresh: refresh
  };
}
