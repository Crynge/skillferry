# Contributing

Thanks for looking. skillferry is deliberately small: Python standard
library only, a core that never touches the network or needs a
key, and it never executes a skill. Changes that keep
it that way are easy to merge.

## Setup

```bash
git clone https://github.com/Crynge/skillferry
cd skillferry
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 examples/demo.py
```

Python 3.11+. There is nothing to install.

## Ground rules

- **Tests use temporary directories, always.** No test may read or write a
  real `~/.claude`, `~/.codex`, `~/.cursor` or `~/.gemini`. Point a config
  file at a temp dir, the way `tests/test_skillferry.py` does.
- **Destructive writes back up first.** If your change can overwrite or
  delete a skill, it goes through the backup path in `operations.py` and a
  test proves the backup exists and restores.
- **No silent adaptation.** If frontmatter is stripped or changed, the CLI
  says so in text and in `--json`.
- **Exit codes stay meaningful:** 0 clean, 1 needs attention, 2 usage.
- **No new dependencies** without a discussion first, and no network calls
  in the core. Fetching skills from URLs is a non-goal (see the README FAQ).
  The one exception is `describe --ai`/`--ollama`: explicitly requested,
  the user's own key or local model, stdlib `urllib`, and never required
  for anything. Any change there must keep the no-key path complete and
  test the call through a fake transport — no test opens a socket or uses
  a real key.

## Adding a host

Add an entry to `HOSTS` in `src/skillferry/hosts.py`: key, label, default
directory, project directory, and the extra frontmatter fields that host
actually uses — with a link to that host's docs in the PR description, since
paths and fields change. Add a test that installs into it and checks the
adapted frontmatter, and a row in the README matrix.

## Pull requests

One change per PR, tests included, README/CHANGELOG updated when behaviour
changes. Say how you tested it. Small and honest beats big and hopeful.
