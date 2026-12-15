"""Local Stage 1 tool registry and guarded dispatch facade.

This module is designed to be copied into /data/sandbox for offline testing.
It does not change bot.py and never performs GitHub/Railway writes by itself.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

# Resolved relative to this file unless explicitly configured.
ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = Path(os.environ.get("ALTRA_CORE_AUDIT", str(ROOT / "core_audit.log")))
LOCK_PATH = Path(os.environ.get("ALTRA_CORE_LOCK", str(ROOT / ".core.lock")))

_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    re.compile(r"(?i)\b(?:sk-[A-Za-z0-9_-]{16,}|xox[baprs]-[A-Za-z0-9-]{12,})\b"),
    re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer|token)\s+)[^\s,;]+"),
    re.compile(r"(?i)\b((?:token|password|passwd|secret|api[_-]?key)\s*[:=]\s*)[^\s,;]+"),
)


def redact(value: Any) -> str:
    """Return a string safe for user-facing output and logs."""
    text = str(value)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(lambda m: (m.group(1) if m.lastindex else "") + "[REDACTED]", text)
    return text


def _schema_map(bot_module: Any) -> dict[str, dict]:
    """Build schema map from exactly the same schema sources as the live bot."""
    groups = [getattr(bot_module, "TOOLS", [])]
    groups.extend(getattr(bot_module, key, []) for key in (
        "GITHUB_SCHEMAS", "RAILWAY_SCHEMAS", "EXTRA_SCHEMAS", "GOOGLE_SCHEMAS"
    ))
    result = {}
    for group in groups:
        for item in group or []:
            fn = item.get("function", {}) if isinstance(item, dict) else {}
            name = fn.get("name")
            if name and name not in result:
                result[name] = item
    return result


@dataclass(frozen=True)
class Tool:
    name: str
    schema: dict
    handler: Callable
    permission: str


# Explicitly sensitive operations are blocked by default in non-telegram callers.
_BLOCKED_EXTERNAL = {
    "run_command", "save_token", "secret_save", "webhook_info",
}
_WRITE_TOOLS = {
    "repo_write", "repo_edit", "gh_create", "gh_delete", "publish_site",
    "set_menu_button", "rw_create_project", "rw_create_service", "rw_set_vars",
    "rw_delete_service", "rw_delete_project", "cf_dns_set", "cf_dns_delete",
    "deploy_now", "deploy_back", "env_set", "trigger_add", "trigger_remove",
    "calendar_add", "gmail_send", "set_model", "done_task", "add_task",
    "set_reminder", "remember",
}
_EXTERNAL_READ_TOOLS = {
    "web_search", "fetch_url", "http_request", "browser_run", "repo_read",
    "repo_list", "repo_search", "gh_repos", "rw_projects", "rw_tree",
    "rw_domains", "site_check", "dns_lookup", "cf_zones", "cf_dns_list",
    "deploy_status", "deploy_logs", "deploy_history", "gmail_list",
    "calendar_list",
}


def build_registry(bot_module: Any) -> dict[str, Tool]:
    schemas = _schema_map(bot_module)
    dispatch = getattr(bot_module, "_run_tool_raw", None)
    if not callable(dispatch):
        raise RuntimeError("bot._run_tool_raw handler topilmadi")
    registry = {}
    for name, schema in schemas.items():
        def handler(args, _name=name):
            return bot_module._run_tool_raw(_name, dict(args), None, None)
        permission = (
            "blocked" if name in _BLOCKED_EXTERNAL else
            "write" if name in _WRITE_TOOLS else
            "external_read" if name in _EXTERNAL_READ_TOOLS else "read"
        )
        registry[name] = Tool(name, schema, handler, permission)
    return registry


_REGISTRY: dict[str, Tool] = {}
_REGISTRY_LOCK = threading.RLock()
_AUDIT_THREAD_LOCK = threading.RLock()


def initialize(bot_module: Any) -> dict[str, Tool]:
    global _REGISTRY
    with _REGISTRY_LOCK:
        _REGISTRY = build_registry(bot_module)
        return dict(_REGISTRY)


def registry() -> dict[str, Tool]:
    with _REGISTRY_LOCK:
        return dict(_REGISTRY)


@contextmanager
def _file_lock():
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _audit(source: str, name: str, permission: str, ok: bool, actor: Any) -> None:
    # Never persist tool arguments, handler result, or token-shaped values.
    actor_hash = hashlib.sha256(str(actor or "").encode()).hexdigest()[:12] if actor else ""
    row = {"ts": int(time.time()), "source": redact(source), "tool": name,
           "permission": permission, "ok": bool(ok), "actor": actor_hash}
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _AUDIT_THREAD_LOCK, _file_lock():
        with AUDIT_PATH.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def dispatch(name: str, args: Mapping[str, Any] | None = None, *, source="telegram",
             user_id=None, chat_id=None, confirm=None, bot_module=None):
    """Guard and invoke actual existing dispatcher handler; never writes to audit args."""
    args = dict(args or {})
    if bot_module is not None and not registry():
        initialize(bot_module)
    tool = registry().get(name)
    if tool is None:
        return "Asbob xatosi: noma'lum tool."
    source = str(source or "telegram").lower()
    allowed = True
    if source == "mcp":
        allowed = tool.permission in {"read"}  # MCP defaults to local, non-external reads only.
    elif source != "telegram":
        allowed = False
    if tool.permission == "blocked":
        allowed = False
    if tool.permission == "write" and source != "telegram":
        allowed = False
    if not allowed:
        _audit(source, name, tool.permission, False, user_id)
        return "Ruxsat rad etildi."
    try:
        with _file_lock() if tool.permission == "write" else _null_context():
            result = tool.handler(args)
        safe = redact(result)
        _audit(source, name, tool.permission, True, user_id)
        return safe
    except Exception as exc:
        _audit(source, name, tool.permission, False, user_id)
        return redact(f"Asbob xatosi: {type(exc).__name__}: {exc}")


@contextmanager
def _null_context():
    yield


def run_tool(name, args, chat_id, user_id, *, bot_module=None):
    """Backward-compatible wrapper signature matching bot.run_tool."""
    return dispatch(name, args, source="telegram", chat_id=chat_id,
                    user_id=user_id, bot_module=bot_module)


def expected_tool_names(bot_module: Any) -> set[str]:
    return set(_schema_map(bot_module))
