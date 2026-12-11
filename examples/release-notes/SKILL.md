---
name: release-notes
description: Turn a range of commits into user-facing release notes grouped by impact. Use when cutting a release or asked what changed since a tag.
license: MIT
version: 1.0.0
tags:
  - release
  - writing
---

# Release notes

Group by what a user feels, not by which folder changed: **New**,
**Fixed**, **Changed**, **Removed**. One line per change, written as an
outcome ("exports no longer truncate long names"), not as an
implementation ("refactored the exporter").

Call out anything that needs action — migrations, renamed flags, dropped
support — at the top, before the good news. Link the commit or PR for
every line so a reader can check you.
