---
name: brain
description: Use the user's second brain (~/brain) to recall or store memory. Use whenever the user asks what we decided, how something works in one of their projects, where something lives, "do you remember", "remember this", "save this", "note that", or starts/ends a session with work to hand off; also before answering any question about the user's preferences or projects. Not for general knowledge unrelated to the user's work.
---

# Second brain

`brain` is a zero-model-call CLI over `~/brain` (git-versioned markdown). Schema: `~/brain/AGENTS.md`.

## Recall (index first, files second)

```bash
brain ask "<question in plain words>"            # one cited section, ~100 ms
brain ask -f 2 "<question that spans two files>"
brain ask -p <project> "<question>"              # force a project (default: from the cwd)
brain show <ref>                                 # a ref from "Other candidates", e.g. path#L42
```

- Answer from the evidence and cite its path. Read further only if the evidence does not answer.
- `confidence: none/low` means the brain doesn't know: say so, or ask the user. Don't guess.
- Memory is a hint: verify against the repo before acting on a remembered fact.

For the user, `brain ui` opens a local rings map of everything (apps, routines, agents, docs, skills); its Guide button has the details.

## Store

```bash
brain save --name <kebab-name> --type <user|feedback|project|reference> \
  --desc "<one line, < 150 chars>" [--project <name|global>] [--tags a,b] <<'EOF'
<the fact>

**Why:** <reason / incident>
**How to apply:** <what changes for future work>
EOF
```

- Re-saving an existing name updates it (`--append` to add). The index line, log entry and git commit happen in the same step.
- One fact per note, English, absolute dates, no secrets. `user` notes are always global.
- Projects are listed in `~/brain/brain.json` and in `~/brain/index.md`.

## Hand off work

```bash
brain handoff new --project <p> --title "<what>" <<'EOF'
## Done
## Failed / dead ends
## Open
## Next step
EOF
brain handoff list
brain handoff claim <id>        # exactly once; prints the handoff
brain handoff done <id> --note "<outcome>"
```

## Maintain

`brain lint` (index drift, frontmatter, dead links, stale notes) · `brain sync` (commit, pull, push) · `brain log`
