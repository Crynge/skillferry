---
name: code-review
description: Review a diff for correctness, security and test gaps before it merges. Use when asked to review a pull request, a patch, or uncommitted changes.
license: MIT
version: 1.0.0
tags: [review, quality]
allowed-tools: [Read, Grep, Bash]
model: inherit
---

# Code review

Read the whole diff before commenting on any of it. Then work through
[the checklist](references/checklist.md) in order — correctness first,
style last, and never the other way round.

For each finding give the file, the line, what breaks, and the smallest
fix. If nothing breaks, say so plainly instead of inventing nitpicks.

`scripts/diffstat.py` prints a quick per-file summary of a unified diff
read from stdin, which is a good way to size a change before reading it.
