# skillferry

**Write an Agent Skill once. Ferry it everywhere.**

Agent Skills — a directory with a `SKILL.md`, plus optional `scripts/`,
`references/` and `assets/` — are the format everyone converged on. The
copies didn't converge. Your best code-review skill lives in Claude Code,
a three-week-old version lives in Codex, Cursor has the one you edited by
hand at 1am, and nobody knows which is current.

skillferry installs, syncs, validates and exports skills across **Claude
Code, Codex, Cursor and Gemini CLI** from one source directory. It hashes
content (sha256), shows you drift file by file, backs up before it
overwrites anything, and can roll back. Python standard library only, no
marketplace, it never executes a skill, and the core never touches the
network — free, offline, no key. One optional extra can use a model you
bring yourself; see [Free, and bring your own key](#free-and-bring-your-own-key).

**For whom:** anyone using more than one coding agent, teams keeping skills
in a repo, and agents themselves — `list`, `sync`, `doctor`, `hosts`,
`validate` and `describe` all speak `--json`, and a bundled skill at
[`skills/skillferry/`](skills/skillferry/SKILL.md) teaches an agent to drive
the CLI safely.

## Quick start

Requires Python 3.11+. From a clone:

```bash
git clone https://github.com/Crynge/skillferry
cd skillferry
pip install -e .          # or skip this and use: PYTHONPATH=src python3 -m skillferry

skillferry hosts                              # see exactly which dirs will be touched
skillferry validate examples/
skillferry install examples/code-review --to claude-code,codex,cursor --dry-run
skillferry install examples/code-review --to claude-code,codex,cursor
skillferry sync examples/code-review          # drift report; --apply to fix
skillferry doctor --all-hosts
```

Want to see the whole loop without touching your real skill directories?
`python3 examples/demo.py` runs install → hand-edit → drift → sync →
rollback listing → doctor → export in a throwaway sandbox.

### What it looks like

Real output from the demo skill in this repo (host paths pointed at a
sandbox via config, which is also how you'd test your own setup):

```console
$ skillferry install examples/code-review --to claude-code,codex,cursor
installed      claude-code  /tmp/sf-demo/claude/code-review
installed      codex        /tmp/sf-demo/codex/code-review
               stripped fields this host does not use: model
installed      cursor       /tmp/sf-demo/cursor/code-review
               stripped fields this host does not use: allowed-tools, model

$ skillferry sync examples/code-review --to claude-code,codex,cursor
in-sync    claude-code  /tmp/sf-demo/claude/code-review
drifted    codex        /tmp/sf-demo/codex/code-review
           changed: SKILL.md
in-sync    cursor       /tmp/sf-demo/cursor/code-review

1 host(s) need attention. Re-run with --apply to sync (backups are taken first).
```

That `sync` exits 1, so CI can fail when a committed skill and an installed
copy disagree.

## How it treats your files

- **Refuses to overwrite** an existing copy without `--force`, and checks
  every target before writing any — no half-finished multi-host installs.
- **Backs up first, always.** `install --force`, `sync --apply` and even
  `rollback` itself save a timestamped copy to
  `<host skills dir>/.skillferry-backups/<skill>/<timestamp>/`, so a
  rollback is reversible and backups survive deleting your config.
- **Adapts frontmatter, never the body.** Each host gets the common fields
  plus its own; anything else is stripped and *reported*, never silently
  dropped and never invented.
- **Hashes what should be there.** Sync compares a host copy against the
  adapted bytes for that host — otherwise a skill whose Claude-only
  `model` field was correctly stripped for Codex would report drift forever.
- **No network in the core, no execution ever.** skillferry reads
  directories and copies files; the single exception is a rewrite
  suggestion you explicitly ask for with `describe --ai`. Installing a
  skill you don't trust is still your decision; read it first, especially
  `scripts/`.

## Free, and bring your own key

skillferry is MIT and free of cost, full stop: no account, no telemetry, no
bundled API key, no paid service, and not one runtime dependency.
`hosts`, `list`, `validate`, `install`, `sync`, `rollback`, `doctor`,
`export` and the `describe` audit are deterministic file work — they run
offline, with no key, and they are the whole tool. Nothing is held back
for a paid tier because there isn't one.

There is exactly one job here a model genuinely does better than a rule.
Every host decides whether to load a skill from its `description` alone,
before reading a word of the body. `validate` can check the text exists
and fits; no deterministic check can tell whether it says what the skill
does, when to reach for it, or whether it still matches a body that has
grown since. So `describe` audits the description offline (missing, terse,
over the 1024-character limit, no "use when…" trigger), and **only** if you
add `--ai` does it ask a model *you* configured for a rewrite:

```bash
skillferry describe examples/code-review            # offline audit, always
skillferry describe examples/code-review --ai       # + rewrite from your key
skillferry describe examples/code-review --ollama   # + rewrite, local model
```

| Variable | Meaning |
|---|---|
| `SKILLFERRY_LLM_API_KEY` | Your key. Falls back to `OPENAI_API_KEY` — but only with the default OpenAI endpoint, so an ambient OpenAI key is never sent to some other provider you pointed at |
| `SKILLFERRY_LLM_BASE_URL` | Any OpenAI-compatible endpoint (default `https://api.openai.com/v1`) |
| `SKILLFERRY_LLM_MODEL` | Model name (default `gpt-4o-mini`; `llama3.2` for Ollama) |

`--ollama` (or a base URL on port 11434) talks to a local
[Ollama](https://ollama.com) instead: no key needed, no `Authorization`
header sent, nothing leaves your machine, and it costs nothing either.

**No key is not an error and not a degraded mode.** The audit runs in full,
the suggestion is skipped with one line, and the exit code still describes
your skill, not your wallet:

```console
$ skillferry describe examples/code-review --ai
code-review  (145 character description)
  Review a diff for correctness, security and test gaps before it merges. Use when asked to review a pull request, a patch, or uncommitted changes.
  no issues found offline
AI suggestion skipped: no API key set (SKILLFERRY_LLM_API_KEY or OPENAI_API_KEY) — the audit above is the full offline check; --ollama uses a local model instead.
```

Without `--ai`/`--ollama` the subject never comes up at all. What an AI call
sends, exactly: the skill name, its current description, the *names* (not
contents) of its supporting files, and up to 12,000 characters of the
`SKILL.md` body — via one standard-library `urllib` POST, no SDK. The
suggestion is printed and **never written**: editing `SKILL.md` stays a
human act with a diff in front of you, same as everywhere else here. If the
endpoint is down, you still get the audit and a plain error line. Whatever
the model costs is between you and your provider; skillferry takes no cut
and sees no key but the one in your own environment.

---

## Advanced

### Hosts and defaults

These are defaults, not gospel — hosts move things, people relocate
dotfiles, and project-level skill directories exist too. Run
`skillferry hosts` to see what will actually be used, and override anything
in config.

| Host | Default user directory | Project directory | Extra frontmatter kept |
|---|---|---|---|
| `claude-code` | `~/.claude/skills` | `.claude/skills` | `allowed-tools`, `model`, `disable-model-invocation`, `user-invocable`, `context`, `agent` |
| `codex` | `~/.codex/skills` | `.codex/skills` | `allowed-tools` |
| `cursor` | `~/.cursor/skills` | `.cursor/skills` | `globs`, `always-apply` |
| `gemini` | `~/.gemini/skills` | `.gemini/skills` | — |

Common fields kept everywhere: `name`, `description`, `license`,
`version`, `author`, `tags`, `metadata`. Aliases: `claude`, `gemini-cli`,
`openai-codex`. `--to all` means all four.

To target a project directory, point a host at it in a project-local config
and pass `--config` — that keeps project and user installs from surprising
each other.

### Configuration

`--config PATH`, else `$SKILLFERRY_CONFIG`, else
`~/.config/skillferry/config.toml` if it exists. Both forms work:

```toml
[hosts]
claude-code = "~/.claude/skills"
cursor = "~/dotfiles/cursor-skills"

[hosts.codex]
path = "~/dotfiles/codex-skills"
```

### CLI reference

| Command | What it does |
|---|---|
| `hosts [--json]` | Host directories in effect, where each came from, whether it exists |
| `list [--source DIR]… [--host H,…] [--all-hosts] [--json]` | Skills found, with token estimate, file count, hash and problems |
| `validate PATH… [--json]` | Slug name matching the directory, description present and 10–1024 chars, non-empty body, linked files exist |
| `install SKILL --to H,… [--force] [--dry-run] [--json]` | Adapted copy into each host, supporting files included |
| `sync SKILL [--to H,…] [--apply] [--json]` | Per-host `in-sync` / `drifted` / `missing` with changed, source-only and host-only files |
| `rollback NAME --host H [--backup STAMP] [--list]` | Restore the most recent (or a named) backup |
| `doctor [--source DIR]… [--all-hosts] [--max-tokens N] [--json]` | Invalid, duplicate, shadowed and oversized skills |
| `export SKILL --out PATH[.zip] [--force]` | Portable folder or zip, source bytes, with a `skillferry.json` manifest |
| `describe SKILL [--ai] [--ollama] [--json]` | Offline description audit; `--ai`/`--ollama` adds a printed-never-written rewrite from your own model |

**Exit codes:** `0` clean success · `1` something needs attention (invalid
skill, drift, doctor issues, refused overwrite, unknown host) · `2` usage
error. `1` from `sync` or `doctor` is a finding, not a crash.

**Doctor, precisely.** Locations are scanned in the order you give them and
earlier ones win: a later copy of the same name that differs is *shadowed*
(the classic stale-project-skill bug), an identical one is a *duplicate*.
The same skill in two different hosts is neither — that's ferrying working;
use `sync` to compare those. *Oversized* uses a ~4-characters-per-token
estimate of `SKILL.md` (default limit 5000). It is an estimate for spotting
bloat, not a tokenizer; expect ±25%.

**Frontmatter parsing.** No YAML dependency: skillferry ships a small,
tested parser for the subset SKILL.md actually uses — scalars, quoted
strings, inline and block lists, one level of nested mapping, `|`/`>` block
scalars, comments. Anchors, tags and inline mappings raise a clear error
with a line number instead of being misread.

### Architecture

```
src/skillferry/
  frontmatter.py  YAML-subset parser + serialiser (round-trip tested)
  hosts.py        host matrix, aliases, TOML config (tomllib)
  skill.py        discovery, validation, sha256 hashing, per-host adaptation
  operations.py   install / sync / backup / rollback / doctor / export
  describe.py     offline description audit + the optional rewrite prompt
  llm.py          bring-your-own-key, OpenAI-compatible/Ollama, stdlib urllib
  cli.py          argparse CLI, --json, exit codes
skills/skillferry/  bundled Agent Skill for driving the CLI
examples/           two sample skills + sandbox demo.py
tests/              unittest suite; temp dirs only, real skill dirs never touched
```

Every write goes through one function, and every destructive write takes a
backup first. That is the whole safety story, and it fits in one file you
can read in ten minutes.

### FAQ

**Is my source directory the truth, or can a host copy win?**
The source is the truth; `sync --apply` writes source → hosts. If you
improved a skill inside a host, copy it back to your source repo first —
deliberately, with a diff in front of you. Bidirectional sync that guesses
which edit you meant is how skills get silently reverted.

**Why did a field disappear in Codex?**
It was a field that host doesn't use (see the matrix). The install output
names every stripped field, and your source keeps it, so Claude Code still
gets it.

**Does it fetch skills from GitHub or a registry?**
No, and that's a non-goal, not a missing feature. Clone or copy a skill
yourself, read it, then ferry it. A tool that downloads and installs
instructions for your agent sight-unseen is a supply-chain hole with nice UX.

**Does it run skill scripts to check they work?**
Never. Validation is structural: frontmatter, references, size.

**Do I need an API key?**
No. Every command works offline without one, and `describe` without `--ai`
never mentions keys. A key (or a local Ollama) buys exactly one extra: a
suggested description rewrite, printed for you to accept or ignore.

**My host uses a different path / a new host appeared.**
Paths: config, above. New hosts are a few lines in `hosts.py` — a default
directory and the extra fields to keep. PRs welcome; see
[CONTRIBUTING.md](CONTRIBUTING.md).

**What if two skills in one directory claim the same name?**
`doctor` flags it, and validation requires the name to match the directory,
which prevents most of it.

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 examples/demo.py
```

No dependencies to install, for the tool or the tests.

## License

MIT © 2026 Sameer Alam. See [LICENSE](LICENSE).
