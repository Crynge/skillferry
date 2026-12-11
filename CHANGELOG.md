# Changelog

All notable changes to skillferry are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `describe` command: an offline audit of a skill's `description` (missing,
  terse, over the 1024-character limit, no "use when…" trigger) — the text
  every host routes on. `--ai` optionally adds a rewrite suggestion from a
  model the user brings (`SKILLFERRY_LLM_API_KEY`, falling back to
  `OPENAI_API_KEY` for the default endpoint only; `SKILLFERRY_LLM_BASE_URL`,
  `SKILLFERRY_LLM_MODEL`, any OpenAI-compatible endpoint via stdlib
  `urllib`), and `--ollama` does the same with a local model and no key.
  No key means the full audit plus one "skipped" line, never an error; the
  suggestion is printed, never written. The core remains free, offline,
  dependency-free and key-free.

## [0.1.0] - 2026-12-11

### Added
- `hosts`, `list`, `validate`, `install`, `sync`, `rollback`, `doctor` and
  `export` commands for Agent Skills across Claude Code, Codex, Cursor and
  Gemini CLI, with configurable host directories (TOML config).
- Dependency-free YAML-subset frontmatter parser with clear errors for
  unsupported YAML, plus per-host frontmatter adaptation that reports every
  stripped field.
- sha256 content hashing and drift detection against the bytes each host
  should actually contain, so correct field-stripping never reads as drift.
- Timestamped backups before every destructive write, including rollback.
- `--json` on `hosts`, `list`, `validate`, `install`, `sync` and `doctor`;
  exit codes 0 clean / 1 needs attention / 2 usage.
- Bundled Agent Skill (`skills/skillferry/`) teaching an agent to drive the
  CLI, two example skills, and a sandbox demo that never touches real skill
  directories.
