---
name: tests-before-merge
description: Run the full test suite before any merge; never merge on a red build
type: feedback
project: global
tags: [git, tests]
created: 2026-12-15
updated: 2026-12-15
---

Run the full test suite before any merge.

**Why:** a merge on a red build broke checkout for a day on 2026-03-02.
**How to apply:** before merging, run the suite and paste the summary line into the PR.
