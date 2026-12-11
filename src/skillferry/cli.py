"""The ``skillferry`` command line.

Exit codes, everywhere: 0 = clean success, 1 = something needs attention
(invalid skill, drift found, doctor issues, refused overwrite), 2 = usage
error (argparse). ``--json`` on list/doctor/sync/hosts/validate prints one
JSON document and nothing else, so agents can parse stdout directly.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .describe import audit_description, suggest_description
from .hosts import HOSTS, Config, load_config, normalise_host, parse_host_list
from .llm import LLMError, resolve_llm_config
from .operations import (
    doctor as run_doctor, export, install, list_backups, load_skill_or_raise,
    rollback, sync_apply, sync_status,
)
from .skill import MAX_DESCRIPTION, SkillError, discover, validate


def _emit(payload, as_json: bool, render) -> None:
    print(json.dumps(payload, indent=2, default=str) if as_json else render())


def _locations(args, config: Config) -> list[tuple[str, Path]]:
    locations: list[tuple[str, Path]] = []
    for source in getattr(args, "source", None) or []:
        locations.append((f"source:{source}", Path(source).expanduser()))
    keys = parse_host_list(getattr(args, "host", None))
    if getattr(args, "all_hosts", False):
        keys = list(HOSTS)
    locations.extend((key, config.dir_for(key)) for key in keys)
    return locations


def cmd_hosts(args, config) -> int:
    rows = [{"host": k, "label": h.label, "path": str(config.dir_for(k)),
             "default": h.default_dir, "project_dir": h.project_dir,
             "configured": k in config.host_dirs,
             "exists": config.dir_for(k).is_dir(),
             "extra_fields": list(h.extra_fields)} for k, h in HOSTS.items()]
    def render():
        lines = [f"config: {config.source or '(none found; using defaults)'}"]
        for r in rows:
            mark = "exists" if r["exists"] else "not created yet"
            src = "config" if r["configured"] else "default"
            lines.append(f"{r['host']:<12} {r['label']:<12} {r['path']}  ({src}, {mark})")
        return "\n".join(lines)
    _emit({"config": str(config.source) if config.source else None, "hosts": rows},
          args.json, render)
    return 0


def cmd_list(args, config) -> int:
    locations = _locations(args, config) or [("source:.", Path("."))]
    skills = [s for label, d in locations for s in discover(d, origin=label)]
    def render():
        if not skills:
            return "no skills found in: " + ", ".join(str(d) for _, d in locations)
        lines = []
        for s in skills:
            problems = validate(s)
            flag = "" if not problems else f"  [INVALID: {len(problems)} problem(s)]"
            lines.append(f"{s.name:<24} {s.origin:<28} ~{s.token_estimate():>5} tok  "
                         f"{len(s.files())} file(s){flag}")
            if s.description:
                lines.append(f"{'':<24} {s.description[:100]}")
        return "\n".join(lines)
    _emit({"skills": [{**s.to_dict(), "problems": validate(s)} for s in skills]},
          args.json, render)
    return 0


def cmd_validate(args, config) -> int:
    rows, ok = [], True
    for path in args.paths:
        found = discover(path, origin="source")
        if not found:
            rows.append({"path": path, "skill": None,
                         "problems": ["no SKILL.md found here or in an immediate subdirectory"]})
            ok = False
            continue
        for skill in found:
            problems = validate(skill)
            ok = ok and not problems
            rows.append({"path": str(skill.path), "skill": skill.name, "problems": problems})
    def render():
        lines = []
        for r in rows:
            lines.append(f"{'OK  ' if not r['problems'] else 'FAIL'} {r['skill'] or r['path']}")
            lines.extend(f"     - {p}" for p in r["problems"])
        return "\n".join(lines)
    _emit({"ok": ok, "results": rows}, args.json, render)
    return 0 if ok else 1


def _print_results(results) -> None:
    for r in results:
        line = f"{r.action:<14} {r.host:<12} {r.target}"
        if r.detail:
            line += f"  ({r.detail})"
        print(line)
        if r.stripped_fields:
            print(f"{'':<14} stripped fields this host does not use: {', '.join(r.stripped_fields)}")
        if r.backup:
            print(f"{'':<14} backup: {r.backup}")


def cmd_install(args, config) -> int:
    skill = load_skill_or_raise(args.skill)
    keys = parse_host_list(args.to)
    if not keys:
        raise SkillError("say where to install: --to claude-code,codex  (or --to all)")
    results = install(skill, keys, config, force=args.force, dry_run=args.dry_run)
    if args.json:
        print(json.dumps({"skill": skill.name, "dry_run": args.dry_run,
                          "results": [r.to_dict() for r in results]}, indent=2))
    else:
        _print_results(results)
        if args.dry_run:
            print("dry run: nothing was written")
    return 0


def cmd_sync(args, config) -> int:
    skill = load_skill_or_raise(args.skill)
    problems = validate(skill)
    if problems:
        raise SkillError("source skill is invalid:\n  - " + "\n  - ".join(problems))
    keys = parse_host_list(args.to) or list(HOSTS)
    if args.apply:
        results = sync_apply(skill, keys, config)
        if args.json:
            print(json.dumps({"skill": skill.name, "applied": True,
                              "results": [r.to_dict() for r in results]}, indent=2))
        else:
            _print_results(results)
        return 0
    rows = sync_status(skill, keys, config)
    drift = [r for r in rows if r["status"] != "in-sync"]
    def render():
        lines = []
        for r in rows:
            lines.append(f"{r['status']:<10} {r['host']:<12} {r['target']}")
            for label, key in (("changed", "changed"), ("only in source", "added"),
                               ("only in host", "removed")):
                if r[key]:
                    lines.append(f"{'':<10} {label}: {', '.join(r[key])}")
        if drift:
            lines.append(f"\n{len(drift)} host(s) need attention. "
                         "Re-run with --apply to sync (backups are taken first).")
        return "\n".join(lines)
    _emit({"skill": skill.name, "applied": False, "hosts": rows}, args.json, render)
    return 1 if drift else 0


def cmd_rollback(args, config) -> int:
    key = normalise_host(args.host)
    if args.list:
        backups = list_backups(config.dir_for(key), args.skill)
        print("\n".join(b.name for b in backups) or
              f"no backups for {args.skill!r} on {key}")
        return 0 if backups else 1
    _print_results([rollback(args.skill, key, config, which=args.backup)])
    return 0


def cmd_doctor(args, config) -> int:
    locations = _locations(args, config)
    if not locations:
        locations = [(k, config.dir_for(k)) for k in HOSTS]
    report = run_doctor(locations, max_tokens=args.max_tokens)
    def render():
        lines = [f"scanned {report['skills_scanned']} skill(s) in "
                 f"{len(report['locations'])} location(s)"]
        if report["ok"]:
            lines.append("no issues found")
        for issue in report["issues"]:
            lines.append(f"{issue['kind']:<10} {issue['skill']} [{issue['origin']}]")
            lines.append(f"{'':<10} {issue['message']}")
            lines.append(f"{'':<10} {issue['path']}")
        return "\n".join(lines)
    _emit(report, args.json, render)
    return 0 if report["ok"] else 1


def cmd_describe(args, config) -> int:
    """Offline description audit; a model rewrite only if explicitly asked.

    No key is not an error and not a degraded mode: the audit is the full
    check, the suggestion is skipped with one line, and the exit code
    reflects the description, never the key.
    """
    skill = load_skill_or_raise(args.skill)
    issues = audit_description(skill)
    requested = args.ai or args.ollama
    ai: dict = {"requested": requested, "status": "not-requested"}
    if requested:
        llm = resolve_llm_config(ollama=args.ollama)
        ai.update(llm.public_dict())
        if not llm.configured:
            ai.update(status="skipped-no-key",
                      message="AI suggestion skipped: no API key set "
                              "(SKILLFERRY_LLM_API_KEY or OPENAI_API_KEY) — "
                              "the audit above is the full offline check; "
                              "--ollama uses a local model instead.")
        else:
            try:
                suggestion = suggest_description(skill, llm)
            except LLMError as exc:
                ai.update(status="error", message=str(exc))
            else:
                ai.update(status="ok", suggestion=suggestion,
                          suggestion_chars=len(suggestion))
    def render():
        lines = [f"{skill.name}  ({len(skill.description.strip())} character description)",
                 f"  {skill.description.strip() or '(no description)'}"]
        lines.extend(f"  - {issue}" for issue in issues)
        if not issues:
            lines.append("  no issues found offline")
        if ai["status"] in ("skipped-no-key", "error"):
            lines.append(ai["message"] if ai["status"] == "skipped-no-key"
                         else f"AI suggestion failed: {ai['message']}")
        elif ai["status"] == "ok":
            lines.append(f"\nsuggested description ({ai['provider']}, {ai['model']}, "
                         f"{ai['suggestion_chars']} characters):")
            lines.append(f"  {ai['suggestion']}")
            if ai["suggestion_chars"] > MAX_DESCRIPTION:
                lines.append(f"  warning: over the {MAX_DESCRIPTION}-character limit; trim before use")
            lines.append("not written — paste it into SKILL.md yourself if you agree with it")
        return "\n".join(lines)
    _emit({"skill": skill.name, "path": str(skill.path),
           "description": skill.description,
           "description_chars": len(skill.description.strip()),
           "issues": issues, "ai": ai}, args.json, render)
    return 1 if issues or ai["status"] == "error" else 0


def cmd_export(args, config) -> int:
    skill = load_skill_or_raise(args.skill)
    out = export(skill, args.out, force=args.force)
    print(f"exported {skill.name} -> {out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="skillferry",
        description="Install, sync and convert Agent Skills (SKILL.md) across "
                    "Claude Code, Codex, Cursor and Gemini CLI.")
    p.add_argument("--version", action="version", version=f"skillferry {__version__}")
    p.add_argument("--config", help="TOML config with host paths "
                   "(default: $SKILLFERRY_CONFIG or ~/.config/skillferry/config.toml)")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp, json_flag=True):
        if json_flag:
            sp.add_argument("--json", action="store_true", help="print one JSON document")
        return sp

    common(sub.add_parser("hosts", help="show host directories that will be used")
           ).set_defaults(func=cmd_hosts)

    sp = common(sub.add_parser("list", help="list skills in a source dir and/or hosts"))
    sp.add_argument("--source", action="append", metavar="DIR",
                    help="directory of skills (repeatable)")
    sp.add_argument("--host", help="comma-separated hosts, or 'all'")
    sp.add_argument("--all-hosts", action="store_true")
    sp.set_defaults(func=cmd_list)

    sp = common(sub.add_parser("validate", help="validate skill directories"))
    sp.add_argument("paths", nargs="+")
    sp.set_defaults(func=cmd_validate)

    sp = common(sub.add_parser("install", help="install a skill into selected hosts"))
    sp.add_argument("skill", help="path to a skill directory")
    sp.add_argument("--to", required=True, help="claude-code,codex,cursor,gemini or all")
    sp.add_argument("--force", action="store_true", help="replace an existing copy (backed up first)")
    sp.add_argument("--dry-run", action="store_true", help="show the plan, write nothing")
    sp.set_defaults(func=cmd_install)

    sp = common(sub.add_parser("sync", help="show drift across hosts; --apply to fix it"))
    sp.add_argument("skill")
    sp.add_argument("--to", help="hosts to check (default: all)")
    sp.add_argument("--apply", action="store_true", help="write the source version (backups first)")
    sp.set_defaults(func=cmd_sync)

    sp = sub.add_parser("rollback", help="restore a host copy from a timestamped backup")
    sp.add_argument("skill", help="skill name")
    sp.add_argument("--host", required=True)
    sp.add_argument("--backup", help="backup timestamp (default: most recent)")
    sp.add_argument("--list", action="store_true", help="list available backups")
    sp.set_defaults(func=cmd_rollback)

    sp = common(sub.add_parser("doctor", help="find invalid, duplicate, shadowed and oversized skills"))
    sp.add_argument("--source", action="append", metavar="DIR")
    sp.add_argument("--host", help="comma-separated hosts, or 'all'")
    sp.add_argument("--all-hosts", action="store_true")
    sp.add_argument("--max-tokens", type=int, default=5000,
                    help="flag SKILL.md files estimated above this (default 5000)")
    sp.set_defaults(func=cmd_doctor)

    sp = common(sub.add_parser(
        "describe", help="audit a skill description offline; --ai drafts a rewrite"))
    sp.add_argument("skill", help="path to a skill directory")
    sp.add_argument("--ai", action="store_true",
                    help="also ask your own LLM for a rewrite (SKILLFERRY_LLM_API_KEY "
                         "or OPENAI_API_KEY; skipped with one line if unset). "
                         "Printed, never written")
    sp.add_argument("--ollama", action="store_true",
                    help="draft the rewrite with a local Ollama model instead "
                         "(no key, nothing leaves this machine)")
    sp.set_defaults(func=cmd_describe)

    sp = sub.add_parser("export", help="export a portable folder or .zip")
    sp.add_argument("skill")
    sp.add_argument("--out", required=True, help="folder, or a path ending in .zip")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        return args.func(args, config)
    except (SkillError, ValueError, FileNotFoundError) as exc:
        print(f"skillferry: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
