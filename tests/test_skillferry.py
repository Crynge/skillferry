"""All tests run in temporary directories. Nothing here may touch a real
~/.claude, ~/.codex, ~/.cursor or ~/.gemini — every host path comes from a
config file written into the temp dir, and SKILLFERRY_CONFIG is pinned too.
"""
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skillferry.cli import main  # noqa: E402
from skillferry.frontmatter import (  # noqa: E402
    FrontmatterError, dump_frontmatter, parse_yaml_subset, split_frontmatter)
from skillferry.hosts import load_config, parse_host_list  # noqa: E402
from skillferry.operations import doctor, list_backups, sync_status  # noqa: E402
from skillferry.skill import discover, hash_directory, read_skill, validate  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def make_skill(root, name="demo-skill", body="# Demo\n\nDo the thing.\n", extra="", files=None):
    d = Path(root) / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A demo skill used in tests, long enough to pass.\n"
        f"{extra}---\n\n{body}", encoding="utf-8")
    for rel, content in (files or {}).items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return d


class FrontmatterTests(unittest.TestCase):
    def test_scalars_and_types(self):
        d = parse_yaml_subset("name: x\ncount: 3\nratio: 1.5\non: true\noff: false\n"
                              "nothing: null\nversion: 1.0.0\nquoted: \"a: b\"\n")
        self.assertEqual(d, {"name": "x", "count": 3, "ratio": 1.5, "on": True,
                             "off": False, "nothing": None, "version": "1.0.0",
                             "quoted": "a: b"})

    def test_lists_nested_and_blocks(self):
        d = parse_yaml_subset(
            "tags: [a, b, 'c, d']\ntools:\n  - Read\n  - Grep\n"
            "metadata:\n  owner: sam\n  level: 2\n"
            "folded: >\n  one two\n  three\nliteral: |\n  line1\n  line2\n")
        self.assertEqual(d["tags"], ["a", "b", "c, d"])
        self.assertEqual(d["tools"], ["Read", "Grep"])
        self.assertEqual(d["metadata"], {"owner": "sam", "level": 2})
        self.assertEqual(d["folded"], "one two three")
        self.assertEqual(d["literal"], "line1\nline2")

    def test_comments_and_errors(self):
        self.assertEqual(parse_yaml_subset("# hi\nname: x # trailing\n"), {"name": "x"})
        for bad in ("a: 1\na: 2\n", "a: &anchor 1\n", "  indented: 1\n", "not yaml at all\n"):
            with self.assertRaises(FrontmatterError):
                parse_yaml_subset(bad)
        with self.assertRaises(FrontmatterError):
            split_frontmatter("---\nname: x\nno closing fence\n")

    def test_round_trip_and_no_frontmatter(self):
        data = {"name": "x", "description": "has: colon", "tags": ["a", "b"],
                "metadata": {"k": "v"}, "flag": True, "n": 2}
        parsed, body = split_frontmatter(dump_frontmatter(data) + "\nBody.\n")
        self.assertEqual(parsed, data)
        self.assertEqual(body.strip(), "Body.")
        self.assertEqual(split_frontmatter("# plain\n"), ({}, "# plain\n"))


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_validation_catches_the_usual_breakage(self):
        good = make_skill(self.root, files={"references/a.md": "x"},
                          body="# D\n\nSee [a](references/a.md) and [web](https://example.com).\n")
        self.assertEqual(validate(read_skill(good)), [])
        cases = {
            "missing reference": make_skill(self.root / "a", body="# D\n\n[x](references/nope.md)\n"),
            "bad slug": None, "name mismatch": None, "short description": None,
        }
        d = self.root / "b" / "Bad_Name"; d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: Bad_Name\ndescription: Long enough description here.\n---\n\n# x\n")
        cases["bad slug"] = d
        d = make_skill(self.root / "c", name="other-name")
        d.rename(self.root / "c" / "renamed"); cases["name mismatch"] = self.root / "c" / "renamed"
        d = self.root / "e" / "tiny"; d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: tiny\ndescription: short\n---\n\n# x\n")
        cases["short description"] = d
        for label, path in cases.items():
            with self.subTest(label):
                self.assertTrue(validate(read_skill(path)), label)
        self.assertIn("missing SKILL.md", validate(read_skill(self.root / "empty"))[0]
                      if (self.root / "empty").mkdir() is None else "")

    def test_discovery_skips_hidden_and_hash_is_content_based(self):
        make_skill(self.root, "one"); make_skill(self.root, "two")
        make_skill(self.root / ".skillferry-backups", "one")
        self.assertEqual([s.name for s in discover(self.root)], ["one", "two"])
        before = hash_directory(self.root / "one")
        (self.root / "one" / "extra.md").write_text("x")
        self.assertNotEqual(before, hash_directory(self.root / "one"))

    def test_bundled_and_example_skills_are_valid(self):
        for path in (REPO / "skills" / "skillferry", REPO / "examples" / "code-review",
                     REPO / "examples" / "release-notes"):
            self.assertEqual(validate(read_skill(path)), [], path)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.hosts = {k: self.root / "hosts" / k
                      for k in ("claude-code", "codex", "cursor", "gemini")}
        self.config = self.root / "config.toml"
        self.config.write_text("[hosts]\n" + "\n".join(
            f'{k} = "{v}"' for k, v in self.hosts.items()) + "\n")
        os.environ["SKILLFERRY_CONFIG"] = str(self.config)
        self.skill = make_skill(
            self.root / "src", extra="allowed-tools: [Read]\nmodel: inherit\nglobs: ['*.py']\n",
            body="# Demo\n\nSee [a](references/a.md).\n",
            files={"references/a.md": "ref\n", "scripts/run.py": "print(1)\n"})

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--config", str(self.config), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_install_adapts_frontmatter_and_refuses_overwrite(self):
        (self.skill / "scripts" / "run.py").chmod(0o755)
        code, out, _ = self.run_cli("install", str(self.skill), "--to", "claude-code,codex",
                                    "--dry-run")
        self.assertEqual(code, 0); self.assertIn("nothing was written", out)
        self.assertFalse((self.hosts["codex"] / "demo-skill").exists())

        code, out, _ = self.run_cli("install", str(self.skill), "--to", "claude-code,codex,cursor")
        self.assertEqual(code, 0)
        claude = (self.hosts["claude-code"] / "demo-skill" / "SKILL.md").read_text()
        codex = (self.hosts["codex"] / "demo-skill" / "SKILL.md").read_text()
        cursor = (self.hosts["cursor"] / "demo-skill" / "SKILL.md").read_text()
        self.assertIn("model: inherit", claude); self.assertNotIn("globs", claude)
        self.assertIn("allowed-tools", codex); self.assertNotIn("model:", codex)
        self.assertIn("globs", cursor); self.assertNotIn("allowed-tools", cursor)
        self.assertIn("stripped fields", out)
        self.assertTrue(os.access(self.hosts["codex"] / "demo-skill" / "scripts" / "run.py",
                                  os.X_OK), "executable bit on skill scripts must survive")
        self.assertTrue((self.hosts["codex"] / "demo-skill" / "scripts" / "run.py").exists())

        code, _, err = self.run_cli("install", str(self.skill), "--to", "codex")
        self.assertEqual(code, 1); self.assertIn("--force", err)
        code, _, _ = self.run_cli("install", str(self.skill), "--to", "codex", "--force")
        self.assertEqual(code, 0)
        self.assertEqual(len(list_backups(self.hosts["codex"], "demo-skill")), 1)

    def test_adapted_install_is_not_forever_drifted(self):
        self.run_cli("install", str(self.skill), "--to", "all")
        code, out, _ = self.run_cli("sync", str(self.skill), "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(all(r["status"] == "in-sync" for r in json.loads(out)["hosts"]))

    def test_sync_drift_apply_backup_and_rollback(self):
        self.run_cli("install", str(self.skill), "--to", "codex")
        installed = self.hosts["codex"] / "demo-skill"
        (installed / "SKILL.md").write_text((installed / "SKILL.md").read_text() + "\nLocal edit.\n")
        (installed / "stray.md").write_text("host only\n")
        code, out, _ = self.run_cli("sync", str(self.skill), "--to", "codex,gemini", "--json")
        self.assertEqual(code, 1)
        rows = {r["host"]: r for r in json.loads(out)["hosts"]}
        self.assertEqual(rows["codex"]["status"], "drifted")
        self.assertEqual(rows["codex"]["changed"], ["SKILL.md"])
        self.assertEqual(rows["codex"]["removed"], ["stray.md"])
        self.assertEqual(rows["gemini"]["status"], "missing")

        code, _, _ = self.run_cli("sync", str(self.skill), "--to", "codex", "--apply")
        self.assertEqual(code, 0)
        self.assertNotIn("Local edit", (installed / "SKILL.md").read_text())
        self.assertFalse((installed / "stray.md").exists())
        backups = list_backups(self.hosts["codex"], "demo-skill")
        self.assertEqual(len(backups), 1)

        code, out, _ = self.run_cli("rollback", "demo-skill", "--host", "codex")
        self.assertEqual(code, 0)
        self.assertIn("Local edit", (installed / "SKILL.md").read_text())
        # The rollback backed up the synced copy too, so it is reversible.
        self.assertEqual(len(list_backups(self.hosts["codex"], "demo-skill")), 2)
        code, _, err = self.run_cli("rollback", "demo-skill", "--host", "codex",
                                    "--backup", "19990101-000000")
        self.assertEqual(code, 1); self.assertIn("available:", err)

    def test_list_doctor_and_export_json(self):
        self.run_cli("install", str(self.skill), "--to", "claude-code,codex")
        code, out, _ = self.run_cli("list", "--all-hosts", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)["skills"]), 2)
        # Same skill in two hosts is ferrying working, not a doctor issue.
        code, out, _ = self.run_cli("doctor", "--all-hosts", "--json")
        self.assertEqual(code, 0, out)

        zip_path = self.root / "demo.zip"
        self.assertEqual(self.run_cli("export", str(self.skill), "--out", str(zip_path))[0], 0)
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            manifest = json.loads(zf.read("demo-skill/skillferry.json"))
        self.assertIn("demo-skill/references/a.md", names)
        self.assertEqual(manifest["name"], "demo-skill")
        self.assertEqual(self.run_cli("export", str(self.skill), "--out", str(zip_path))[0], 1)
        folder = self.root / "out"
        self.assertEqual(self.run_cli("export", str(self.skill), "--out", str(folder))[0], 0)
        self.assertTrue((folder / "demo-skill" / "SKILL.md").exists())

    def test_doctor_finds_invalid_shadowed_duplicate_and_oversized(self):
        a, b = self.root / "a", self.root / "b"
        make_skill(a, "shared"); make_skill(b, "shared", body="# Different\n\nStale copy.\n")
        make_skill(a, "twice"); make_skill(b, "twice")
        make_skill(a, "huge", body="# Huge\n\n" + "word " * 4000)
        bad = a / "broken"; bad.mkdir(parents=True)
        (bad / "SKILL.md").write_text("---\nname: broken\n---\n\n# no description\n")
        report = doctor([("a", a), ("b", b)], max_tokens=500)
        kinds = {(i["kind"], i["skill"]) for i in report["issues"]}
        self.assertIn(("shadowed", "shared"), kinds)
        self.assertIn(("duplicate", "twice"), kinds)
        self.assertIn(("oversized", "huge"), kinds)
        self.assertIn(("invalid", "broken"), kinds)
        self.assertFalse(report["ok"])
        code, _, _ = self.run_cli("doctor", "--source", str(a), "--source", str(b),
                                  "--max-tokens", "500")
        self.assertEqual(code, 1)

    def test_config_forms_aliases_and_unknown_host(self):
        alt = self.root / "alt.toml"
        alt.write_text(f'[hosts.codex]\npath = "{self.root / "elsewhere"}"\n')
        self.assertEqual(load_config(alt).dir_for("codex"), self.root / "elsewhere")
        self.assertEqual(parse_host_list("claude, gemini-cli, claude"), ["claude-code", "gemini"])
        self.assertEqual(len(parse_host_list("all")), 4)
        code, _, err = self.run_cli("install", str(self.skill), "--to", "not-a-host")
        self.assertEqual(code, 1); self.assertIn("known hosts", err)
        code, out, _ = self.run_cli("hosts", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(all(h["configured"] for h in json.loads(out)["hosts"]))

    def test_validate_exit_codes(self):
        self.assertEqual(self.run_cli("validate", str(self.skill))[0], 0)
        self.assertEqual(self.run_cli("validate", str(self.root / "nothing"))[0], 1)
        rows = sync_status(read_skill(self.skill), ["gemini"], load_config(self.config))
        self.assertEqual(rows[0]["status"], "missing")


if __name__ == "__main__":
    unittest.main()
