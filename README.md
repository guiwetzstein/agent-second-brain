# agent-second-brain

**A second brain for AI coding agents: plain markdown + git, zero model calls.**
Works with Claude Code, Codex, Gemini and any agent that reads an `AGENTS.md`-style rules file.

Your agents forget everything between sessions, and every machine and tool keeps its own scattered
memory. `agent-second-brain` gives them one shared memory: a folder of markdown notes in git, and a
small CLI, `brain`, that agents use to look things up, save facts and hand work to each other.

- **Index first, files second.** Agents load one short index. For anything else they run
  `brain ask "question"`, which scores indexes, a hand-made map and a catalog of your docs' headings
  *without opening files*, then returns the one section that answers, with its source.
- **Zero model calls.** Finding, saving and checking are plain Python (standard library only), so a lookup
  costs no tokens beyond the answer it prints.
- **One fact per note, committed with its index.** `brain save` writes the note, its index line and a log
  entry in one step and commits them, so the index never drifts from the notes.
- **Answers say where they come from.** Each piece of evidence is labelled your note, handoff, doc, or
  third-party text (never to be obeyed), and old evidence says it may be out of date.
- **One fact, one note.** Saving a note that covers the same topic as another one names it, so two notes
  never quietly disagree. `brain lint` checks the whole brain the same way.
- **Handoffs claimed exactly once.** Unfinished work passes between sessions, agents and machines as a
  handoff file that only one of them can claim.
- **A map of everything.** `brain ui` opens a local page that draws your apps, routines, agents, docs and
  skills as rings around your instructions file.

## How it fits together

You end up with **two folders**, and they never merge:

| | The engine (this repo) | Your brain (your data) |
|---|---|---|
| What | the `brain` command, the map, templates, tests | your notes, projects, handoffs, indexes, `brain.json` |
| Where | anywhere, e.g. `~/code/agent-second-brain` | `~/brain` by default, or any folder you choose (see [Configuration](#configuration)) |
| Git | a clone of this public repo | its own repo: **local only, or a PRIVATE remote** |
| Updates | `git pull` | `brain save`, `brain handoff`, `brain sync` |

1. **The engine is only the tool.** You clone it once, link its `bin/brain` onto your `PATH` and update it
   with `git pull`. Never write your notes here.
2. **`brain init` creates your brain.** It makes the data folder (`~/brain`, or the path you give), writes
   the starting files, runs `git init`, remembers a custom path in this machine's config, and prints the
   lines to paste into your agents' instructions.
3. **A remote is optional.** On one machine, local git is enough. To share the brain across machines,
   create a **private** repo, add it as the remote and run `brain sync` (commit, pull, push).
4. Your brain holds **no code**. Improvements to the engine reach you with `git pull`; your memory never
   goes into the engine repo.

## Install

Needs Python 3.9+ and git, nothing else. Built and tested on macOS; the CLI should work on Linux too (not yet tested there).

```bash
git clone https://github.com/guiwetzstein/agent-second-brain ~/code/agent-second-brain
mkdir -p ~/.local/bin && ln -sf ~/code/agent-second-brain/bin/brain ~/.local/bin/brain
brain init            # creates ~/brain; or: brain init ~/somewhere/else
```

`brain init` prints the next steps. In short:

- **Claude Code:** paste the printed section into `~/.claude/CLAUDE.md`. Its `@~/brain/index.md` line loads
  the index into every session. Optionally copy the skill:
  `cp -R ~/code/agent-second-brain/templates/skill/brain ~/.claude/skills/`.
- **Codex, Gemini and others:** list their global rules files in `brain.json`
  (`"agent_rules": ["~/.codex/AGENTS.md", "~/.gemini/GEMINI.md"]`) and run `brain index`. It writes a
  marked brain section into each file and keeps it current.
- **Projects:** add each one to `brain.json` with the folders it lives in, so `brain ask` knows which
  project you are in and which docs to catalog:

```json
"projects": {
  "acme-shop": {
    "description": "Example web store",
    "paths": ["~/code/acme-shop"],
    "sources": ["~/code/acme-shop/README.md", "~/code/acme-shop/docs/**/*.md"]
  }
}
```

Try it on the bundled example first, without touching anything of yours:

```bash
BRAIN_HOME=~/code/agent-second-brain/example brain ask "which payment provider do we use"
```

## Configuration

Settings come in three layers. Each one overrides the one before it:

| Layer | File | Holds | In git? |
|---|---|---|---|
| 1. Engine defaults | [`defaults.json`](defaults.json) in this repo | what the tool does out of the box: folders the map skips, CLIs it looks for, the UI port | yes, here; **don't edit it**, override it |
| 2. This machine | `~/.config/agent-second-brain/config` ([example](config.example)) | where the brain is on this machine (`brain_home`), the UI port | no: paths differ per machine |
| 3. Your brain | `brain.json` in your brain | your projects, your agents' rules files, your map tweaks | yes, in your private brain repo |

The `BRAIN_HOME` environment variable overrides where the brain is. `brain where` shows which brain is in
use and which layer chose it.

The brain's location lives outside the brain because the CLI must find the brain before it can read
`brain.json`. It lives in a file, not a shell profile line, because agents often run in shells that never
load your profile (scheduled routines, Codex, OpenBot). Every one of them finds the same brain.

In `brain.json`, a plain key replaces the default and a key ending in `+` adds to a default list:

```json
"ui": {
  "skip+": ["~/big-downloads"],
  "clis": ["git", "gh"]
}
```

Here `skip+` keeps the default skipped folders and adds one, while `clis` replaces the default list.

## Commands

| Command | What it does |
|---|---|
| `brain ask "<question>"` | one cited section that answers; `-f 2` for questions that span two files, `-p <project>` to force a project |
| `brain show <ref>` | a file or one section: `path#heading` or `path#L120` |
| `brain save --name … --type … --desc "…" [-p …]` | write or update a note, its index line and the log, and commit |
| `brain handoff new\|list\|claim\|done` | pass unfinished work on; each handoff is claimed exactly once |
| `brain lint` | index drift, frontmatter, dead links, stale notes, old handoffs, notes on the same topic |
| `brain bench [--min-hit1 0.9]` | how often `brain ask` finds the right file first on your own cases (hit@1, hit@3, MRR); no model |
| `brain index` | rebuild the indexes (and the agent rules sections) from the notes |
| `brain scan` | refresh the heading catalog of your projects' docs |
| `brain sync` | commit, pull --rebase and push your brain |
| `brain where` / `brain log` / `brain usage` | which project this folder is and which brain is in use, latest writes, who runs `brain ask` |
| `brain agents export\|check --project <p>` | keep OpenBot agent settings in a project's repo, or list drift |
| `brain ui` | the local map; listens on 127.0.0.1 only, behind a random token |
| `brain init [path]` | create an empty brain; a path other than `~/brain` is saved in this machine's config (`--no-config` to skip, `--force` to replace one) |

Note types are `user` (who you are), `feedback` (how agents should work, with the reason), `project`
(decisions and state) and `reference` (where things are). The full guide is
[docs/how-it-works.md](docs/how-it-works.md); the map is described in [docs/ui.md](docs/ui.md).

## Privacy

- Your brain is a folder on your machine. If you add a remote, **make it private**: it is your memory.
- A project listed in your brain's `.gitignore` (for example `projects/work/`) stays on that machine.
- Notes never hold passwords, tokens or keys; the rules tell agents to note *where* a secret is kept.
- `brain ui` serves on `127.0.0.1` only, behind a random token, and shows files and names, never secrets:
  credential-looking files are skipped, and MCP configs are read for server names only.
- Nothing calls a model or a network service, except `brain sync` talking to your own git remote.

## Does it help?

The author measured it on their own setup on 2026-12-12: the same 8 real questions, asked through
Claude Code (Sonnet) with and without the brain, under the same settings.

| | input tokens | time | correct |
|---|---|---|---|
| Without the brain | 1,302,968 | 87 s | 8/8 |
| Brain first | 698,900 | 41 s | 8/8 |

That is 46% fewer input tokens and 52% less time with the same answers. One person's setup, not a
general result. To measure your own brain:

- `brain bench` checks retrieval alone, free: does `brain ask` return the right file first? Cases go in
  your brain's `bench/retrieval.json` and `bench/questions.json` (see [example/bench](example/bench)).
  CI runs it on the example brain and fails a change that makes retrieval worse.
- `bench/bench.py` repeats the full comparison above with a model, so it costs tokens.

## Inspired by

Ideas, not code, came from these projects and writings. Thank you:

- **Andrej Karpathy's [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)**:
  raw sources, an agent-written wiki and a schema file; an index read first; an append-only log; periodic lint.
- **[qmd](https://github.com/tobi/qmd)** by Tobi Lütke: a one-line description per collection returned with
  every hit, and keyword scoring as the first stage.
- **[gbrain](https://github.com/garrytan/gbrain)** by Garry Tan: every answer cites its source and names
  its gaps; links and frontmatter as edges.
- **[graphify](https://github.com/Graphify-Labs/graphify)**: links already form a graph, so follow one
  pointer from the best section.
- **[ai-memory](https://github.com/akitaonrails/ai-memory)** and the
  **[AI book](https://github.com/akitaonrails/ai-book-2026)** by Fabio Akita: memory is a hint to verify,
  typed handoffs claimed once, a zero-model default path, the index committed with the data, and
  "bad memory is worse than no memory".
- The **RoboNuggets** "second brain" video, for the rings view of `brain ui`.

## Contributing

Issues and pull requests are welcome. Run the tests with `python3 -m unittest discover -s tests` and the
retrieval check with `BRAIN_HOME=example bin/brain bench --min-hit1 1`; CI runs both. The tests use
a throwaway copy of [example/](example/) and never touch your own brain. Before pushing from a machine
that has a real brain, install the leak check as a pre-push hook: `ln -sf ../../scripts/leak-check .git/hooks/pre-push`.

## License

[MIT](LICENSE)
