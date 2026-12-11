"""A small, dependency-free parser for the YAML subset used in SKILL.md.

Supported (and tested):
  * ``key: value`` scalars (strings, quoted strings, ints, floats, bools, null)
  * inline lists: ``tags: [python, review]``
  * block lists: ``tags:`` followed by indented ``- item`` lines
  * one level of nested mapping: ``metadata:`` followed by indented pairs
  * literal (``|``) and folded (``>``) block scalars
  * comments (``# ...`` on their own line) and blank lines

Not supported, by design: anchors, tags, multi-document files, and other
full-YAML features. Those raise :class:`FrontmatterError` with a line number
rather than being silently misread. SKILL.md frontmatter in the wild is
almost always inside the subset above; if yours is not, skillferry will say
so plainly instead of guessing.
"""

from __future__ import annotations

import re
from typing import Any

_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+):(?:\s+(.*))?$")


class FrontmatterError(ValueError):
    pass


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Return (frontmatter dict, body). No frontmatter -> ({}, text)."""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines(keepends=True)
    if lines[0].strip() != "---":
        return {}, text
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            block = "".join(lines[1:i])
            body = "".join(lines[i + 1 :])
            return parse_yaml_subset(block), body
    raise FrontmatterError("frontmatter starts with '---' but never closes")


def _scalar(raw: str) -> Any:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        inner = raw[1:-1]
        if raw[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        else:
            inner = inner.replace("''", "'")
        return inner
    low = raw.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~", ""):
        return None
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [_scalar(p) for p in _split_inline(inner)]
    if raw.startswith("{"):
        raise FrontmatterError(f"inline mappings are not supported: {raw!r}")
    if raw[:1] in ("&", "*", "!"):
        raise FrontmatterError(f"YAML anchors/tags are not supported: {raw!r}")
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return raw


def _split_inline(inner: str) -> list[str]:
    parts, cur, quote = [], [], None
    for ch in inner:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch == ",":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def parse_yaml_subset(block: str) -> dict[str, Any]:
    lines = block.splitlines()
    result: dict[str, Any] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        lineno = i + 2  # +1 for '---', +1 for 1-based
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[:1] in (" ", "\t"):
            raise FrontmatterError(f"line {lineno}: unexpected indentation: {line!r}")
        m = _KEY_RE.match(line)
        if not m:
            raise FrontmatterError(f"line {lineno}: cannot parse {line!r}")
        key, value = m.group(1), (m.group(2) or "").strip()
        if key in result:
            raise FrontmatterError(f"line {lineno}: duplicate key {key!r}")
        i += 1
        if value in ("|", ">", "|-", ">-", "|+", ">+"):
            collected = []
            while i < len(lines) and (lines[i][:1] in (" ", "\t") or not lines[i].strip()):
                collected.append(lines[i].strip())
                i += 1
            while collected and not collected[-1]:
                collected.pop()
            result[key] = (
                " ".join(c for c in collected if c)
                if value.startswith(">")
                else "\n".join(collected)
            )
        elif value:
            # Strip a trailing comment on unquoted scalars.
            if value[0] not in "\"'" and " #" in value:
                value = value.split(" #", 1)[0].rstrip()
            result[key] = _scalar(value)
        else:
            # Block list, nested mapping, or empty value.
            items: list[Any] = []
            mapping: dict[str, Any] = {}
            while i < len(lines) and (lines[i][:1] in (" ", "\t") or not lines[i].strip()):
                stripped = lines[i].strip()
                i += 1
                if not stripped or stripped.startswith("#"):
                    continue
                if stripped.startswith("- "):
                    items.append(_scalar(stripped[2:]))
                elif stripped == "-":
                    items.append(None)
                else:
                    mm = _KEY_RE.match(stripped)
                    if not mm:
                        raise FrontmatterError(
                            f"line {i + 1}: cannot parse nested line {stripped!r}"
                        )
                    mapping[mm.group(1)] = _scalar((mm.group(2) or "").strip())
            if items and mapping:
                raise FrontmatterError(f"key {key!r} mixes a list and a mapping")
            result[key] = items or mapping or None
    return result


def _dump_scalar(value: Any) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text == "" or any(c in text for c in ':#[]{}&*!|>\'"\n') or text.strip() != text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'
    return text


def dump_frontmatter(data: dict[str, Any]) -> str:
    """Serialise a parsed frontmatter dict back to the supported subset."""
    out = ["---"]
    for key, value in data.items():
        if isinstance(value, list):
            if not value:
                out.append(f"{key}: []")
            else:
                out.append(f"{key}:")
                out.extend(f"  - {_dump_scalar(v)}" for v in value)
        elif isinstance(value, dict):
            out.append(f"{key}:")
            out.extend(f"  {k}: {_dump_scalar(v)}" for k, v in value.items())
        else:
            out.append(f"{key}: {_dump_scalar(value)}")
    out.append("---")
    return "\n".join(out) + "\n"
