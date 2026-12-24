"""DeepSeek Cordis YAML MCP block parser and upserter."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# DeepSeek cordis.patch.yml MCP Parser & Safe Upserter
# ---------------------------------------------------------------------------

def _unquote_yaml_scalar(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        if s[0] == '"':
            try:
                return json.loads(s)
            except Exception:
                return s[1:-1]
        return s[1:-1]
    return s


def _split_top_level_commas(s: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    escaped = False
    for ch in s:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
        elif ch in "{[":
            depth += 1
            buf.append(ch)
        elif ch in "}]":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_cordis_blocks(text: str) -> list[tuple[int, int, str]]:
    """Return list of (start, end, raw_block) for top-level `{ ... }` objects inside root `[ ... ]`."""
    blocks: list[tuple[int, int, str]] = []
    depth = 0
    in_root = False
    quote: str | None = None
    escaped = False
    obj_start = -1
    for i, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if quote:
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            continue
        if not in_root:
            if ch == "[":
                in_root = True
            continue
        if ch == "{":
            if depth == 0:
                obj_start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and obj_start >= 0:
                blocks.append((obj_start, i + 1, text[obj_start : i + 1]))
                obj_start = -1
        elif ch == "]" and depth == 0:
            break
    return blocks


def parse_dsh_cordis_mcps(cordis_path: Path | str) -> dict[str, dict[str, Any]]:
    """Extract all `@deepseek-ai/dsh-mcp-client` servers from ~/.dsh/cordis.patch.yml."""
    p = Path(cordis_path)
    if not p.is_file():
        return {}
    text = p.read_text(encoding="utf-8", errors="ignore")
    servers: dict[str, dict[str, Any]] = {}

    for _, _, blk in _parse_cordis_blocks(text):
        if "dsh-mcp-client" not in blk:
            continue
        m_name = re.search(r"serverName\s*:\s*([^,\n\}]+)", blk)
        if not m_name:
            continue
        srv_name = _unquote_yaml_scalar(m_name.group(1))
        if not srv_name:
            continue

        m_transport = re.search(r"transport\s*:\s*([^,\n\}]+)", blk)
        m_cmd = re.search(r"command\s*:\s*([^,\n\}]+)", blk)
        m_url = re.search(r"url\s*:\s*([^,\n\}]+)", blk)
        m_args = re.search(r"args\s*:\s*\[([^\]]*)\]", blk, flags=re.S)

        transport = _unquote_yaml_scalar(m_transport.group(1)) if m_transport else "stdio"
        cfg: dict[str, Any] = {}
        if m_url:
            cfg["url"] = _unquote_yaml_scalar(m_url.group(1))
        if m_cmd:
            cfg["command"] = _unquote_yaml_scalar(m_cmd.group(1))
        if m_args:
            cfg["args"] = [_unquote_yaml_scalar(a) for a in _split_top_level_commas(m_args.group(1))]
        if transport and not cfg.get("url") and not cfg.get("command"):
            cfg["transport"] = transport
        servers[srv_name] = cfg
    return servers


def _format_dsh_mcp_block(server_name: str, cfg: dict[str, Any]) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", server_name).strip("-") or "mcp-server"
    if not safe_id.endswith("-mcp"):
        safe_id = f"{safe_id}-mcp"
    url = str(cfg.get("url") or cfg.get("serverUrl") or "").strip()
    cmd = str(cfg.get("command") or "").strip()
    args = [str(a) for a in (cfg.get("args") or []) if str(a)]
    lines = [
        "  {",
        "      insert:",
        "        [",
        "          {",
        f"              id: {json.dumps(safe_id, ensure_ascii=False)},",
        '              name: "@deepseek-ai/dsh-mcp-client",',
        "              config:",
        "                {",
        f"                  serverName: {json.dumps(server_name, ensure_ascii=False)},",
    ]
    if url:
        transport = "sse" if "/sse" in url.lower() else "streamable-http"
        lines.append(f"                  transport: {json.dumps(transport)},")
        headers = cfg.get("headers") if isinstance(cfg.get("headers"), dict) else {}
        if headers:
            lines.append(f"                  url: {json.dumps(url, ensure_ascii=False)},")
            hdr_pairs = ", ".join(
                f"{json.dumps(str(hk), ensure_ascii=False)}: {json.dumps(str(hv), ensure_ascii=False)}"
                for hk, hv in headers.items()
            )
            lines.append(f"                  headers: {{ {hdr_pairs} }}")
        else:
            lines.append(f"                  url: {json.dumps(url, ensure_ascii=False)}")
    else:
        lines.append('                  transport: "stdio",')
        lines.append(f"                  command: {json.dumps(cmd, ensure_ascii=False)},")
        args_json = ", ".join(json.dumps(a, ensure_ascii=False) for a in args)
        lines.append(f"                  args: [ {args_json} ]")
    lines.extend(
        [
            "                }",
            "            }",
            "        ]",
            "    }",
        ]
    )
    return "\n".join(lines)


def upsert_dsh_cordis_mcp(cordis_path: Path | str, server_name: str, cfg: dict[str, Any]) -> None:
    """Safely insert or update a single MCP server block in ~/.dsh/cordis.patch.yml without touching other plugins."""
    p = Path(cordis_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    new_block = _format_dsh_mcp_block(server_name, cfg)

    if not p.is_file() or not p.read_text(encoding="utf-8", errors="ignore").strip():
        p.write_text("[\n" + new_block + "\n]\n", encoding="utf-8")
        return

    text = p.read_text(encoding="utf-8", errors="ignore")
    blocks = _parse_cordis_blocks(text)

    # Replace existing matching MCP block if found
    for start, end, blk in blocks:
        if "dsh-mcp-client" not in blk:
            continue
        m_name = re.search(r"serverName\s*:\s*([^,\n\}]+)", blk)
        if m_name and _unquote_yaml_scalar(m_name.group(1)) == server_name:
            updated = text[:start] + new_block.lstrip() + text[end:]
            p.write_text(updated, encoding="utf-8")
            return

    # Append before closing ']'
    close_idx = text.rfind("]")
    if close_idx < 0:
        p.write_text("[\n" + new_block + "\n]\n", encoding="utf-8")
        return
    before = text[:close_idx].rstrip()
    sep = ",\n\n" if blocks else "\n"
    updated = before + sep + new_block + "\n]\n"
    p.write_text(updated, encoding="utf-8")


