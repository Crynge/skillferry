"""The optional bring-your-own-key path, and proof the core needs no key.

No test here opens a socket: the transport is a fake that records what
*would* have been sent, keys are obvious placeholders, and the no-key
tests patch ``urlopen`` to explode so "skipped" cannot quietly mean
"called anyway". Skills live in temp directories, as everywhere else.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skillferry.cli import main  # noqa: E402
from skillferry.describe import audit_description, suggest_description  # noqa: E402
from skillferry.llm import LLMError, chat, resolve_llm_config  # noqa: E402
from skillferry.skill import read_skill  # noqa: E402

GOOD = ("Review a diff for correctness and test gaps. "
        "Use when asked to review a pull request or patch.")
LLM_ENV = ("SKILLFERRY_LLM_API_KEY", "SKILLFERRY_LLM_BASE_URL",
           "SKILLFERRY_LLM_MODEL", "OPENAI_API_KEY")


def make_skill(root, description=GOOD, body="# Review\n\nRead the whole diff first.\n"):
    d = Path(root) / "demo-skill"
    (d / "references").mkdir(parents=True)
    (d / "references" / "checklist.md").write_text("REFERENCE-CONTENTS\n")
    front = "---\nname: demo-skill\n"
    if description is not None:
        front += f"description: {description}\n"
    (d / "SKILL.md").write_text(f"{front}---\n\n{body}", encoding="utf-8")
    return d


def fake_transport(reply="A better description. Use when reviewing a diff."):
    calls = []

    def transport(url, headers, payload, timeout):
        calls.append({"url": url, "headers": headers, "payload": payload})
        return {"choices": [{"message": {"content": reply}}]}

    return transport, calls


class DescribeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # A developer's real keys/config must never leak into a test run.
        env = {k: v for k, v in os.environ.items() if k not in LLM_ENV}
        env["SKILLFERRY_CONFIG"] = str(Path(self.tmp.name) / "no-config.toml")
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(list(argv))
        return code, out.getvalue()

    # -- the offline audit ------------------------------------------------
    def test_audit_flags_missing_terse_triggerless_and_overlong(self):
        root = Path(self.tmp.name)
        self.assertEqual(audit_description(read_skill(make_skill(root / "a"))), [])
        self.assertIn("no description",
                      audit_description(read_skill(make_skill(root / "b", None)))[0])
        terse = audit_description(read_skill(make_skill(root / "c", "Reviews code.")))
        self.assertTrue(any("terse" in i for i in terse), terse)
        self.assertTrue(any("when to use it" in i for i in terse), terse)
        long = audit_description(read_skill(
            make_skill(root / "d", "Use when " + "x" * 1100)))
        self.assertTrue(any("max 1024" in i for i in long), long)

    def test_describe_without_ai_flag_says_nothing_about_keys(self):
        skill = make_skill(self.tmp.name)
        with mock.patch("urllib.request.urlopen",
                        side_effect=AssertionError("network touched")):
            code, out = self.run_cli("describe", str(skill))
        self.assertEqual(code, 0)
        self.assertIn("no issues found offline", out)
        self.assertNotIn("API key", out)  # no nagging, ever

    def test_ai_without_a_key_is_one_line_and_not_an_error(self):
        skill = make_skill(self.tmp.name)
        with mock.patch("urllib.request.urlopen",
                        side_effect=AssertionError("network touched")):
            code, out = self.run_cli("describe", str(skill), "--ai")
            jcode, jout = self.run_cli("describe", str(skill), "--ai", "--json")
        self.assertEqual(code, 0)  # exit code is about the skill, not the key
        skipped = [l for l in out.splitlines() if "skipped" in l]
        self.assertEqual(len(skipped), 1, out)
        self.assertIn("SKILLFERRY_LLM_API_KEY", skipped[0])
        payload = json.loads(jout)
        self.assertEqual((jcode, payload["ai"]["status"], payload["issues"]),
                         (0, "skipped-no-key", []))

    # -- configuration ----------------------------------------------------
    def test_key_resolution_and_no_ambient_key_to_other_providers(self):
        self.assertFalse(resolve_llm_config({}).configured)
        self.assertEqual(resolve_llm_config({"OPENAI_API_KEY": "sk-placeholder"}).api_key,
                         "sk-placeholder")
        both = resolve_llm_config({"SKILLFERRY_LLM_API_KEY": "sk-mine",
                                   "OPENAI_API_KEY": "sk-ambient",
                                   "SKILLFERRY_LLM_MODEL": "some-model"})
        self.assertEqual((both.api_key, both.model), ("sk-mine", "some-model"))
        # A custom base URL must not inherit an ambient OpenAI key.
        custom = resolve_llm_config({"SKILLFERRY_LLM_BASE_URL": "https://llm.example/v1/",
                                     "OPENAI_API_KEY": "sk-ambient"})
        self.assertEqual(custom.base_url, "https://llm.example/v1")
        self.assertFalse(custom.configured)

    def test_ollama_needs_no_key_and_sends_no_auth_header(self):
        for config in (resolve_llm_config({}, ollama=True),
                       resolve_llm_config(
                           {"SKILLFERRY_LLM_BASE_URL": "http://localhost:11434/v1",
                            "OPENAI_API_KEY": "sk-ambient"})):
            self.assertEqual(config.provider, "ollama")
            self.assertTrue(config.configured)
            self.assertIsNone(config.api_key)
            transport, calls = fake_transport()
            chat(config, [{"role": "user", "content": "hi"}], transport=transport)
            self.assertEqual(calls[0]["headers"], {})
            self.assertTrue(calls[0]["url"].endswith("/v1/chat/completions"))

    # -- the call itself, through a fake ----------------------------------
    def test_suggestion_sends_body_and_file_names_but_not_file_contents(self):
        skill = read_skill(make_skill(self.tmp.name, "Reviews code."))
        config = resolve_llm_config({"SKILLFERRY_LLM_API_KEY": "sk-placeholder",
                                     "SKILLFERRY_LLM_MODEL": "test-model"})
        transport, calls = fake_transport('```\n"Review a diff.\nUse when asked."\n```')
        suggestion = suggest_description(skill, config, transport=transport)
        self.assertEqual(suggestion, "Review a diff. Use when asked.")  # unwrapped
        call = calls[0]
        self.assertEqual(call["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(call["headers"]["Authorization"], "Bearer sk-placeholder")
        self.assertEqual(call["payload"]["model"], "test-model")
        sent = json.dumps(call["payload"])
        self.assertIn("Read the whole diff first", sent)
        self.assertIn("references/checklist.md", sent)
        self.assertNotIn("REFERENCE-CONTENTS", sent)

    def test_malformed_and_empty_responses_are_clean_errors(self):
        config = resolve_llm_config({"SKILLFERRY_LLM_API_KEY": "sk-placeholder"})
        for body in ({}, {"choices": []},
                     {"choices": [{"message": {"content": "  "}}]}):
            with self.assertRaises(LLMError):
                chat(config, [], transport=lambda *a, b=body: b)

    def test_cli_ai_prints_suggestion_writes_nothing_and_hides_the_key(self):
        skill = make_skill(self.tmp.name, "Reviews code.")
        before = (skill / "SKILL.md").read_bytes()
        os.environ["SKILLFERRY_LLM_API_KEY"] = "sk-placeholder-not-real"
        transport, _ = fake_transport()
        with mock.patch("skillferry.llm._urllib_transport", transport):
            code, out = self.run_cli("describe", str(skill), "--ai", "--json")
        payload = json.loads(out)
        self.assertEqual(code, 1)  # the terse description still needs attention
        self.assertEqual(payload["ai"]["status"], "ok")
        self.assertIn("Use when reviewing", payload["ai"]["suggestion"])
        self.assertNotIn("sk-placeholder", out)
        self.assertEqual((skill / "SKILL.md").read_bytes(), before)

    def test_cli_ollama_and_a_dead_endpoint_keeps_the_audit(self):
        skill = make_skill(self.tmp.name)
        transport, calls = fake_transport()
        with mock.patch("skillferry.llm._urllib_transport", transport):
            code, out = self.run_cli("describe", str(skill), "--ollama")
        self.assertEqual(code, 0)
        self.assertIn("not written", out)
        self.assertIn("localhost:11434", calls[0]["url"])

        def dead(*args):
            raise LLMError("could not reach the LLM endpoint (refused)")

        with mock.patch("skillferry.llm._urllib_transport", dead):
            code, out = self.run_cli("describe", str(skill), "--ollama")
        self.assertEqual(code, 1)
        self.assertIn("no issues found offline", out)  # audit survives
        self.assertIn("AI suggestion failed", out)


if __name__ == "__main__":
    unittest.main()
