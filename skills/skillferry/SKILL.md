---
name: skillferry
description: Install, sync, validate and export Agent Skills (SKILL.md) across Claude Code, Codex, Cursor and Gemini CLI using the skillferry CLI. Use when a skill exists in one host and is needed in another, when copies have drifted, or when asked to check skill health.
license: MIT
version: 0.1.0
tags: [skills, cli, sync]
---

# Driving skillferry

`skillferry` moves Agent Skills between hosts. It never executes a skill
and its core never touches the network or needs an API key; it reads
directories, hashes them, and copies files. Prefer `--json` whenever you
need to parse output. The one network exception is `describe --ai`, which
sends a SKILL.md body to an LLM the user configured — only run that when
the user asked for a description rewrite; plain `describe` is offline.

## Rules

1. **Look before writing.** Run `skillferry hosts` first so you know which
   directories will actually be touched — paths are configurable and the
   defaults may not be what this user has.
2. **Dry-run installs** (`--dry-run`) and show the plan when the target is
   a real home directory. Never pass `--force` unless the user asked to
   replace an existing copy; a refusal means something is already there.
3. **Sync is two steps.** `skillferry sync <skill> --json` reports drift
   and exits 1 if any host differs. Only run `--apply` after the user has
   seen which files changed. Backups are taken automatically.
4. **Exit codes:** 0 clean, 1 needs attention (invalid, drift, doctor
   issues, refused overwrite), 2 usage error. Do not treat 1 from `sync`
   or `doctor` as a crash — read the output.
5. **Report stripped fields.** Installing into a host drops frontmatter
   keys that host does not use (for example Claude-only `model`). The CLI
   lists them; pass that on rather than hiding it.

## Common flows

```bash
skillferry hosts --json
skillferry list --source ./skills --all-hosts --json
skillferry validate ./skills/my-skill
skillferry install ./skills/my-skill --to claude-code,codex --dry-run
skillferry install ./skills/my-skill --to claude-code,codex
skillferry sync ./skills/my-skill --json          # drift report
skillferry sync ./skills/my-skill --apply         # fix it, backups first
skillferry rollback my-skill --host codex --list
skillferry rollback my-skill --host codex
skillferry doctor --all-hosts --json
skillferry export ./skills/my-skill --out my-skill.zip
skillferry describe ./skills/my-skill --json   # description audit, offline
```

## Fixing what doctor finds

- `invalid` — fix the source skill, then re-run `validate`. Common causes:
  name is not a lowercase slug or does not match the directory, missing or
  over-long description, a linked `references/` file that does not exist.
- `shadowed` — two copies of one name in scan order differ; the earlier
  wins. Ask the user which copy is current before deleting anything.
- `duplicate` — identical copies; harmless, but one of them will go stale.
- `oversized` — SKILL.md is estimated above the token limit. Move detail
  into `references/` and link to it; keep the body to the procedure.

## Config

Host paths live in `~/.config/skillferry/config.toml` (or `--config`):

```toml
[hosts]
claude-code = "~/.claude/skills"
codex = "~/dotfiles/codex-skills"
```

If a host directory looks wrong, fix the config rather than copying files
by hand — hand copies are exactly the drift this tool exists to prevent.
