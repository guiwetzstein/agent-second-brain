# brain ui: the rings view

`brain ui` scans the home folder into a map and opens it in the browser. Nothing leaves the machine and no model
is called. It is the visual side of the brain, in the spirit of principle 4 ("one small index of everything").

```bash
brain ui                 # build the map if it is missing, start the server, open the browser
brain ui --rebuild       # rescan first
brain ui --build-only    # rescan and exit (prints counts and timings)
brain ui --no-open       # serve without opening a browser
brain ui --new-token     # replace the saved access token (old bookmarks stop working)
```

Running `brain ui` again while it is already running just opens the browser on the running server.

## What the rings show

| Ring | What it holds | Where it comes from |
|---|---|---|
| Centre | `~/.claude/CLAUDE.md` | global instructions |
| Skills (inner) | skills | `~/.claude/skills`, claude.ai-synced skills, installed plugins, every project `.claude/` folder found in the scan |
| Agents | OpenBot agents (circles with initials), Claude Code subagents (small dots), plugin agents folded into one dashed item per plugin when it has more than `ui.agents_collapse_over` (12) | `~/OpenBot/Agents/*/AGENTS.md` (description from its `## Role`), the same `.claude/agents/` folders. An OpenBot agent links to the Claude agents its instructions name and to the skills in its folder; a subagent defined in several repos shows the repo after its name |
| Memory | documents (`.md .pdf .docx .txt .csv …`), grouped by department | the home-folder scan below |
| Routines | scheduled jobs: OpenBot routines (paused ones dimmed, linked to their agent), cron jobs, `ui.routines_extra` | OpenBot's database, read-only and only name, schedule and on/off (never the instructions), `crontab -l`, `brain.json` |
| Applications (outer) | MCP servers, CLIs, connectors | `.mcp.json` files, Claude configs (server **names** only), `ui.clis` found on `PATH`, `ui.apps_extra` |

Departments are the `brain.json` projects (matched by path), then `brain`, then the first folder under one of
`ui.workspaces` (`~/Workspace`, `~/code`, `~/projects`, `~/src`… so `~/code/acme/…` is `acme`), then `personal`
(Downloads, Documents, Desktop, Pictures), then the top folder under `~`.
A sector's angle grows with the square root of its size, so big departments get deeper and small ones stay visible.
Lines between dots are real references: markdown links, `[[wiki links]]` and `~/…` paths found in the text.

## What the scan skips

- `~/Library`, every dot folder (`.ssh`, `.aws`, `.claude`, …) and the folders in `ui.skip`.
- Code and build output: only document extensions are listed; `node_modules`, `build*`, `dist`, `vendor`,
  `generated`, caches and virtualenvs are pruned.
- Files that look like credentials: `.env*`, keys (`.pem`, `id_rsa`, `.kdbx`…), and data files (`.txt .csv .json
  .yaml`) whose name mentions secret, credential, password, token or api key. They are never listed or served.
  Documents (`.md`, `.pdf`…) are prose and are not judged by name.
- Repositories with more than `ui.collapse_over` documents (default 1000) and the folders in `ui.collapse`
  (default none) become one dot; double-click it to expand.
- Each top folder gets `ui.root_seconds` (default 25 s); a slower one is cut short and reported.

The map is cached in `~/brain/.cache/graph.json` (git-ignored) and rebuilt when it is older than an hour, or with
the Rescan button.

## Safety

- The server listens on `127.0.0.1` only, checks the `Host` header (no DNS rebinding) and needs the token
  (`~/brain/.cache/ui-token`, mode 600) on every request. It sends no CORS headers.
- It only reads or opens paths that are dots in the map, plus the documentation pages; anything else is refused. "Open on device" is a POST.
- MCP configs are read for server names and transport only; `env`, `args` and headers are never read out.
- `tests/test_brainui.py` checks all of the above: `python3 -m unittest discover -s ~/brain/tests`.

## Using it

- Scroll to zoom, drag to pan, hover for details, click to inspect, double-click to fly in (or expand).
- `/` search by name, path, department or description. `Shift+Enter` (or **Ask the brain**) runs `brain ask`
  on the text and lights up the evidence and other candidates.
- The inspector shows where a file lives, its links and its contents; **View here** renders markdown (links to
  other mapped files are clickable), **Open on device** and **Show in Finder** hand off to macOS.
- Click a department chip in the menu to focus it. "Highlight edited in the last 7 days" rings recent files.
- The URL keeps the selection (`#p=~/path`), so a bookmark reopens it. `F` fits, `Esc` clears.
- Running `brain ui` again reuses the server if its code is current. After an update it replaces an outdated
  server on the same port by itself; one from before 2026-12-13 must be stopped with Ctrl-C in its terminal.

## Folding a department

Click a department's name on the memory ring (for example **ACME-SHOP · 804**) to fold all its files into one
item showing the count; click the name or the item again to unfold it. Folded departments are remembered in the
browser. Search still finds their files, and picking one (from search, Ask or a link) unfolds its department.
**Expand all** unfolds every department too.

## Library skills

Skills cloned in a library project (`"library": true` in `brain.json`, for example `~/code/skills`) sit
in a **LIBRARY** sector of the skills ring. Each cloned repo is one hollow circle, sized by its skill count and
folded by default. Click a repo to unfold its skills (hollow triangles: available, not installed), and click
again to fold it. Expand all leaves the library folded.

A library skill that is also installed (same folder name and description) is not drawn twice. The installed
node links to its repo instead, so selecting `affaan-m-ecc` lights up the ECC plugin skills that came from
it. Search finds folded library skills too; picking one unfolds its repo.

A skill written from others names its sources on a last line, for example `Source: adapted from blast-radius
(backnotprop/pstack, MIT) and change-impact (affaan-m/ecc, MIT).` Each source named there is found by skill
folder name among the library and installed skills, and the repo in brackets picks between equal names. The
inspector lists the sources under **Adapted from**, and a source (or its library repo) lists the skills made
from it under **Adapted into**. A link to a folded library skill is drawn to its repo.

### Copies

A skill or agent file copied byte for byte to several folders (a repo and its submodule, the same skill in two
OpenBot agents) is one node. The inspector lists the other places under **Same file also at**, and the copy
inside a git repo is the one shown. Copies that differ stay separate nodes, labelled with their repo.
`.claude` folders under a `tmp` or `temp` folder are skipped: they are an agent's scratch clones, not
definitions.

## Handoffs page

The **Handoffs** button at the top (or `H`) opens a full-screen page with every handoff, global and per project.
The button shows how many are open.

- **Open / Done / All**, a project filter, and a text filter over titles and contents.
- Each handoff shows its title, project, creation date, the machine it came from, when it was closed, and its text.
- An open handoff also shows its `brain handoff claim …` command with a Copy button.
- The page only reads: claiming and closing stay in the CLI, so the agent that does the work records it.
- `#handoffs=<id>` in the address opens one handoff directly.

## Benchmark page

The **Benchmark** button at the top (or `B`) opens a full-screen page on how well the brain pays off:

- **Default vs brain:** the latest saved result of each question in `bench/bench.py`'s two arms (Claude Code with
  and without the brain): input tokens, time, correct answers and cost, plus the tokens the brain adds to every
  session (`~/.claude/CLAUDE.md` and what it imports). Per question, paired bars (hover for details, click to
  compare the two answers) and a table view.
- **Retrieval check:** runs `brain ask` on the benchmark questions plus the lookups in `bench/retrieval.json` and
  checks that the right file comes first. Free (no model calls, not logged in `brain usage`), a few seconds.
- **Brain health:** notes, projects, open handoffs, map routes, catalog size, `brain lint`, and `brain ask` calls
  in the last 30 days.
- **Saved runs**, and the command for a new full run (`python3 ~/brain/bench/bench.py`), which the page never
  starts itself because it spends real tokens.

## Documentation page

- The **Documentation** button at the top (or `?`) opens the brain's docs full screen. **⤢ Full page** in the file viewer opens any mapped text file the same way.
- The left side lists the pages by group (Guide, Reference, Background) and the sections of the open page; the
  section you are reading is highlighted. `/` searches every page and lists the sections that contain all
  the words. Links between docs stay in the page; a link to another file opens it there too.
- The URL keeps the page and section (`#doc=<path>&s=handoffs`). `Esc` goes back to the map.
- **Adding a page:** put a `.md` file in your brain's `docs/` and reload; its first `# Heading` becomes its title and
  it joins the Background group (pages in the engine's `docs/` join the Guide group). The order of the known pages
  is `DOC_ORDER` in `bin/brainui.py`.

## Config (`brain.json` → `ui`)

Every key and its default is in the engine's `defaults.json`. In `brain.json`, a plain key replaces the
default and a key ending in `+` adds to a default list (`skip+` keeps the default skipped folders).

```json
"ui": {
  "roots": ["~"], "skip+": ["~/big-downloads"], "collapse": ["~/code/skills"],
  "workspaces": ["~/Workspace", "~/code"],
  "collapse_over": 1000, "root_seconds": 25, "clis": ["git", "gh", "docker"],
  "apps_extra": [{"name": "Claude in Chrome", "group": "connector", "note": "…"}],
  "routines_extra": [{"name": "Nightly backup", "group": "scheduled", "note": "every day 03:00"}]
}
```

Connectors that live in claude.ai (Chrome, computer use, Docs…) cannot be discovered from disk, so they are listed
in `apps_extra` by hand.

## Measured (2026-12-12, the author's MacBook)

- Scan: ~0.3 s for ~3,100 nodes (2,600 documents, 508 skills, 24 apps, 12 routines) and ~2,300 links.
- Page ready: 25–80 ms after the HTML arrives; the graph is ~107 KB gzipped.
- Drawing: ~1.3 ms per frame (3.1 ms with everything expanded: 12,289 nodes), so spinning and panning stay at 60 fps.
- Ask: ~110–150 ms per question over ~3,000 candidates.
