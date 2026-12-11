"""Known Agent Skill hosts, their default directories, and config loading.

The directories below are *defaults*, not gospel. Hosts move things, users
relocate dotfiles, and project-level skill directories exist too. Every
path can be overridden in a TOML config file or per-invocation, and
``skillferry hosts`` prints exactly what will be used before you write
anything.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Frontmatter every host understands.
COMMON_FIELDS = ("name", "description", "license", "version", "author", "tags", "metadata")


@dataclass(frozen=True)
class Host:
    key: str
    label: str
    default_dir: str
    extra_fields: tuple[str, ...] = ()
    project_dir: str | None = None

    @property
    def allowed_fields(self) -> tuple[str, ...]:
        return COMMON_FIELDS + self.extra_fields


HOSTS: dict[str, Host] = {
    "claude-code": Host(
        "claude-code", "Claude Code", "~/.claude/skills",
        extra_fields=("allowed-tools", "model", "disable-model-invocation",
                      "user-invocable", "context", "agent"),
        project_dir=".claude/skills",
    ),
    "codex": Host("codex", "Codex", "~/.codex/skills",
                  extra_fields=("allowed-tools",), project_dir=".codex/skills"),
    "cursor": Host("cursor", "Cursor", "~/.cursor/skills",
                   extra_fields=("globs", "always-apply"), project_dir=".cursor/skills"),
    "gemini": Host("gemini", "Gemini CLI", "~/.gemini/skills",
                   project_dir=".gemini/skills"),
}

ALIASES = {"claude": "claude-code", "gemini-cli": "gemini", "openai-codex": "codex"}


def normalise_host(name: str) -> str:
    key = ALIASES.get(name.strip().lower(), name.strip().lower())
    if key not in HOSTS:
        raise ValueError(
            f"unknown host {name!r}; known hosts: {', '.join(sorted(HOSTS))} "
            f"(aliases: {', '.join(sorted(ALIASES))})"
        )
    return key


def parse_host_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    if raw.strip().lower() == "all":
        return list(HOSTS)
    seen: list[str] = []
    for part in raw.split(","):
        if part.strip():
            key = normalise_host(part)
            if key not in seen:
                seen.append(key)
    return seen


@dataclass
class Config:
    host_dirs: dict[str, Path] = field(default_factory=dict)
    source: Path | None = None

    def dir_for(self, key: str) -> Path:
        if key in self.host_dirs:
            return self.host_dirs[key]
        return Path(HOSTS[key].default_dir).expanduser()


def default_config_path() -> Path:
    env = os.environ.get("SKILLFERRY_CONFIG")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "skillferry" / "config.toml"


def load_config(path: str | Path | None = None) -> Config:
    """Load TOML config. Both of these forms work::

        [hosts]
        claude-code = "~/.claude/skills"

        [hosts.codex]
        path = "~/dotfiles/codex-skills"
    """
    cfg_path = Path(path).expanduser() if path else default_config_path()
    if not cfg_path.exists():
        if path:
            raise FileNotFoundError(f"config file not found: {cfg_path}")
        return Config()
    with cfg_path.open("rb") as fh:
        data = tomllib.load(fh)
    dirs: dict[str, Path] = {}
    for name, value in (data.get("hosts") or {}).items():
        key = normalise_host(name)
        if isinstance(value, str):
            dirs[key] = Path(value).expanduser()
        elif isinstance(value, dict) and isinstance(value.get("path"), str):
            dirs[key] = Path(value["path"]).expanduser()
        else:
            raise ValueError(f"config: hosts.{name} must be a path string or a table with 'path'")
    return Config(host_dirs=dirs, source=cfg_path)
