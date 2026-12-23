function copyTextWithFallback(text) {
  const value = String(text || "");
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    return navigator.clipboard.writeText(value).catch(function () {
      return fallbackCopy(value);
    });
  }
  return Promise.resolve(fallbackCopy(value));
}

function fallbackCopy(value) {
  try {
    const area = document.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "readonly");
    area.style.position = "fixed";
    area.style.left = "-9999px";
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    document.body.removeChild(area);
  } catch (_err) {
    // Ignore copy failures in restricted webviews.
  }
}

function renderHighlightedCode(codeEl, source, lang) {
  const normLang = String(lang || "").toLowerCase();
  const isSql = normLang === "sql" || normLang === "postgres" || normLang === "sqlite";
  const isPy = normLang === "py" || normLang === "python";
  const isJs = normLang === "js" || normLang === "javascript" || normLang === "ts" || normLang === "typescript";
  const isHashComment = isPy || normLang === "bash" || normLang === "sh" || normLang === "yaml" || normLang === "yml" || normLang === "toml";
  const isSlashComment = isJs || normLang === "c" || normLang === "cpp" || normLang === "go" || normLang === "rust" || normLang === "java" || normLang === "cs";

  const kwSet = new Set(
    isSql
      ? ["select", "from", "where", "join", "left", "right", "inner", "outer", "on", "as", "and", "or", "not", "null", "is", "in", "group", "by", "order", "limit", "insert", "into", "values", "update", "set", "delete", "create", "table", "index", "begin", "commit", "rollback", "true", "false"]
      : isPy
        ? ["def", "class", "return", "import", "from", "as", "async", "await", "if", "elif", "else", "for", "while", "try", "except", "finally", "with", "yield", "raise", "pass", "break", "continue", "and", "or", "not", "in", "is", "lambda", "True", "False", "None"]
        : ["function", "const", "let", "var", "return", "if", "else", "for", "while", "try", "catch", "finally", "async", "await", "class", "new", "import", "export", "from", "true", "false", "null", "undefined", "throw", "switch", "case", "break", "continue", "typeof"]
  );
  const typeSet = new Set(["int", "str", "float", "bool", "dict", "list", "set", "tuple", "Optional", "Any", "Response", "Request", "Depends", "BaseModel", "Promise", "Array", "Object", "String", "Number", "JSON", "SELECT", "TEXT", "INTEGER", "BIGINT", "BOOLEAN"]);

  function pushSpan(cls, text) {
    if (!text) return;
    if (!cls) {
      codeEl.appendChild(document.createTextNode(text));
      return;
    }
    const span = document.createElement("span");
    span.className = cls;
    span.textContent = text;
    codeEl.appendChild(span);
  }

  let i = 0;
  const len = source.length;
  while (i < len) {
    const ch = source[i];
    const next = i + 1 < len ? source[i + 1] : "";

    // Comments
    if ((isHashComment && ch === "#") || (isSql && ch === "-" && next === "-") || (isSlashComment && ch === "/" && next === "/")) {
      let end = source.indexOf("\n", i);
      if (end === -1) end = len;
      pushSpan("tok-com", source.slice(i, end));
      i = end;
      continue;
    }
    if (isSlashComment && ch === "/" && next === "*") {
      let end = source.indexOf("*/", i + 2);
      end = end === -1 ? len : end + 2;
      pushSpan("tok-com", source.slice(i, end));
      i = end;
      continue;
    }

    // Strings
    if (ch === "\"" || ch === "'" || ch === "`") {
      const quote = ch;
      let j = i + 1;
      while (j < len) {
        if (source[j] === "\\" && j + 1 < len) {
          j += 2;
          continue;
        }
        if (source[j] === quote) {
          j += 1;
          break;
        }
        j += 1;
      }
      pushSpan("tok-str", source.slice(i, j));
      i = j;
      continue;
    }

    // Numbers
    if (ch >= "0" && ch <= "9") {
      let j = i + 1;
      while (j < len && ((source[j] >= "0" && source[j] <= "9") || source[j] === "." || source[j] === "_")) {
        j += 1;
      }
      pushSpan("tok-num", source.slice(i, j));
      i = j;
      continue;
    }

    // Identifiers / keywords
    if ((ch >= "A" && ch <= "Z") || (ch >= "a" && ch <= "z") || ch === "_") {
      let j = i + 1;
      while (
        j < len &&
        ((source[j] >= "A" && source[j] <= "Z") ||
          (source[j] >= "a" && source[j] <= "z") ||
          (source[j] >= "0" && source[j] <= "9") ||
          source[j] === "_")
      ) {
        j += 1;
      }
      const word = source.slice(i, j);
      const cmp = isSql ? word.toLowerCase() : word;
      if (kwSet.has(cmp)) {
        pushSpan("tok-kw", word);
      } else if (typeSet.has(word)) {
        pushSpan("tok-type", word);
      } else if (j < len && source[j] === "(") {
        pushSpan("tok-fn", word);
      } else {
        pushSpan("", word);
      }
      i = j;
      continue;
    }

    // Plain character run
    let j = i + 1;
    while (j < len) {
      const c = source[j];
      if (
        (c >= "A" && c <= "Z") ||
        (c >= "a" && c <= "z") ||
        (c >= "0" && c <= "9") ||
        c === "_" || c === "\"" || c === "'" || c === "`" || c === "#" || c === "-" || c === "/"
      ) {
        break;
      }
      j += 1;
    }
    pushSpan("", source.slice(i, j));
    i = j;
  }
}

function renderMathNode(expr, displayMode) {
  const host = document.createElement(displayMode ? "div" : "span");
  host.className = displayMode ? "math-display" : "math-inline";
  const katexLib = typeof window !== "undefined" ? window.katex : null;
  if (katexLib && typeof katexLib.render === "function") {
    try {
      katexLib.render(expr, host, {
        displayMode: Boolean(displayMode),
        output: "html",
        throwOnError: true,
        strict: "ignore",
        trust: false
      });
      return host;
    } catch (_err) {
      // Fall back cleanly to raw LaTeX text on syntax errors.
    }
  }
  const fb = document.createElement("code");
  fb.className = "math-fallback mono";
  fb.textContent = displayMode ? "$$" + expr + "$$" : "$" + expr + "$";
  host.textContent = "";
  host.appendChild(fb);
  return host;
}

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function isSafeImageDataUri(uri) {
  if (typeof uri !== "string") return false;
  return /^data:image\/(?:png|jpeg|gif|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$/i.test(uri);
}

function isDisallowedImageScheme(rawPath) {
  if (typeof rawPath !== "string") return true;
  const trimmed = rawPath.trim();
  if (!trimmed || /[\u0000-\u001f\u007f]/.test(trimmed)) return true;
  const compact = trimmed.replace(/[\u0000-\u0020\u007f]+/g, "").toLowerCase();
  // Block all URI schemes (including control-char obfuscated ones), protocol-relative, absolute, and traversal paths.
  if (/^[a-z][a-z0-9+.-]*:/i.test(compact)) return true;
  if (trimmed.indexOf("//") === 0 || trimmed.indexOf("/") === 0 || trimmed.indexOf("\\") === 0) return true;
  if (trimmed.split(/[\\/]/).some(function (seg) { return seg === "" || seg === "." || seg === ".."; })) return true;
  return false;
}

function createImageFigure(alt, dataUri) {
  if (!isSafeImageDataUri(dataUri)) {
    const blocked = document.createElement("span");
    blocked.className = "rich-img-fallback mono";
    blocked.textContent = alt ? "[image: " + alt + "]" : "[image]";
    return blocked;
  }
  const fig = document.createElement("figure");
  fig.className = "rich-figure";
  const img = document.createElement("img");
  img.className = "rich-img";
  img.setAttribute("src", dataUri);
  img.setAttribute("alt", alt || "");
  fig.appendChild(img);
  if (alt) {
    const cap = document.createElement("figcaption");
    cap.className = "rich-figcaption";
    cap.textContent = alt;
    fig.appendChild(cap);
  }
  return fig;
}

function appendInlineRich(parent, lineText, opts) {
  const inlineAssets = opts && opts.inlineAssets && typeof opts.inlineAssets === "object" ? opts.inlineAssets : {};
  const resolveAsset = opts && typeof opts.resolveAsset === "function" ? opts.resolveAsset : null;
  const imageFallbackLabel = (opts && opts.imageUnavailableLabel) || "[image]";

  let i = 0;
  const len = lineText.length;
  let plainBuf = "";

  function flushPlain() {
    if (plainBuf) {
      parent.appendChild(document.createTextNode(plainBuf));
      plainBuf = "";
    }
  }

  while (i < len) {
    const ch = lineText[i];

    // Escaped dollar sign
    if (ch === "\\" && i + 1 < len && lineText[i + 1] === "$") {
      plainBuf += "$";
      i += 2;
      continue;
    }

    // Inline code takes priority over $ so code containing $ stays intact.
    if (ch === "`") {
      const end = lineText.indexOf("`", i + 1);
      if (end !== -1 && end > i + 1) {
        flushPlain();
        const code = document.createElement("code");
        code.className = "inline-code mono";
        code.textContent = lineText.slice(i + 1, end);
        parent.appendChild(code);
        i = end + 1;
        continue;
      }
    }

    // Local Markdown image: ![alt](path)
    if (ch === "!" && i + 1 < len && lineText[i + 1] === "[") {
      const closeBracket = lineText.indexOf("]", i + 2);
      if (closeBracket !== -1 && lineText[closeBracket + 1] === "(") {
        const closeParen = lineText.indexOf(")", closeBracket + 2);
        if (closeParen !== -1) {
          const alt = lineText.slice(i + 2, closeBracket).trim();
          const rawPath = lineText.slice(closeBracket + 2, closeParen).trim().replace(/\\/g, "/");
          flushPlain();
          if (isDisallowedImageScheme(rawPath)) {
            const blocked = document.createElement("span");
            blocked.className = "rich-img-fallback mono";
            blocked.textContent = imageFallbackLabel + (alt ? ": " + alt : "");
            parent.appendChild(blocked);
          } else if (Object.prototype.hasOwnProperty.call(inlineAssets, rawPath) && isSafeImageDataUri(inlineAssets[rawPath])) {
            parent.appendChild(createImageFigure(alt, inlineAssets[rawPath]));
          } else if (resolveAsset) {
            const holder = document.createElement("span");
            holder.className = "rich-img-fallback mono";
            holder.textContent = alt ? "[" + alt + " · " + rawPath + "]" : "[" + rawPath + "]";
            parent.appendChild(holder);
            Promise.resolve(resolveAsset(rawPath)).then(function (uri) {
              if (isSafeImageDataUri(uri) && holder.parentNode) {
                holder.parentNode.replaceChild(createImageFigure(alt, uri), holder);
              }
            }).catch(function () {
              // Keep quiet fallback text when image cannot be loaded.
            });
          } else {
            const ph = document.createElement("span");
            ph.className = "rich-img-fallback mono";
            ph.textContent = alt ? "[" + alt + " · " + rawPath + "]" : "[" + rawPath + "]";
            parent.appendChild(ph);
          }
          i = closeParen + 1;
          continue;
        }
      }
    }

    // Inline display math $$...$$ inside a single line
    if (ch === "$" && i + 1 < len && lineText[i + 1] === "$") {
      const end = lineText.indexOf("$$", i + 2);
      if (end !== -1 && end > i + 2) {
        flushPlain();
        parent.appendChild(renderMathNode(lineText.slice(i + 2, end).trim(), true));
        i = end + 2;
        continue;
      }
    }

    // Inline math $...$
    if (ch === "$") {
      const end = lineText.indexOf("$", i + 1);
      if (end !== -1 && end > i + 1) {
        const inner = lineText.slice(i + 1, end);
        // Avoid treating currency spans like "$10 and $20" or leading/trailing spaces as math.
        if (inner[0] !== " " && inner[inner.length - 1] !== " " && inner.indexOf("\n") === -1) {
          flushPlain();
          parent.appendChild(renderMathNode(inner, false));
          i = end + 1;
          continue;
        }
      }
    }

    // Bold **...**
    if (ch === "*" && i + 1 < len && lineText[i + 1] === "*") {
      const end = lineText.indexOf("**", i + 2);
      if (end !== -1 && end > i + 2) {
        flushPlain();
        const strong = document.createElement("strong");
        strong.textContent = lineText.slice(i + 2, end);
        parent.appendChild(strong);
        i = end + 2;
        continue;
      }
    }

    plainBuf += ch;
    i += 1;
  }

  flushPlain();
}

function renderRichContent(container, rawText, opts) {
  container.textContent = "";
  const text = String(rawText || "");
  if (!text) return;

  const copyLabel = (opts && opts.copyLabel) || "Copy";
  const copiedLabel = (opts && opts.copiedLabel) || "Copied";
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let idx = 0;

  while (idx < lines.length) {
    const line = lines[idx];
    const trimmed = line.trim();

    // Fenced code block: ```lang ... ```
    if (trimmed.indexOf("```") === 0) {
      const lang = trimmed.slice(3).trim();
      const codeLines = [];
      idx += 1;
      while (idx < lines.length && lines[idx].trim().indexOf("```") !== 0) {
        codeLines.push(lines[idx]);
        idx += 1;
      }
      if (idx < lines.length) idx += 1;

      const codeText = codeLines.join("\n");
      const wrap = document.createElement("div");
      wrap.className = "code-block";
      const header = document.createElement("div");
      header.className = "code-block-head";
      const langSpan = document.createElement("span");
      langSpan.className = "code-lang mono";
      langSpan.textContent = lang || "code";
      header.appendChild(langSpan);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "code-copy-btn";
      copyBtn.textContent = copyLabel;
      copyBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        copyTextWithFallback(codeText).then(function () {
          copyBtn.textContent = copiedLabel;
          window.setTimeout(function () {
            if (copyBtn) copyBtn.textContent = copyLabel;
          }, 1400);
        });
      });
      header.appendChild(copyBtn);
      wrap.appendChild(header);

      const pre = document.createElement("pre");
      pre.className = "code-pre mono";
      const codeEl = document.createElement("code");
      renderHighlightedCode(codeEl, codeText, lang);
      pre.appendChild(codeEl);
      wrap.appendChild(pre);
      container.appendChild(wrap);
      continue;
    }

    // Multi-line display math block starting with $$
    if (trimmed.indexOf("$$") === 0) {
      if (trimmed.length > 4 && trimmed.lastIndexOf("$$") === trimmed.length - 2) {
        container.appendChild(renderMathNode(trimmed.slice(2, -2).trim(), true));
        idx += 1;
        continue;
      }
      const mathLines = [];
      const firstPart = trimmed.slice(2).trim();
      if (firstPart) mathLines.push(firstPart);
      idx += 1;
      let closed = false;
      while (idx < lines.length) {
        const curTrim = lines[idx].trim();
        if (curTrim.indexOf("$$") !== -1) {
          const endPos = curTrim.indexOf("$$");
          const before = curTrim.slice(0, endPos).trim();
          if (before) mathLines.push(before);
          idx += 1;
          closed = true;
          break;
        }
        mathLines.push(lines[idx]);
        idx += 1;
      }
      if (closed) {
        container.appendChild(renderMathNode(mathLines.join("\n").trim(), true));
      } else {
        const fallback = document.createElement("code");
        fallback.className = "math-fallback mono";
        fallback.textContent = "$$" + mathLines.join("\n");
        container.appendChild(fallback);
      }
      continue;
    }

    const lineWrap = document.createElement("div");
    lineWrap.className = "rich-line";
    if (!trimmed) {
      lineWrap.className = "rich-line rich-spacer";
    } else {
      appendInlineRich(lineWrap, line, opts);
    }
    container.appendChild(lineWrap);
    idx += 1;
  }
}
