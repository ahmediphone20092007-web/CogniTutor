"""Safe offline export and re-sync of CogniTutor goals into an Obsidian Vault."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
import urllib.parse
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from tracking.config import TrackerPaths, validate_goal_id
from tracking.queries import (
    compute_node_health_metrics,
    is_node_high_weight,
    normalize_node_mental_model,
    normalize_node_misconceptions,
    normalize_node_why,
    normalize_source_refs,
    resolve_node_notes,
    summarize_goal_status,
)
from tracking.storage import (
    atomic_replace_with_retry,
    get_desired_retention,
    get_goal_deadline,
    get_goal_why,
    load_cards,
    load_errors,
    load_mastery,
    load_profile,
    load_roadmap,
)

MANAGED_BY_VALUE = "cognitutor"
PROTECTED_REPO_DIRS = frozenset(
    {".git", "goals", "state", "sources", "scripts", "tests", "docs", "domains", "skills"}
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{idx}" for idx in range(1, 10)),
        *(f"LPT{idx}" for idx in range(1, 10)),
    }
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_FORBIDDEN_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|#^\[\]]+')
_MULTI_SPACE_RE = re.compile(r"\s+")
_STRONG_SPLIT_RE = re.compile(r"[:;(—–]")
_TAG_BAD_CHARS_RE = re.compile(r"[^\w-]+", re.UNICODE)
_MULTI_DASH_RE = re.compile(r"-+")
_FRONTMATTER_LIMIT_BYTES = 4096
_MAX_STEM_UTF8_BYTES = 180
_MAX_FULL_PATH_CHARS = 240
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
_TRAILING_STOPWORDS = frozenset(
    {
        "и", "в", "во", "с", "со", "к", "ко", "о", "об", "у", "на", "по", "из", "от", "до",
        "для", "при", "без", "или", "а", "но", "не", "как", "над", "под", "между", "через",
        "and", "or", "of", "in", "to", "for", "with", "on", "at", "by", "from", "the", "a", "an",
    }
)

_RED_FLAG_LABELS_RU = {
    "wheel_spinning": "пробуксовка",
    "needs_review": "требует повторения",
    "open_errors": "≥ 2 открытых ошибок",
    "high_confidence_error": "уверенная ошибка C=3",
    "card_repeated_lapses": "карточка с 2+ провалами",
    "card_high_lapse_rate": "высокая доля провалов ≥ 35%",
}


@dataclass(frozen=True)
class ExportObsidianResult:
    """Summary returned after exporting or syncing a goal to an Obsidian directory."""

    goal_id: str
    output_dir: Path
    moc_path: Path
    exported_nodes: int
    written_files: int
    removed_stale: int
    graph_config_path: Path
    graph_config_written: bool
    node_files: dict[str, Path]


def default_obsidian_export_dir(
    paths: TrackerPaths,
    goal_id: str,
    *,
    demo_mode: bool = False,
) -> Path:
    """Return the default gitignored export folder inside exports/obsidian/."""
    leaf = "demo" if demo_mode else validate_goal_id(goal_id)
    return (paths.root / "exports" / "obsidian" / leaf).resolve()


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def validate_export_dir(paths: TrackerPaths, out_dir: Path | str) -> Path:
    """Validate target Obsidian Vault directory and forbid overwriting repository internals."""
    if not isinstance(out_dir, (str, Path)):
        raise ValueError(f"Invalid export directory: {out_dir!r}")
    raw = str(out_dir).strip()
    if not raw or "\x00" in raw:
        raise ValueError(f"Invalid export directory: {out_dir!r}")

    resolved = Path(raw).expanduser().resolve()
    if resolved.exists() and not resolved.is_dir():
        raise ValueError(f"Export target exists and is not a directory: {resolved}")

    repo_root = paths.root.resolve()
    if resolved == repo_root:
        raise ValueError("Export directory cannot be the CogniTutor repository root.")
    for name in PROTECTED_REPO_DIRS:
        protected = (repo_root / name).resolve()
        if resolved == protected or _is_within(resolved, protected):
            raise ValueError(
                f"Export directory cannot be inside protected repository directory {name}/: {resolved}"
            )
    return resolved


def _nfc(text: str) -> str:
    """Normalize text to Unicode NFC so Cyrillic й/ё match identically on Windows and macOS."""
    return unicodedata.normalize("NFC", str(text or ""))


def _truncate_utf8_bytes(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    out_chars: list[str] = []
    used = 0
    for ch in text:
        ch_len = len(ch.encode("utf-8"))
        if used + ch_len > max_bytes:
            break
        out_chars.append(ch)
        used += ch_len
    return "".join(out_chars).rstrip(" .")


def build_obsidian_open_uri(target_path: Path) -> str:
    """Build an NFC-normalized, percent-encoded obsidian://open?path=... URI."""
    resolved = target_path.expanduser().resolve()
    clean_posix = _nfc(resolved.as_posix()).rstrip("/") or "/"
    encoded = urllib.parse.quote(clean_posix, safe="", encoding="utf-8")
    return f"obsidian://open?path={encoded}"


def _convert_math_delimiters_outside_code(segment: str) -> str:
    """Convert unescaped \\(...\\) -> $...$ and \\[...\\] -> $$...$$ while preserving inline code."""
    out: list[str] = []
    i = 0
    length = len(segment)
    while i < length:
        ch = segment[i]
        # Preserve inline code spans of any backtick run length verbatim.
        if ch == "`":
            tick_end = i
            while tick_end < length and segment[tick_end] == "`":
                tick_end += 1
            tick_run = segment[i:tick_end]
            close_pos = segment.find(tick_run, tick_end)
            while close_pos != -1:
                after_close = close_pos + len(tick_run)
                if after_close < length and segment[after_close] == "`":
                    # Skip longer backtick runs rather than closing early.
                    while after_close < length and segment[after_close] == "`":
                        after_close += 1
                    close_pos = segment.find(tick_run, after_close)
                    continue
                out.append(segment[i:after_close])
                i = after_close
                break
            else:
                out.append(tick_run)
                i = tick_end
            continue

        if ch == "\\" and i + 1 < length and segment[i + 1] in ("(", "["):
            # Skip escaped literal backslashes like \\( or \\[.
            bs_count = 0
            j = i - 1
            while j >= 0 and segment[j] == "\\":
                bs_count += 1
                j -= 1
            if bs_count % 2 == 1:
                out.append(segment[i : i + 2])
                i += 2
                continue

            opener = segment[i + 1]
            closer = "\\)" if opener == "(" else "\\]"
            search_pos = i + 2
            end_pos = -1
            while search_pos < length:
                candidate = segment.find(closer, search_pos)
                if candidate == -1:
                    break
                inner_bs = 0
                k = candidate - 1
                while k >= i + 2 and segment[k] == "\\":
                    inner_bs += 1
                    k -= 1
                if inner_bs % 2 == 0:
                    end_pos = candidate
                    break
                search_pos = candidate + 2

            if end_pos != -1:
                inner = segment[i + 2 : end_pos].strip()
                if opener == "(":
                    if inner:
                        out.append(f"${inner}$")
                    else:
                        out.append(segment[i : end_pos + 2])
                else:
                    if not inner:
                        out.append(segment[i : end_pos + 2])
                    elif "\n" in inner:
                        out.append(f"$$\n{inner}\n$$")
                    else:
                        out.append(f"$${inner}$$")
                i = end_pos + 2
                continue

        out.append(ch)
        i += 1
    return "".join(out)


def normalize_math_for_obsidian(text: str) -> str:
    """Normalize LaTeX \\(...\\)/\\[...\\] delimiters to $...$/$$...$$ outside code blocks."""
    raw = str(text or "").replace("\r\n", "\n")
    if "\\(" not in raw and "\\[" not in raw:
        return raw

    lines = raw.split("\n")
    result_chunks: list[str] = []
    prose_buf: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    def _flush_prose() -> None:
        if prose_buf:
            result_chunks.append(_convert_math_delimiters_outside_code("\n".join(prose_buf)))
            prose_buf.clear()

    for line in lines:
        if in_fence:
            result_chunks.append(line)
            close_match = re.match(r"^[ ]{0,3}(" + re.escape(fence_char) + r"{" + str(fence_len) + r",})[ \t]*$", line)
            if close_match is not None:
                in_fence = False
                fence_char = ""
                fence_len = 0
            continue

        open_match = _FENCE_OPEN_RE.match(line)
        if open_match is not None:
            marker = open_match.group(1)
            # Backtick info strings cannot contain backticks in CommonMark fenced blocks.
            rest = line[open_match.end() :]
            if marker[0] != "`" or "`" not in rest:
                _flush_prose()
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                result_chunks.append(line)
                continue

        prose_buf.append(line)

    _flush_prose()
    return "\n".join(result_chunks)


def sanitize_obsidian_filename(title: str, fallback_id: str, *, max_length: int = 80) -> str:
    """Produce a safe NFC cross-platform filename stem compatible with Obsidian WikiLinks."""
    def _clean(value: str) -> str:
        text = _CONTROL_CHARS_RE.sub(" ", _nfc(value))
        text = _FORBIDDEN_FILENAME_CHARS_RE.sub(" ", text)
        text = _MULTI_SPACE_RE.sub(" ", text).strip(" .")
        if max_length > 0 and len(text) > max_length:
            text = text[:max_length].rstrip(" .")
        text = _truncate_utf8_bytes(text, _MAX_STEM_UTF8_BYTES)
        return text

    stem = _clean(title)
    if not stem:
        stem = _clean(fallback_id)
    if not stem:
        stem = "topic"

    head = stem.split(".", 1)[0].upper()
    if head in _WINDOWS_RESERVED_NAMES:
        suffix = "_topic"
        base = stem[: max(1, max_length - len(suffix))].rstrip(" .")
        stem = f"{base}{suffix}"
    return _nfc(stem)


def make_short_obsidian_filename(title: str, fallback_id: str, *, max_length: int = 32) -> str:
    """Shorten long topic titles to readable NFC Obsidian filenames at delimiter/word boundaries."""
    text = _CONTROL_CHARS_RE.sub(" ", _nfc(title))
    text = _MULTI_SPACE_RE.sub(" ", text).strip()
    if len(text) > max_length:
        match = _STRONG_SPLIT_RE.search(text)
        if match and match.start() >= 8:
            text = text[: match.start()].rstrip(" ,.;:-")
        if len(text) > max_length and "," in text:
            before_comma = text.split(",", 1)[0].rstrip(" ,.;:-")
            if 10 <= len(before_comma) <= max_length:
                text = before_comma
        if len(text) > max_length:
            words = text.split(" ")
            kept: list[str] = []
            cur_len = 0
            for word in words:
                add_len = len(word) + (1 if kept else 0)
                if cur_len + add_len > max_length:
                    break
                kept.append(word)
                cur_len += add_len
            text = " ".join(kept) if kept else text[:max_length]

    text = text.rstrip(" ,.;:-")
    words = text.split(" ")
    while len(words) > 1 and words[-1].rstrip(",.;:-").lower() in _TRAILING_STOPWORDS:
        words.pop()
    text = " ".join(words).rstrip(" ,.;:-")
    return sanitize_obsidian_filename(text, fallback_id, max_length=max_length)


def _format_yaml_list(key: str, items: list[str]) -> list[str]:
    if not items:
        return [f"{key}: []"]
    return [f"{key}:", *(f"  - {_yaml_quote(item)}" for item in items)]


def _collect_roadmap_edges_by_target(roadmap: dict[str, Any]) -> dict[str, list[str]]:
    edges_by_target: dict[str, list[str]] = {}
    raw_edges = roadmap.get("edges")
    if not isinstance(raw_edges, list):
        return edges_by_target
    for edge in raw_edges:
        if not isinstance(edge, dict):
            continue
        src = edge.get("from")
        if not isinstance(src, str) or not src.strip():
            src = edge.get("source")
        dst = edge.get("to")
        if not isinstance(dst, str) or not dst.strip():
            dst = edge.get("target")
        if isinstance(src, str) and src.strip() and isinstance(dst, str) and dst.strip():
            edges_by_target.setdefault(dst.strip(), []).append(src.strip())
    return edges_by_target


def _extract_node_dependencies(
    node: dict[str, Any],
    edges_by_target: dict[str, list[str]],
) -> list[str]:
    node_id = str(node.get("id", ""))
    collected: list[str] = []
    seen: set[str] = set()

    def _add(dep_id: object) -> None:
        if not isinstance(dep_id, str):
            return
        clean = dep_id.strip()
        if not clean or clean == node_id or clean in seen:
            return
        seen.add(clean)
        collected.append(clean)

    for key in ("prerequisites", "prereqs", "requires", "depends_on"):
        raw = node.get(key)
        if isinstance(raw, list):
            for item in raw:
                _add(item)
        elif isinstance(raw, str):
            _add(raw)

    _add(node.get("parent"))
    for src in edges_by_target.get(node_id, []):
        _add(src)
    return collected


def _extract_node_module(node: dict[str, Any]) -> str | None:
    for key in ("module", "section", "group", "cluster"):
        raw = node.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _yaml_quote(value: str) -> str:
    return json.dumps(_nfc(value), ensure_ascii=False)


def _sanitize_obsidian_tag_segment(raw: str) -> str:
    cleaned = _TAG_BAD_CHARS_RE.sub("-", _nfc(raw).strip().lower())
    cleaned = _MULTI_DASH_RE.sub("-", cleaned).strip("-")
    return cleaned or "general"


def _clean_wikilink_alias(text: str) -> str:
    cleaned = _CONTROL_CHARS_RE.sub(" ", _nfc(text))
    cleaned = cleaned.replace("|", "/").replace("[", "(").replace("]", ")")
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def _parse_yaml_scalar(raw_value: str) -> str:
    value = raw_value.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, str) else str(decoded)
        except json.JSONDecodeError:
            return value[1:-1]
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def _read_managed_frontmatter(md_path: Path) -> tuple[bool, str | None, str | None]:
    """Return (is_managed, goal_id, cognitutor_id) for CogniTutor-managed Markdown files."""
    try:
        with md_path.open("rb") as handle:
            chunk = handle.read(_FRONTMATTER_LIMIT_BYTES)
        text = chunk.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return (False, None, None)

    normalized = _nfc(text).replace("\r\n", "\n").lstrip("\ufeff")
    if not normalized.startswith("---\n"):
        return (False, None, None)
    lines = normalized.split("\n")
    managed = False
    goal_id: str | None = None
    node_id: str | None = None
    closed = False
    for line in lines[1:]:
        stripped = line.strip()
        if stripped == "---":
            closed = True
            break
        if ":" not in line or line.startswith((" ", "\t", "-")):
            continue
        key, raw_val = line.split(":", 1)
        clean_key = key.strip()
        if clean_key == "managed_by":
            managed = _parse_yaml_scalar(raw_val) == MANAGED_BY_VALUE
        elif clean_key == "goal_id":
            parsed_goal = _parse_yaml_scalar(raw_val).strip()
            goal_id = parsed_goal or None
        elif clean_key == "cognitutor_id":
            parsed_node = _parse_yaml_scalar(raw_val).strip()
            node_id = parsed_node or None
    if not closed or not managed:
        return (False, None, None)
    return (True, goal_id, node_id)


def _ensure_safe_output_path(path: Path, base_dir: Path) -> Path:
    base_resolved = base_dir.resolve()
    if path.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink inside export directory: {path}")
    parent_resolved = path.parent.resolve()
    if not _is_within(parent_resolved, base_resolved):
        raise ValueError(f"Export path escapes output directory: {path}")
    target_resolved = parent_resolved / path.name
    if not _is_within(target_resolved, base_resolved):
        raise ValueError(f"Export path escapes output directory: {path}")
    return target_resolved


def _write_text_atomic(path: Path, content: str, base_dir: Path) -> None:
    safe_target = _ensure_safe_output_path(path, base_dir)
    if safe_target.parent.is_symlink():
        raise ValueError(f"Refusing to write inside symlinked directory: {safe_target.parent}")
    safe_target.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=safe_target.parent,
            prefix=f".{safe_target.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(content)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        atomic_replace_with_retry(temp_path, safe_target)
    except OSError as exc:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise OSError(f"Failed to write export file {safe_target}: {exc}") from exc


def build_obsidian_graph_config() -> dict[str, Any]:
    """Return a clean Obsidian .obsidian/graph.json configuration with integer RGB color groups."""
    return {
        "_managed_by": MANAGED_BY_VALUE,
        "collapse-filter": True,
        "search": "-file:_MOC",
        "showTags": False,
        "showAttachments": False,
        "hideUnresolved": False,
        "showOrphans": True,
        "collapse-color-groups": False,
        "colorGroups": [
            {"query": "tag:#flag/red", "color": {"a": 1, "rgb": 15684432}},
            {"query": "tag:#status/needs_review", "color": {"a": 1, "rgb": 15684432}},
            {"query": "tag:#status/mastered", "color": {"a": 1, "rgb": 1091314}},
            {"query": "tag:#status/in_progress", "color": {"a": 1, "rgb": 16098851}},
            {"query": "tag:#status/provisional", "color": {"a": 1, "rgb": 6333946}},
            {"query": "tag:#priority/high", "color": {"a": 1, "rgb": 8947967}},
            {"query": "tag:#status/available", "color": {"a": 1, "rgb": 9807270}},
        ],
        "collapse-display": False,
        "showArrow": True,
        "textFadeMultiplier": 0,
        "nodeSizeMultiplier": 1,
        "lineSizeMultiplier": 0.8,
        "collapse-forces": True,
        "centerStrength": 0.35,
        "repelStrength": 14,
        "linkStrength": 0.9,
        "linkDistance": 190,
        "scale": 1,
        "close": False,
    }


def _should_update_graph_config(graph_config_path: Path, *, with_graph_config: bool) -> bool:
    if graph_config_path.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink graph config: {graph_config_path}")
    if with_graph_config or not graph_config_path.exists():
        return True
    try:
        data = json.loads(graph_config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    # Never overwrite a foreign .obsidian/graph.json unless explicitly requested with --with-graph-config.
    return isinstance(data, dict) and data.get("_managed_by") == MANAGED_BY_VALUE


def _can_write_managed_path(candidate: Path, goal_id: str) -> bool:
    if candidate.is_symlink():
        return False
    if not candidate.exists():
        return True
    if not candidate.is_file():
        return False
    is_managed, existing_goal_id, _existing_node_id = _read_managed_frontmatter(candidate)
    return is_managed and existing_goal_id == goal_id


def _assign_unique_stem(
    base_title: str,
    fallback_id: str,
    out_dir: Path,
    goal_id: str,
    used_casefold: set[str],
    *,
    max_base_len: int = 32,
) -> str:
    # Keep full path well under Windows MAX_PATH even for deep export directories.
    dir_len = len(str(out_dir.resolve()))
    available = _MAX_FULL_PATH_CHARS - dir_len - 4  # separator + ".md"
    effective_base_len = max(8, min(max_base_len, available)) if available > 8 else 8
    effective_alt_len = max(12, min(48, available)) if available > 12 else effective_base_len

    base = make_short_obsidian_filename(base_title, fallback_id, max_length=effective_base_len)
    safe_id = sanitize_obsidian_filename(fallback_id, "node", max_length=24)

    candidate = base
    if _nfc(candidate).casefold() in used_casefold or not _can_write_managed_path(
        out_dir / f"{candidate}.md", goal_id
    ):
        candidate = sanitize_obsidian_filename(f"{base} ({safe_id})", safe_id, max_length=effective_alt_len)
    counter = 2
    while _nfc(candidate).casefold() in used_casefold or not _can_write_managed_path(
        out_dir / f"{candidate}.md", goal_id
    ):
        candidate = sanitize_obsidian_filename(
            f"{base} ({safe_id}_{counter})",
            f"{safe_id}_{counter}",
            max_length=effective_alt_len,
        )
        counter += 1

    used_casefold.add(_nfc(candidate).casefold())
    return _nfc(candidate)


def _assign_node_stems(
    nodes: list[dict[str, Any]],
    out_dir: Path,
    goal_id: str,
    reserved_casefold: set[str],
) -> dict[str, str]:
    used: set[str] = set(reserved_casefold)
    stems: dict[str, str] = {}
    for node in nodes:
        node_id = str(node["id"])
        title = str(node.get("title", "") or node_id)
        stems[node_id] = _assign_unique_stem(title, node_id, out_dir, goal_id, used)
    return stems


def _prefix_callout_lines(text: str) -> list[str]:
    raw_lines = str(text or "").replace("\r\n", "\n").split("\n")
    return [f"> {line}" if line else ">" for line in raw_lines]


def _render_module_markdown(
    *,
    goal_id: str,
    domain: str,
    module_name: str,
    member_nodes: list[dict[str, Any]],
    node_stems: dict[str, str],
) -> str:
    domain_tag = _sanitize_obsidian_tag_segment(domain)
    module_tag = _sanitize_obsidian_tag_segment(module_name)
    tags = [MANAGED_BY_VALUE, f"domain/{domain_tag}", f"module/{module_tag}"]
    lines: list[str] = [
        "---",
        f"managed_by: {MANAGED_BY_VALUE}",
        'cognitutor_role: "module"',
        f"goal_id: {_yaml_quote(goal_id)}",
        *_format_yaml_list("aliases", [module_name]),
        *_format_yaml_list("tags", tags),
        "---",
        "",
        f"# Раздел: {module_name}",
        "",
        "## Темы раздела",
        "",
    ]
    for node in member_nodes:
        nid = str(node["id"])
        alias = _clean_wikilink_alias(str(node.get("title", nid)))
        lines.append(f"- [[{node_stems[nid]}|{alias}]]")
    return "\n".join(lines).rstrip() + "\n"


def _render_node_markdown(
    *,
    goal_id: str,
    domain: str,
    node: dict[str, Any],
    node_state: dict[str, Any],
    health: dict[str, Any],
    node_cards: list[dict[str, Any]],
    node_stems: dict[str, str],
    node_titles: dict[str, str],
    deps: list[str],
    module_name: str | None = None,
    module_hub: tuple[str, str] | None = None,
) -> str:
    node_id = _nfc(str(node["id"]))
    title = _nfc(str(node.get("title", "") or node_id))
    status = str(node_state.get("status", "locked"))
    tier = int(node.get("tier", 0))
    bkt_pct = round(float(node_state.get("bkt_p_mastery", 0.0)) * 100)
    high_weight = is_node_high_weight(node)
    red_flag = bool(health.get("red_flag", False))
    why = normalize_node_why(node)
    notes = resolve_node_notes(node, node_state)
    mental_model = normalize_node_mental_model(node_state, node_id)
    misconceptions = normalize_node_misconceptions(node_state, node_id)
    source_refs = normalize_source_refs(node)
    clean_module = _nfc(module_name) if module_name else None

    domain_tag = _sanitize_obsidian_tag_segment(domain)
    status_tag = _sanitize_obsidian_tag_segment(status)
    tags = [MANAGED_BY_VALUE, f"domain/{domain_tag}", f"status/{status_tag}"]
    if high_weight:
        tags.append("priority/high")
    if red_flag:
        tags.append("flag/red")
    if module_name:
        tags.append(f"module/{_sanitize_obsidian_tag_segment(module_name)}")

    lines: list[str] = [
        "---",
        f"managed_by: {MANAGED_BY_VALUE}",
        f"cognitutor_id: {_yaml_quote(node_id)}",
        f"goal_id: {_yaml_quote(goal_id)}",
        f"status: {_yaml_quote(status)}",
        f"high_weight: {'true' if high_weight else 'false'}",
        f"red_flag: {'true' if red_flag else 'false'}",
        *_format_yaml_list("aliases", [title]),
        *_format_yaml_list("tags", tags),
        "---",
        "",
        f"# {title}",
        "",
    ]

    meta_parts = [f"Уровень: `{tier}`", f"Статус: `{status}`", f"BKT: `{bkt_pct}%`"]
    if high_weight:
        meta_parts.append("Приоритет: `высокий`")
    if clean_module:
        meta_parts.append(f"Раздел: `{clean_module}`")
    if red_flag:
        reasons = [
            _RED_FLAG_LABELS_RU.get(reason, reason)
            for reason in health.get("red_flag_reasons", [])
        ]
        reason_suffix = f" ({', '.join(reasons)})" if reasons else ""
        meta_parts.append(f"🚩 Красный флаг{reason_suffix}")
    lines.append(" · ".join(meta_parts))
    lines.append("")

    if why:
        lines.extend(["## Зачем это нужно", "", normalize_math_for_obsidian(_nfc(why)), ""])

    valid_prereqs = [pid for pid in deps if pid in node_stems]
    lines.extend(["## База (пререквизиты)", ""])
    if valid_prereqs:
        # One-way links keep Obsidian's directed graph clean; reverse links live in Backlinks.
        for pid in valid_prereqs:
            alias = _clean_wikilink_alias(node_titles.get(pid, pid))
            lines.append(f"- [[{node_stems[pid]}|{alias}]]")
    elif module_hub is not None:
        hub_stem, hub_label = module_hub
        lines.append(f"- [[{hub_stem}|{_clean_wikilink_alias(hub_label)}]]")
    else:
        lines.append("_Базовых пререквизитов нет._")
    lines.append("")

    if notes.strip():
        lines.extend(["## Мои заметки", "", normalize_math_for_obsidian(_nfc(notes.rstrip())), ""])

    if mental_model:
        lines.extend(
            [
                "## Ментальная модель",
                "",
                *(f"- {normalize_math_for_obsidian(_nfc(item))}" for item in mental_model),
                "",
            ]
        )

    if misconceptions:
        lines.extend(
            [
                "## Выявленные ловушки и заблуждения",
                "",
                *(f"- {normalize_math_for_obsidian(_nfc(item))}" for item in misconceptions),
                "",
            ]
        )

    if source_refs:
        lines.extend(["## Источники", ""])
        for ref in source_refs:
            label = _nfc(ref["label"] or ref["file"])
            page = ref["page"]
            page_suffix = f", стр. {page}" if page is not None else ""
            lines.append(f"- {label} — `{ref['file']}`{page_suffix}")
        lines.append("")

    if node_cards:
        lines.extend(["## Карточки FSRS", ""])
        for card in node_cards:
            front = normalize_math_for_obsidian(_nfc(card.get("front", "")).strip())
            back = normalize_math_for_obsidian(_nfc(card.get("back", "")).strip())
            flagged = bool(card.get("flagged_for_review", False))
            first_line = front.replace("\r\n", "\n").split("\n", 1)[0].strip()
            if len(first_line) > 84:
                first_line = first_line[:81].rstrip() + "..."
            flag_prefix = "[F] " if flagged else ""
            heading = f"{flag_prefix}{first_line or card.get('id', 'card')}"
            lines.append(f"> [!question]- {heading}")
            if "\n" in front:
                lines.extend(_prefix_callout_lines(front))
                lines.append(">")
            lines.append("> **Ответ:**")
            lines.extend(_prefix_callout_lines(back))
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _render_moc_markdown(
    *,
    goal_id: str,
    title: str,
    domain: str,
    deadline: str | None,
    desired_retention: float,
    goal_why: str | None,
    status_counts: dict[str, int],
    nodes: list[dict[str, Any]],
    health_by_node: dict[str, dict[str, Any]],
    node_stems: dict[str, str],
    mastery_nodes: dict[str, Any],
) -> str:
    domain_tag = _sanitize_obsidian_tag_segment(domain)
    tags = [MANAGED_BY_VALUE, "moc", f"domain/{domain_tag}"]
    lines: list[str] = [
        "---",
        f"managed_by: {MANAGED_BY_VALUE}",
        'cognitutor_role: "moc"',
        f"goal_id: {_yaml_quote(goal_id)}",
        *_format_yaml_list("tags", tags),
        "---",
        "",
        f"# {title} — MOC",
        "",
    ]

    summary_parts = [
        f"Домен: `{domain}`",
        f"Всего тем: `{status_counts.get('total', len(nodes))}`",
        f"Закрыто: `{status_counts.get('mastered', 0)}`",
        f"В работе: `{status_counts.get('in_progress', 0)}`",
        f"Удержание FSRS: `{desired_retention:.2f}`",
    ]
    if deadline:
        summary_parts.append(f"Дедлайн: `{deadline}`")
    lines.append(" · ".join(summary_parts))
    lines.append("")

    if goal_why:
        lines.extend([normalize_math_for_obsidian(_nfc(goal_why)), ""])

    high_weight_nodes = [node for node in nodes if is_node_high_weight(node)]
    red_flag_nodes = [
        node for node in nodes if bool(health_by_node.get(str(node["id"]), {}).get("red_flag", False))
    ]

    lines.extend(["## Высокий вес", ""])
    if high_weight_nodes:
        for node in high_weight_nodes:
            nid = str(node["id"])
            alias = _clean_wikilink_alias(str(node.get("title", nid)))
            st = str(mastery_nodes.get(nid, {}).get("status", "locked"))
            lines.append(f"- [[{node_stems[nid]}|{alias}]] (`{st}`)")
    else:
        lines.append("_Нет тем с высоким весом._")
    lines.append("")

    lines.extend(["## Красный флаг", ""])
    if red_flag_nodes:
        for node in red_flag_nodes:
            nid = str(node["id"])
            alias = _clean_wikilink_alias(str(node.get("title", nid)))
            reasons = [
                _RED_FLAG_LABELS_RU.get(reason, reason)
                for reason in health_by_node.get(nid, {}).get("red_flag_reasons", [])
            ]
            suffix = f" — {', '.join(reasons)}" if reasons else ""
            lines.append(f"- [[{node_stems[nid]}|{alias}]]{suffix}")
    else:
        lines.append("_Проблемных тем сейчас нет._")
    lines.append("")

    lines.extend(["## Все темы", ""])
    tiers: dict[int, list[dict[str, Any]]] = {}
    for node in nodes:
        tiers.setdefault(int(node.get("tier", 0)), []).append(node)
    for tier_num in sorted(tiers):
        lines.append(f"### Tier {tier_num}")
        for node in sorted(tiers[tier_num], key=lambda item: str(item["id"])):
            nid = str(node["id"])
            alias = _clean_wikilink_alias(str(node.get("title", nid)))
            st = str(mastery_nodes.get(nid, {}).get("status", "locked"))
            marker = " 🚩" if bool(health_by_node.get(nid, {}).get("red_flag", False)) else ""
            lines.append(f"- [[{node_stems[nid]}|{alias}]] (`{st}`){marker}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def export_goal_data_to_obsidian(
    *,
    goal_id: str,
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    errors_data: dict[str, Any],
    profile: dict[str, Any],
    out_dir: Path | str,
    today: date,
    paths: TrackerPaths | None = None,
    with_graph_config: bool = False,
) -> ExportObsidianResult:
    """Export an in-memory goal snapshot into Obsidian Markdown notes with safe sync."""
    clean_goal_id = validate_goal_id(goal_id)
    if paths is not None:
        resolved_out = validate_export_dir(paths, out_dir)
    else:
        if not isinstance(out_dir, (str, Path)):
            raise ValueError(f"Invalid export directory: {out_dir!r}")
        raw_out = str(out_dir).strip()
        if not raw_out or "\x00" in raw_out:
            raise ValueError(f"Invalid export directory: {out_dir!r}")
        resolved_out = Path(raw_out).expanduser().resolve()
        if resolved_out.exists() and not resolved_out.is_dir():
            raise ValueError(f"Export target exists and is not a directory: {resolved_out}")

    resolved_out.mkdir(parents=True, exist_ok=True)

    moc_stem = f"_MOC_{clean_goal_id}"
    moc_path = resolved_out / f"{moc_stem}.md"
    if not _can_write_managed_path(moc_path, clean_goal_id):
        raise ValueError(
            f"Refusing to overwrite unmanaged file colliding with MOC index: {moc_path}"
        )

    nodes = list(roadmap.get("nodes", []))
    mastery_nodes = mastery["nodes"]
    domain = str(roadmap.get("domain", "universal"))
    goal_title = _nfc(str(roadmap.get("title", clean_goal_id)))
    deadline = get_goal_deadline(profile, clean_goal_id)
    desired_retention = get_desired_retention(profile, clean_goal_id)
    goal_why = get_goal_why(profile, clean_goal_id)
    status_counts = summarize_goal_status(mastery)
    health_by_node = compute_node_health_metrics(roadmap, mastery, cards_data, errors_data, today)

    # Pre-scan existing CogniTutor files by cognitutor_id so renames clean up old files cleanly.
    existing_by_node_id: dict[str, list[Path]] = {}
    for entry in resolved_out.glob("*.md"):
        if entry.is_symlink() or not entry.is_file():
            continue
        is_managed, existing_goal_id, existing_node_id = _read_managed_frontmatter(entry)
        if is_managed and existing_goal_id == clean_goal_id and existing_node_id:
            existing_by_node_id.setdefault(_nfc(existing_node_id), []).append(entry)

    cards_by_node: dict[str, list[dict[str, Any]]] = {}
    for card in cards_data.get("cards", []):
        card_node = card.get("node_id")
        if isinstance(card_node, str):
            cards_by_node.setdefault(card_node, []).append(card)

    edges_by_target = _collect_roadmap_edges_by_target(roadmap)
    node_titles = {str(n["id"]): _nfc(str(n.get("title", n["id"]))) for n in nodes}
    node_deps = {str(n["id"]): _extract_node_dependencies(n, edges_by_target) for n in nodes}
    node_modules = {str(n["id"]): _extract_node_module(n) for n in nodes}

    used_stems: set[str] = {_nfc(moc_stem).casefold()}
    node_stems: dict[str, str] = {}
    for node in nodes:
        nid = str(node["id"])
        node_stems[nid] = _assign_unique_stem(node_titles[nid], nid, resolved_out, clean_goal_id, used_stems)

    # Group unlinked nodes that share a module into a compact hub note so flat roadmaps cluster naturally.
    unlinked_by_module: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    for node in nodes:
        nid = str(node["id"])
        mod_name = node_modules.get(nid)
        valid_deps = [pid for pid in node_deps[nid] if pid in node_stems]
        if mod_name and not valid_deps:
            key = mod_name.casefold()
            if key not in unlinked_by_module:
                unlinked_by_module[key] = (mod_name, [])
            unlinked_by_module[key][1].append(node)

    module_hubs: dict[str, tuple[str, str]] = {}
    module_hub_entries: list[tuple[str, str, list[dict[str, Any]]]] = []
    for mod_key in sorted(unlinked_by_module):
        mod_name, member_nodes = unlinked_by_module[mod_key]
        if len(member_nodes) < 2:
            continue
        hub_stem = _assign_unique_stem(
            f"Раздел — {mod_name}",
            f"module_{_sanitize_obsidian_tag_segment(mod_name)}",
            resolved_out,
            clean_goal_id,
            used_stems,
            max_base_len=36,
        )
        module_hubs[mod_key] = (hub_stem, mod_name)
        module_hub_entries.append((hub_stem, mod_name, member_nodes))

    written_names_casefold: set[str] = set()
    node_files: dict[str, Path] = {}
    written_files = 0

    for node in nodes:
        nid = str(node["id"])
        filename = f"{node_stems[nid]}.md"
        target = resolved_out / filename
        mod_name = node_modules.get(nid)
        hub_info = module_hubs.get(mod_name.casefold()) if mod_name else None
        content = _render_node_markdown(
            goal_id=clean_goal_id,
            domain=domain,
            node=node,
            node_state=mastery_nodes.get(nid, {}),
            health=health_by_node.get(nid, {}),
            node_cards=cards_by_node.get(nid, []),
            node_stems=node_stems,
            node_titles=node_titles,
            deps=node_deps[nid],
            module_name=mod_name,
            module_hub=hub_info,
        )
        _write_text_atomic(target, content, resolved_out)
        written_names_casefold.add(_nfc(filename).casefold())
        node_files[nid] = target
        written_files += 1

    for hub_stem, mod_name, member_nodes in module_hub_entries:
        hub_filename = f"{hub_stem}.md"
        hub_target = resolved_out / hub_filename
        hub_content = _render_module_markdown(
            goal_id=clean_goal_id,
            domain=domain,
            module_name=mod_name,
            member_nodes=member_nodes,
            node_stems=node_stems,
        )
        _write_text_atomic(hub_target, hub_content, resolved_out)
        written_names_casefold.add(_nfc(hub_filename).casefold())
        written_files += 1

    moc_content = _render_moc_markdown(
        goal_id=clean_goal_id,
        title=goal_title,
        domain=domain,
        deadline=deadline,
        desired_retention=desired_retention,
        goal_why=goal_why,
        status_counts=status_counts,
        nodes=nodes,
        health_by_node=health_by_node,
        node_stems=node_stems,
        mastery_nodes=mastery_nodes,
    )
    _write_text_atomic(moc_path, moc_content, resolved_out)
    written_names_casefold.add(_nfc(moc_path.name).casefold())
    written_files += 1

    # Remove renamed old files by cognitutor_id and any remaining stale files for this exact goal_id.
    removed_paths_casefold: set[str] = set()
    removed_stale = 0
    for node in nodes:
        nid_key = _nfc(str(node["id"]))
        for old_entry in existing_by_node_id.get(nid_key, []):
            old_key = _nfc(old_entry.name).casefold()
            if old_key in written_names_casefold or old_key in removed_paths_casefold:
                continue
            if old_entry.exists() and not old_entry.is_symlink() and old_entry.is_file():
                old_entry.unlink()
                removed_paths_casefold.add(old_key)
                removed_stale += 1

    for entry in resolved_out.glob("*.md"):
        if entry.is_symlink() or not entry.is_file():
            continue
        entry_key = _nfc(entry.name).casefold()
        if entry_key in written_names_casefold or entry_key in removed_paths_casefold:
            continue
        is_managed, existing_goal_id, _existing_node_id = _read_managed_frontmatter(entry)
        if is_managed and existing_goal_id == clean_goal_id:
            entry.unlink()
            removed_paths_casefold.add(entry_key)
            removed_stale += 1

    obsidian_dir = resolved_out / ".obsidian"
    if obsidian_dir.is_symlink():
        raise ValueError(f"Refusing to write inside symlinked .obsidian directory: {obsidian_dir}")
    graph_config_path = obsidian_dir / "graph.json"
    graph_config_written = False
    if _should_update_graph_config(graph_config_path, with_graph_config=with_graph_config):
        obsidian_dir.mkdir(parents=True, exist_ok=True)
        graph_json = f"{json.dumps(build_obsidian_graph_config(), indent=2, ensure_ascii=False)}\n"
        _write_text_atomic(graph_config_path, graph_json, resolved_out)
        graph_config_written = True

    return ExportObsidianResult(
        goal_id=clean_goal_id,
        output_dir=resolved_out,
        moc_path=moc_path,
        exported_nodes=len(nodes),
        written_files=written_files,
        removed_stale=removed_stale,
        graph_config_path=graph_config_path,
        graph_config_written=graph_config_written,
        node_files=node_files,
    )


def export_goal_to_obsidian(
    paths: TrackerPaths,
    goal_id: str,
    *,
    out_dir: Path | str | None = None,
    today: date | None = None,
    with_graph_config: bool = False,
) -> ExportObsidianResult:
    """Load workspace files for goal_id and export them to an Obsidian directory."""
    clean_goal_id = validate_goal_id(goal_id)
    effective_today = today if today is not None else date.today()
    target_dir = (
        validate_export_dir(paths, out_dir)
        if out_dir is not None
        else default_obsidian_export_dir(paths, clean_goal_id)
    )
    profile = load_profile(paths)
    roadmap = load_roadmap(paths, clean_goal_id)
    mastery = load_mastery(paths, clean_goal_id)
    cards_data = load_cards(paths, clean_goal_id) if paths.cards_path(clean_goal_id).is_file() else {"cards": []}
    errors_data = load_errors(paths, clean_goal_id) if paths.errors_path(clean_goal_id).is_file() else {"errors": []}

    return export_goal_data_to_obsidian(
        goal_id=clean_goal_id,
        roadmap=roadmap,
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        profile=profile,
        out_dir=target_dir,
        today=effective_today,
        paths=paths,
        with_graph_config=with_graph_config,
    )
