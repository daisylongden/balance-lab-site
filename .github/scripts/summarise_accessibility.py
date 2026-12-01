#!/usr/bin/env python3
"""Turns the accessibility tool's raw results into a short, readable summary.

Reads the JSON report from pa11y-ci and writes a summary for the pull request.
It never fails the check: accessibility findings are a warning only for now.
"""
import json
import os
import sys
from collections import OrderedDict

report_path = sys.argv[1]
local = sys.argv[2].rstrip("/")  # the temporary address the pages were tested on
lines = []

try:
    with open(report_path, encoding="utf-8") as f:
        report = json.load(f)
except Exception as e:
    msg = f"The accessibility check could not run this time ({e.__class__.__name__}). This does not block the pull request."
    print(f"::warning title=Accessibility check::{msg}")
    report = None
    lines = ["## Accessibility check", "", msg]

if report is not None:
    total = 0
    lines = ["## Accessibility check (warning only)", ""]
    for url, issues in sorted(report.get("results", {}).items()):
        page = url.replace(local, "") or "/"
        grouped = OrderedDict()
        for issue in issues:
            message = issue.get("message") or str(issue)
            grouped.setdefault(message, []).append(issue.get("context") or "")
        total += sum(len(v) for v in grouped.values())
        if not grouped:
            lines.append(f"**{page}**: nothing found")
            continue
        lines.append(f"**{page}**: {sum(len(v) for v in grouped.values())} thing(s) to look at")
        lines.append("")
        for message, contexts in grouped.items():
            lines.append(f"- {message} ({len(contexts)} place(s))")
            for context in contexts[:3]:
                if context:
                    lines.append(f"  - `{' '.join(context.split())[:160]}`")
        lines.append("")
    pages = len(report.get("results", {}))
    if total:
        headline = (f"The accessibility check found {total} thing(s) to look at across {pages} page(s). "
                    "This is a warning only and does not block merging. Open the check's Summary for the list.")
        print(f"::warning title=Accessibility check::{headline}")
    else:
        headline = f"No accessibility problems found across {pages} page(s)."
        print(headline)
    lines.insert(2, headline)
    lines.insert(3, "")
    lines.append("_Tested against the WCAG 2 AA guidelines. An automated tool catches roughly a third of "
                 "accessibility problems, such as low colour contrast and missing labels. It can also raise false alarms._")

text = "\n".join(lines) + "\n"
print(text)
summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as f:
        f.write(text)
