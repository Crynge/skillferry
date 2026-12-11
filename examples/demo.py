#!/usr/bin/env python3
"""End-to-end demo in a throwaway directory — your real skill dirs are
never touched. Run from the repo root:

    python3 examples/demo.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(REPO / "src")}


def run(config, *argv, expect=(0,)):
    print(f"\n$ skillferry {' '.join(argv)}")
    proc = subprocess.run([sys.executable, "-m", "skillferry", "--config", str(config), *argv],
                          env=ENV, text=True, capture_output=True)
    print((proc.stdout + proc.stderr).rstrip())
    if proc.returncode not in expect:
        raise SystemExit(f"unexpected exit code {proc.returncode} for {argv}")
    return proc


def main():
    with tempfile.TemporaryDirectory(prefix="skillferry-demo-") as tmp:
        root = Path(tmp)
        config = root / "config.toml"
        config.write_text("[hosts]\n" + "\n".join(
            f'{k} = "{root / k}"' for k in ("claude-code", "codex", "cursor", "gemini")) + "\n")
        skill = REPO / "examples" / "code-review"
        print(f"demo sandbox: {root}  (deleted on exit)")
        run(config, "validate", str(REPO / "examples"))
        run(config, "install", str(skill), "--to", "claude-code,codex,cursor", "--dry-run")
        run(config, "install", str(skill), "--to", "claude-code,codex,cursor")
        run(config, "list", "--all-hosts")
        print("\n--- someone edits the Codex copy by hand ---")
        installed = root / "codex" / "code-review" / "SKILL.md"
        installed.write_text(installed.read_text() + "\nA local tweak nobody else has.\n")
        run(config, "sync", str(skill), "--to", "claude-code,codex,cursor", expect=(1,))
        run(config, "sync", str(skill), "--to", "claude-code,codex,cursor", "--apply")
        run(config, "rollback", "code-review", "--host", "codex", "--list")
        run(config, "doctor", "--all-hosts")
        run(config, "export", str(skill), "--out", str(root / "code-review.zip"))
        print("\ndemo finished cleanly")


if __name__ == "__main__":
    main()
