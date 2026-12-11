#!/usr/bin/env python3
"""Summarise a unified diff from stdin: files, additions, deletions."""
import sys
from collections import OrderedDict

stats = OrderedDict()
current = None
for line in sys.stdin:
    if line.startswith("+++ b/"):
        current = line[6:].strip()
        stats.setdefault(current, [0, 0])
    elif current and line.startswith("+") and not line.startswith("+++"):
        stats[current][0] += 1
    elif current and line.startswith("-") and not line.startswith("---"):
        stats[current][1] += 1
for path, (added, removed) in stats.items():
    print(f"{path}: +{added} -{removed}")
print(f"{len(stats)} file(s) changed")
