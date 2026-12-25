# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize one macOS gpu-host log. Stop display analysis at the first device loss."""
import re
import sys
from pathlib import Path

lines = Path(sys.argv[1]).read_text(errors="replace").splitlines()
stats = [s for s in lines if "degradation counts:" in s]
if stats:
    print("Last cumulative counters (can include post-loss work)")
    for item in stats[-1].split("degradation counts:")[-1].split(","):
        if item.strip().startswith(("rt-import", "rt-copied-", "rt-shared-", "rt-shape-",
                                    "rt-fills-", "rt-downloads-", "rt-idle-", "rt-private-",
                                    "rt-unsubmitted-", "rt-held-", "rt-texture-block-")):
            print(item.strip())
frames, hints, hz = [], [], []
for n, line in enumerate(lines, 1):
    if "was lost at" in line:
        print("First loss", n, line[:180])
        break
    if m := re.search(r"live refresh ([.0-9]+) Hz", line):
        hz.append((n, float(m[1])))
    if m := re.search(r"(\d+) frames to the app in ([\d.]+) s \((\d+) presents asked, (\d+) released, (\d+) dropped, (\d+) waits", line):
        frames.append(tuple(map(float, m.groups())))
    if m := re.search(r"took ([\d.]+) ms from swap to picture at the median \(longest ([\d.]+)", line):
        hints.append((n, float(m[1]), float(m[2])))
print("Refresh (log line, Hz)", hz)
print("Display windows", len(frames), "sent/sec/asked/released/dropped/waits (sums)", [round(sum(c), 3) for c in zip(*frames)])
if hints:
    print("Hint windows, min/max median, max longest, windows >=15 ms", len(hints),
          min(x[1] for x in hints), max(x[1] for x in hints), max(x[2] for x in hints),
          sum(x[2] >= 15 for x in hints))
    print("Longest windows (line, median, longest)", sorted(hints, key=lambda x: -x[2])[:6])
