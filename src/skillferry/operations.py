"""Install, sync, backup/rollback, doctor and export.

Every write goes through :func:`write_files`, and every destructive write
(sync --apply, install --force) takes a timestamped backup first unless
the target did not exist. Backups live beside the skills they protect::

    <host skills dir>/.skillferry-backups/<skill>/<YYYYmmdd-HHMMSS>/

so they survive even if you delete your skillferry config, and discovery
skips them because the directory is hidden.
"""

from __future__ import annotations

import json
import stat
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .hosts import Config, HOSTS
from .skill import (
    Skill, SkillError, adapted_frontmatter, directory_files, discover,
    expected_files, hash_directory, hash_files, read_skill, validate,
)

BACKUP_DIR = ".skillferry-backups"


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _modes(root: Path) -> dict[str, int]:
    """Executable bits by relative path — skills ship scripts, and a
    bytes-only copy would quietly make them non-executable."""
    return {str(p.relative_to(root)): stat.S_IMODE(p.stat().st_mode)
            for p in Skill(path=root).files()}


def write_files(target: Path, files: dict[str, bytes],
                modes: dict[str, int] | None = None) -> None:
    if target.exists():
        shutil.rmtree(target)
    for rel, data in sorted(files.items()):
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if modes and rel in modes:
            dest.chmod(modes[rel])


def backup(host_dir: Path, skill_name: str, stamp: str | None = None) -> Path | None:
    source = host_dir / skill_name
    if not source.is_dir():
        return None
    stamp = stamp or _timestamp()
    dest = host_dir / BACKUP_DIR / skill_name / stamp
    suffix = 1
    while dest.exists():  # two writes in the same second
        suffix += 1
        dest = host_dir / BACKUP_DIR / skill_name / f"{stamp}-{suffix}"
    shutil.copytree(source, dest)
    (dest.parent / f"{dest.name}.json").write_text(json.dumps({
        "skill": skill_name, "backup": dest.name,
        "created": datetime.now().isoformat(timespec="seconds"),
        "hash": hash_directory(source),
    }, indent=2) + "\n", encoding="utf-8")
    return dest


def list_backups(host_dir: Path, skill_name: str) -> list[Path]:
    root = host_dir / BACKUP_DIR / skill_name
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir())


@dataclass
class Result:
    host: str
    action: str
    target: str
    stripped_fields: list[str] = field(default_factory=list)
    backup: str | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return vars(self).copy()


def install(skill: Skill, host_keys: list[str], config: Config,
            force: bool = False, dry_run: bool = False) -> list[Result]:
    problems = validate(skill)
    if problems:
        raise SkillError("refusing to install an invalid skill:\n  - " + "\n  - ".join(problems))
    # Check every target before writing any: a half-finished multi-host
    # install is worse than a clear refusal.
    plan = []
    for key in host_keys:
        host_dir = config.dir_for(key)
        target = host_dir / skill.name
        if target.exists() and not force:
            raise SkillError(
                f"{target} already exists ({HOSTS[key].label}); "
                "use --force to replace it (a backup is taken first), "
                "or 'skillferry sync' to see how it differs"
            )
        _, stripped = adapted_frontmatter(skill, key)
        plan.append((key, host_dir, target, stripped))
    results = []
    for key, host_dir, target, stripped in plan:
        if dry_run:
            results.append(Result(key, "would-install", str(target), stripped,
                                  detail=f"{len(expected_files(skill, key))} files"))
            continue
        saved = backup(host_dir, skill.name) if target.exists() else None
        host_dir.mkdir(parents=True, exist_ok=True)
        write_files(target, expected_files(skill, key), _modes(skill.path))
        results.append(Result(key, "installed", str(target), stripped,
                              backup=str(saved) if saved else None))
    return results


def sync_status(skill: Skill, host_keys: list[str], config: Config) -> list[dict[str, Any]]:
    rows = []
    for key in host_keys:
        target = config.dir_for(key) / skill.name
        expected = expected_files(skill, key)
        row: dict[str, Any] = {
            "host": key, "target": str(target),
            "source_hash": hash_files(expected), "installed_hash": None,
            "status": "missing", "changed": [], "added": [], "removed": [],
        }
        if target.is_dir():
            actual = directory_files(target)
            row["installed_hash"] = hash_files(actual)
            row["changed"] = sorted(r for r in expected.keys() & actual.keys()
                                    if expected[r] != actual[r])
            row["added"] = sorted(expected.keys() - actual.keys())    # in source, not host
            row["removed"] = sorted(actual.keys() - expected.keys())  # in host, not source
            row["status"] = "in-sync" if row["installed_hash"] == row["source_hash"] else "drifted"
        rows.append(row)
    return rows


def sync_apply(skill: Skill, host_keys: list[str], config: Config) -> list[Result]:
    results = []
    for row in sync_status(skill, host_keys, config):
        key = row["host"]
        if row["status"] == "in-sync":
            results.append(Result(key, "in-sync", row["target"]))
            continue
        host_dir = config.dir_for(key)
        saved = backup(host_dir, skill.name)
        host_dir.mkdir(parents=True, exist_ok=True)
        write_files(host_dir / skill.name, expected_files(skill, key), _modes(skill.path))
        _, stripped = adapted_frontmatter(skill, key)
        results.append(Result(key, "synced" if row["status"] == "drifted" else "installed",
                              row["target"], stripped,
                              backup=str(saved) if saved else None,
                              detail=row["status"]))
    return results


def rollback(skill_name: str, host_key: str, config: Config,
             which: str | None = None) -> Result:
    host_dir = config.dir_for(host_key)
    backups = list_backups(host_dir, skill_name)
    if not backups:
        raise SkillError(f"no backups for {skill_name!r} in {host_dir / BACKUP_DIR}")
    chosen = next((b for b in backups if b.name == which), None) if which else backups[-1]
    if chosen is None:
        raise SkillError(
            f"backup {which!r} not found; available: {', '.join(b.name for b in backups)}")
    # Back up the current copy too, so a rollback is itself reversible.
    saved = backup(host_dir, skill_name)
    write_files(host_dir / skill_name, directory_files(chosen), _modes(chosen))
    return Result(host_key, "rolled-back", str(host_dir / skill_name),
                  backup=str(saved) if saved else None, detail=f"restored {chosen.name}")


def doctor(locations: list[tuple[str, Path]], max_tokens: int = 5000) -> dict[str, Any]:
    """Scan (label, directory) pairs in order; earlier locations win.

    A skill name seen again later is *shadowed* by the first copy — that
    is how a stale project skill silently beats the one you just updated.
    The same skill in two *different hosts* is not an issue; that is the
    whole point of skillferry. Use ``sync`` to compare those copies.
    """
    skills: list[Skill] = []
    for label, directory in locations:
        skills.extend(discover(directory, origin=label))
    issues: list[dict[str, Any]] = []
    first_seen: dict[str, Skill] = {}
    for skill in skills:
        for problem in validate(skill):
            issues.append({"kind": "invalid", "skill": skill.name,
                           "origin": skill.origin, "path": str(skill.path),
                           "message": problem})
        tokens = skill.token_estimate()
        if tokens > max_tokens:
            issues.append({"kind": "oversized", "skill": skill.name,
                           "origin": skill.origin, "path": str(skill.path),
                           "message": f"SKILL.md is ~{tokens} tokens (limit {max_tokens}); "
                                      "move detail into references/ and link to it"})
        if skill.name in first_seen and not (
            skill.origin in HOSTS and first_seen[skill.name].origin in HOSTS
            and skill.origin != first_seen[skill.name].origin
        ):
            first = first_seen[skill.name]
            same = hash_directory(first.path) == hash_directory(skill.path)
            issues.append({
                "kind": "duplicate" if same else "shadowed",
                "skill": skill.name, "origin": skill.origin, "path": str(skill.path),
                "message": (f"identical copy also in {first.origin} ({first.path})" if same
                            else f"differs from the earlier copy in {first.origin} "
                                 f"({first.path}), which wins in scan order"),
            })
        elif skill.name not in first_seen:
            first_seen[skill.name] = skill
    return {"skills_scanned": len(skills),
            "locations": [{"label": l, "path": str(p)} for l, p in locations],
            "issues": issues, "ok": not issues}


def export(skill: Skill, out: str | Path, force: bool = False) -> Path:
    problems = validate(skill)
    if problems:
        raise SkillError("refusing to export an invalid skill:\n  - " + "\n  - ".join(problems))
    out = Path(out).expanduser()
    files = directory_files(skill.path)  # portable: source bytes, no host adaptation
    manifest = json.dumps({
        "name": skill.name, "description": skill.description,
        "exported_by": "skillferry", "hash": hash_files(files),
        "files": sorted(files),
    }, indent=2) + "\n"
    if out.suffix == ".zip":
        if out.exists() and not force:
            raise SkillError(f"{out} already exists; use --force to replace it")
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel, data in sorted(files.items()):
                zf.writestr(f"{skill.name}/{rel}", data)
            zf.writestr(f"{skill.name}/skillferry.json", manifest)
    else:
        target = out if out.name == skill.name else out / skill.name
        if target.exists() and not force:
            raise SkillError(f"{target} already exists; use --force to replace it")
        write_files(target, files, _modes(skill.path))
        (target / "skillferry.json").write_text(manifest, encoding="utf-8")
        out = target
    return out


def load_skill_or_raise(path: str) -> Skill:
    skill = read_skill(path, origin="source")
    if not skill.path.is_dir():
        raise SkillError(f"not a skill directory: {path}")
    if not skill.skill_md.exists():
        raise SkillError(f"{skill.path} has no SKILL.md (a skill is a directory containing one)")
    return skill
