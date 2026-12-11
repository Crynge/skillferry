"""Discovering, reading, validating and hashing Agent Skills."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .frontmatter import FrontmatterError, dump_frontmatter, split_frontmatter
from .hosts import HOSTS

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IGNORED_DIRS = {"__pycache__", ".git", ".skillferry-backups", "node_modules"}
MAX_NAME = 64
MAX_DESCRIPTION = 1024
MIN_DESCRIPTION = 10


class SkillError(ValueError):
    pass


@dataclass
class Skill:
    path: Path                       # the skill directory
    frontmatter: dict[str, Any] = field(default_factory=dict)
    body: str = ""
    origin: str = ""                 # "source", a host key, or a label
    parse_error: str | None = None

    @property
    def name(self) -> str:
        value = self.frontmatter.get("name")
        return str(value) if value else self.path.name

    @property
    def description(self) -> str:
        value = self.frontmatter.get("description")
        return str(value) if value else ""

    @property
    def skill_md(self) -> Path:
        return self.path / "SKILL.md"

    def files(self) -> list[Path]:
        if not self.path.is_dir():
            return []
        out = []
        for p in sorted(self.path.rglob("*")):
            if p.is_file() and not (set(p.relative_to(self.path).parts) & IGNORED_DIRS):
                out.append(p)
        return out

    def token_estimate(self) -> int:
        """Rough SKILL.md size in tokens (~4 characters per token).

        An estimate for spotting bloated skills, not a tokenizer. Real
        counts vary by model and content; treat it as +/- 25%.
        """
        if not self.skill_md.exists():
            return 0
        return max(1, round(len(self.skill_md.read_text(encoding="utf-8", errors="replace")) / 4))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "path": str(self.path),
            "origin": self.origin,
            "files": [str(p.relative_to(self.path)) for p in self.files()],
            "token_estimate": self.token_estimate(),
            "hash": hash_directory(self.path) if self.path.is_dir() else None,
            "frontmatter": self.frontmatter,
            "parse_error": self.parse_error,
        }


def read_skill(path: str | Path, origin: str = "") -> Skill:
    path = Path(path).expanduser()
    if path.is_file() and path.name == "SKILL.md":
        path = path.parent
    skill = Skill(path=path, origin=origin)
    md = path / "SKILL.md"
    if md.exists():
        try:
            skill.frontmatter, skill.body = split_frontmatter(
                md.read_text(encoding="utf-8", errors="replace")
            )
        except FrontmatterError as exc:
            skill.parse_error = str(exc)
    return skill


def discover(directory: str | Path, origin: str = "") -> list[Skill]:
    """Skills directly under *directory*, or the directory itself.

    A directory is a skill when it contains SKILL.md. Hidden directories
    (including skillferry's own backups) are skipped.
    """
    directory = Path(directory).expanduser()
    if not directory.is_dir():
        return []
    if (directory / "SKILL.md").exists():
        return [read_skill(directory, origin)]
    return [
        read_skill(child, origin)
        for child in sorted(directory.iterdir())
        if child.is_dir() and not child.name.startswith(".")
        and (child / "SKILL.md").exists()
    ]


def referenced_files(skill: Skill) -> list[str]:
    """Relative files linked from SKILL.md, e.g. [checklist](references/x.md)."""
    refs = []
    for target in _LINK_RE.findall(skill.body):
        target = target.split("#", 1)[0]
        if not target or "://" in target or target.startswith(("mailto:", "/", "~")):
            continue
        if target not in refs:
            refs.append(target)
    return refs


def validate(skill: Skill) -> list[str]:
    """Return human-readable problems; empty means valid."""
    problems: list[str] = []
    if not skill.path.is_dir():
        return [f"{skill.path}: not a directory"]
    if not skill.skill_md.exists():
        return [f"{skill.path}: missing SKILL.md"]
    if skill.parse_error:
        return [f"frontmatter: {skill.parse_error}"]
    if not skill.frontmatter:
        problems.append("SKILL.md has no YAML frontmatter")
    name = skill.frontmatter.get("name")
    if not name:
        problems.append("frontmatter is missing 'name'")
    elif not isinstance(name, str) or not SLUG_RE.match(name):
        problems.append(f"name {name!r} is not a lowercase hyphenated slug")
    elif len(name) > MAX_NAME:
        problems.append(f"name is {len(name)} characters (max {MAX_NAME})")
    elif name != skill.path.name:
        problems.append(
            f"name {name!r} does not match directory name {skill.path.name!r} "
            "(most hosts key skills by directory)"
        )
    desc = skill.frontmatter.get("description")
    if not desc:
        problems.append("frontmatter is missing 'description' (hosts use it to decide when to load the skill)")
    elif not isinstance(desc, str):
        problems.append("description must be a string")
    elif len(desc) < MIN_DESCRIPTION:
        problems.append(f"description is only {len(desc)} characters; say what it does and when to use it")
    elif len(desc) > MAX_DESCRIPTION:
        problems.append(f"description is {len(desc)} characters (max {MAX_DESCRIPTION}); move detail into the body")
    if not skill.body.strip():
        problems.append("SKILL.md body is empty")
    for ref in referenced_files(skill):
        if not (skill.path / ref).exists():
            problems.append(f"referenced file does not exist: {ref}")
    return problems


def hash_files(files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode())
        h.update(b"\0")
        h.update(hashlib.sha256(files[rel]).digest())
    return h.hexdigest()


def directory_files(path: Path) -> dict[str, bytes]:
    skill = Skill(path=Path(path))
    return {str(p.relative_to(path)): p.read_bytes() for p in skill.files()}


def hash_directory(path: str | Path) -> str:
    return hash_files(directory_files(Path(path)))


def adapted_frontmatter(skill: Skill, host_key: str) -> tuple[dict[str, Any], list[str]]:
    """Frontmatter for one host, plus the fields that were stripped.

    Rule: keep the common fields plus that host's own fields; strip
    everything else rather than handing a host keys it may reject or
    misread. Nothing is invented and the body is never touched. The
    stripped list is reported on install so this is never silent.
    """
    allowed = HOSTS[host_key].allowed_fields
    kept = {k: skill.frontmatter[k] for k in allowed if k in skill.frontmatter}
    stripped = [k for k in skill.frontmatter if k not in allowed]
    return kept, stripped


def expected_files(skill: Skill, host_key: str) -> dict[str, bytes]:
    """Exact bytes an install of *skill* into *host_key* should contain.

    Sync hashes this, not the raw source — otherwise a skill whose
    Claude-only fields were correctly stripped for Codex would report
    drift forever.
    """
    files = directory_files(skill.path)
    kept, _ = adapted_frontmatter(skill, host_key)
    body = skill.body if skill.body.startswith("\n") else "\n" + skill.body
    files["SKILL.md"] = (dump_frontmatter(kept) + body).encode("utf-8")
    return files
