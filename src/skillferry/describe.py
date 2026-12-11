"""Auditing a skill description, and optionally drafting a better one.

Why this is the one place a model earns its keep: every host decides
whether to load a skill from its ``description`` alone, before reading a
word of the body. ``validate`` can check that the text exists and fits,
but no deterministic rule can tell whether it says what the skill does,
when to reach for it, or whether it still matches a body that has grown
since it was written. That is a reading-and-rewriting job.

So ``describe`` always runs the offline audit below — the full check, no
key, no network — and only on an explicit ``--ai``/``--ollama`` asks a
model the user configured for a rewrite. The suggestion is printed, never
written: editing SKILL.md stays a human act with a diff in front of them,
same as everywhere else in this tool.
"""

from __future__ import annotations

import re

from .llm import LLMConfig, Transport, chat
from .skill import MAX_DESCRIPTION, MIN_DESCRIPTION, Skill

# A description that never says when to load the skill leaves the host
# guessing. These are cues, not a style law — the audit says so.
_TRIGGER_RE = re.compile(
    r"\b(use when|use for|use this|when|whenever|asked|before|after)\b",
    re.IGNORECASE)
SHORT_DESCRIPTION = 40
#: Body characters sent to a model. Enough to describe any sane skill,
#: bounded so an oversized SKILL.md cannot quietly run up a bill.
MAX_BODY_CHARS = 12_000


def audit_description(skill: Skill) -> list[str]:
    """Deterministic description problems; empty means nothing to flag."""
    desc = skill.description.strip()
    if not desc:
        return ["no description — hosts route on this text alone, so the "
                "skill will effectively never be loaded"]
    issues: list[str] = []
    if len(desc) < MIN_DESCRIPTION:
        issues.append(f"only {len(desc)} characters (minimum {MIN_DESCRIPTION}); "
                      "say what it does and when to use it")
    elif len(desc) < SHORT_DESCRIPTION:
        issues.append(f"only {len(desc)} characters — probably too terse to "
                      "say both what it does and when to use it")
    if len(desc) > MAX_DESCRIPTION:
        issues.append(f"{len(desc)} characters (max {MAX_DESCRIPTION}); "
                      "hosts may truncate or reject it — move detail into the body")
    if "\n" in desc:
        issues.append("contains line breaks; hosts expect one paragraph")
    if not _TRIGGER_RE.search(desc):
        issues.append("never says when to use it (no 'use when…' / 'when…' cue), "
                      "so the host has to guess the trigger")
    return issues


def _clean(text: str) -> str:
    """Strip the wrapping models add anyway: fences, quotes, line breaks."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", text).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return re.sub(r"\s+", " ", text)


def suggest_description(skill: Skill, config: LLMConfig,
                        transport: Transport | None = None) -> str:
    """Ask the configured model for a rewrite. Returns text; writes nothing.

    What leaves the machine, exactly: the skill name, its current
    description, the names (not contents) of its supporting files, and
    up to ``MAX_BODY_CHARS`` of the SKILL.md body.
    """
    body = skill.body.strip()
    truncated = len(body) > MAX_BODY_CHARS
    files = [str(p.relative_to(skill.path)) for p in skill.files()
             if p.name != "SKILL.md"]
    system = (
        "You rewrite the `description` frontmatter field of an Agent Skill. "
        "Coding agents decide whether to load a skill from this text alone, "
        "so it must say what the skill does and when to use it, in that "
        f"order, in one paragraph of at most {MAX_DESCRIPTION} characters, "
        "third person, no marketing. Use only facts present in the skill; "
        "invent no capabilities, tools or claims. Reply with the "
        "description text only — no preamble, quotes or markdown.")
    user = (f"Skill name: {skill.name}\n"
            f"Current description: {skill.description.strip() or '(none)'}\n"
            f"Supporting files: {', '.join(files) or '(none)'}\n\n"
            f"SKILL.md body{' (truncated)' if truncated else ''}:\n"
            f"{body[:MAX_BODY_CHARS] or '(empty)'}")
    return _clean(chat(config,
                       [{"role": "system", "content": system},
                        {"role": "user", "content": user}],
                       transport=transport))
