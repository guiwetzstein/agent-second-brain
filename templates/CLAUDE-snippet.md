## Second brain (`{BRAIN}`)

My memory across projects, agents and machines lives in `{BRAIN}` (plain markdown + git).
Its top index is loaded here; everything else is looked up, not loaded:

@{BRAIN}/index.md

- **Index first, files second.** For a question about me, my projects or past decisions, run
  `brain ask "<question>"` before opening files. It scores the indexes, map and heading catalog
  without opening anything, then returns one cited section. Open more (`brain show <ref>`) only
  if that evidence is not enough; `-f 2` opens two files when the question spans files.
- **Memory is a hint.** For a question, answer from the evidence and cite its path and date;
  don't open more files to double-check. Before *changing* code or docs because of a remembered
  fact, check the repo first; reviewed repo docs win over brain notes. Fix a note you find wrong.
- **Save durable facts in the brain** with `brain save --name … --type … --desc "…" [--project …]`
  (it writes the note and its index line in one step), not in the per-project memory folder
  under `~/.claude/projects/`. One fact per note, absolute dates, no secrets.
- **Handoffs:** with work left open at the end of a session, `brain handoff new --project <p>
  --title "…"` (done / failed / open / next step). At the start of one, `brain handoff list`, then
  `brain handoff claim <id>` before working on it.
- Schema and rules: `{BRAIN}/AGENTS.md`.
