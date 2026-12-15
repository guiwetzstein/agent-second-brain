"""brain ui: map the home folder into a rings view (Applications, Routines, Memory, Skills).

Scans ~ with filters (no ~/Library, no dot folders, no code files, no secret-looking files),
caches the graph in ~/brain/.cache/graph.json and serves an interface on 127.0.0.1 only,
behind a random per-run token. Zero model calls.
"""
from __future__ import annotations

import glob
import gzip
import hashlib
import http.server
import json
import os
import re
import secrets
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from collections import Counter
from pathlib import Path

HOME = Path.home()
ENGINE = Path(__file__).resolve().parent.parent      # the code; the data folder is b.BRAIN
UI_DIR = ENGINE / "ui"
DOC_EXT = {".md", ".pdf", ".docx", ".doc", ".txt", ".pptx", ".xlsx", ".pages", ".csv", ".rtf", ".odt"}
TEXT_EXT = {".md", ".txt", ".csv", ".rtf"}
# Name checks for files that could hold credentials. Documents (.md, .pdf, .docx...) are prose, so only
# plain-data files and dotenv/key files are judged by name; anything matching is never listed or served.
SECRET_ANY = re.compile(r"(?i)(^\.env|\.pem$|\.p12$|\.pfx$|\.key$|id_rsa|id_ed25519|\.kdbx$|\.keychain)")
SECRET_DATA = re.compile(r"(?i)(secret|credential|passw|token|api[_-]?key|private[_-]?key)")
DATA_EXT = {".txt", ".csv", ".json", ".yaml", ".yml", ".ini", ".cfg", ".conf"}
PRUNE = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".pytest_cache", "vendor", "dist", "build",
         ".cache", ".next", "target", "site-packages", "Pods", "DerivedData", "generated"}
PATH_RE = re.compile(r"(~/[^\s`'\")\]>,;]+)")
DEFAULT_UI = {
    "roots": ["~"],
    "skip": ["~/Library", "~/Applications", "~/Music", "~/Movies", "~/Public"],
    "collapse": [],
    # folders whose subfolders are each a department (~/Workspace/acme/... -> "acme")
    "workspaces": ["~/Workspace", "~/workspace", "~/code", "~/Code", "~/projects", "~/src", "~/dev", "~/repos"],
    "root_seconds": 25,
    "clis": ["git", "gh", "docker", "node", "npm", "bun", "python3", "uv", "claude", "codex", "gemini", "aws",
             "brain", "rg", "ffmpeg", "cmake", "brew", "kubectl", "terraform"],
    "apps_extra": [],
    "routines_extra": [],
}
MAX_VIEW_BYTES = 400_000


def ui_config(cfg) -> dict:
    ui = dict(DEFAULT_UI)
    ui.update(cfg.get("ui", {}))
    # a library project is other people's repos: always one dot per repo, and never a source of installed
    # skills or agents (its own .claude folders are not yours)
    libs = [p for proj in (cfg.get("projects") or {}).values() if proj.get("library") for p in proj.get("paths", [])]
    ui["collapse"] = list(ui["collapse"]) + [p for p in libs if p not in ui["collapse"]]
    return ui


def expand(p: str) -> str:
    return os.path.abspath(os.path.expanduser(p))


def tilde(p: str) -> str:
    h = str(HOME)
    return "~" + p[len(h):] if p == h or p.startswith(h + os.sep) else p


def secret_like(name: str) -> bool:
    if SECRET_ANY.search(name):
        return True
    return os.path.splitext(name)[1].lower() in DATA_EXT and bool(SECRET_DATA.search(name))


# ------------------------------------------------------------------ graph container


class Graph:
    def __init__(self):
        self.nodes: list[dict] = []
        self.by_path: dict[str, int] = {}
        self.links: set[tuple[int, int, str]] = set()
        self.copies: dict[tuple, int] = {}
        self.lock = threading.Lock()

    @staticmethod
    def _keep(k, v) -> bool:
        # drop empty values to keep the JSON small, but a parent id of 0 is a real id
        if v is None or v is False or v == "":
            return False
        return not (v == 0 and k != "r")

    def add(self, layer, label, group, kind, path=None, claim=False, **kw) -> int:
        with self.lock:
            if path and path in self.by_path:
                i = self.by_path[path]
                if claim:
                    n = self.nodes[i]
                    n.update({"y": layer, "l": label, "g": group, "k": kind})
                    n.update({k: v for k, v in kw.items() if self._keep(k, v)})
                return i
            i = len(self.nodes)
            n = {"i": i, "y": layer, "l": label, "g": group, "k": kind}
            if path:
                n["p"] = tilde(path)
                self.by_path[path] = i
            n.update({k: v for k, v in kw.items() if self._keep(k, v)})
            self.nodes.append(n)
            return i

    def link(self, a, b, kind):
        if a is not None and b is not None and a != b:
            self.links.add((a, b, kind))


# ------------------------------------------------------------------ departments


class Departments:
    def __init__(self, b, cfg):
        self.brain = str(b.BRAIN)
        roots = []
        for name, proj in cfg["projects"].items():
            for p in proj.get("paths", []):
                roots.append((os.path.realpath(expand(p)), name))
        self.roots = sorted(roots, key=lambda r: -len(r[0]))
        self.workspaces = [os.path.realpath(expand(w)) for w in ui_config(cfg)["workspaces"]]

    def of(self, path: str) -> str:
        if path == self.brain or path.startswith(self.brain + os.sep):
            parts = Path(path).relative_to(self.brain).parts
            return parts[1] if len(parts) > 2 and parts[0] == "projects" else "brain"
        for root, name in self.roots:
            if path == root or path.startswith(root + os.sep):
                return name
        for w in self.workspaces:
            if path.startswith(w + os.sep):
                rel = Path(path).relative_to(w).parts
                if len(rel) > 1:
                    return rel[0].lower()
        try:
            rel = Path(path).relative_to(HOME).parts
        except ValueError:
            return "other"
        if rel and rel[0] in ("Downloads", "Documents", "Desktop", "Pictures"):
            return "personal"
        return rel[0].lower() if len(rel) > 1 else "home"


# ------------------------------------------------------------------ memory scan


def walk_root(top: str, ui, depts: Departments, g: Graph, extras: dict, stop: threading.Event):
    skip = {expand(x) for x in ui["skip"]}
    collapse = {expand(x) for x in ui["collapse"]}
    stack: list[tuple[str, int | None]] = [(top, None)]
    while stack and not stop.is_set():
        d, repo = stack.pop()
        if d in skip:
            continue
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        names = {e.name for e in entries}
        dept = depts.of(d)
        if os.path.dirname(d) in collapse:
            g.add("memory", os.path.basename(d), dept, "repo" if ".git" in names else "folder", path=d, c=1, r=repo)
            continue
        if ".git" in names:
            repo = g.add("memory", os.path.basename(d), dept, "repo", path=d, r=repo)
        if ".claude" in names:
            extras["claude_dirs"].append((os.path.join(d, ".claude"), dept))
        if ".mcp.json" in names:
            extras["mcp_files"].append((os.path.join(d, ".mcp.json"), dept))
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name not in PRUNE and not e.name.startswith(("build-", "cmake-build")):
                        stack.append((e.path, repo))
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
            except OSError:
                continue
            ext = os.path.splitext(e.name)[1].lower()
            if ext not in DOC_EXT or secret_like(e.name):
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            g.add("memory", e.name, dept, "doc", path=e.path, s=st.st_size, m=int(st.st_mtime), r=repo)


def scan_memory(g: Graph, ui, depts: Departments, extras: dict, stats: dict):
    tops = []
    skip = {expand(x) for x in ui["skip"]}
    for root in ui["roots"]:
        rp = expand(root)
        try:
            for e in sorted(os.scandir(rp), key=lambda e: e.name):
                if e.name.startswith(".") or e.path in skip:
                    continue
                if e.is_dir(follow_symlinks=False):
                    tops.append(e.path)
                elif e.is_file() and os.path.splitext(e.name)[1].lower() in DOC_EXT and not secret_like(e.name):
                    st = e.stat()
                    g.add("memory", e.name, depts.of(e.path), "doc", path=e.path, s=st.st_size, m=int(st.st_mtime))
        except OSError:
            continue
    threads = []
    for top in tops:
        stop = threading.Event()
        t = threading.Thread(target=walk_root, args=(top, ui, depts, g, extras, stop), daemon=True)
        t.start()
        threads.append((top, t, stop))
    deadline = time.time() + float(ui["root_seconds"])
    for top, t, stop in threads:
        t.join(max(0.0, deadline - time.time()))
        if t.is_alive():
            stop.set()
            t.join(2.0)            # the walker checks `stop` once per folder, so it exits quickly
            stats["truncated"].append(tilde(top))


def compact(g: Graph, limit: int, stats: dict) -> Graph:
    """Collapse repos holding more than `limit` docs into one expandable node; renumber ids."""
    direct = Counter(n.get("r") for n in g.nodes if n["k"] == "doc" and n.get("r") is not None)
    big = {i for i, c in direct.items() if c > limit}
    if not big:
        return g
    out = Graph()
    remap = {}
    for n in g.nodes:
        if n["k"] == "doc" and n.get("r") in big:
            continue
        m = dict(n)
        if n["i"] in big:
            m["c"], m["n"] = 1, direct[n["i"]]
        remap[n["i"]] = len(out.nodes)
        m["i"] = len(out.nodes)
        out.nodes.append(m)
        if m.get("p"):
            out.by_path[expand(m["p"])] = m["i"]
    for m in out.nodes:
        if m.get("r") is not None:
            m["r"] = remap.get(m["r"])
            if m["r"] is None:
                del m["r"]
    stats["collapsed"] = [g.nodes[i]["p"] + f" ({direct[i]} docs)" for i in sorted(big)]
    return out


# ------------------------------------------------------------------ skills, apps, routines


def frontmatter_name(path: str, b) -> tuple[str, str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(4000)
    except OSError:
        return "", ""
    fm, body, _ = b.split_frontmatter(head)
    desc = str(fm.get("description", "")).strip()
    name = str(fm.get("name", "")).strip()
    if not name:
        m = re.search(r"^#\s+(.+)$", body, re.M)
        name = m.group(1).strip() if m else ""
    return name, desc[:240]


def in_git(path: str) -> bool:
    d = Path(expand(path)).parent
    while d != d.parent and d != HOME:
        if (d / ".git").exists():
            return True
        d = d.parent
    return False


def add_copy(g, layer: str, label: str, group: str, kind: str, path: str, desc: str) -> int:
    """A file copied byte for byte to several folders (a repo and its submodule, several agent folders) is one
    node that lists the other places, not one node per copy. The copy inside a git repo is the one shown."""
    if path in g.by_path:
        return g.add(layer, label, group, kind, path=path, d=desc, claim=True)
    try:
        digest = hashlib.sha1(Path(path).read_bytes()).hexdigest()
    except OSError:
        digest = ""
    key = (layer, label, group, digest)
    i = g.copies.get(key) if digest else None
    if i is None:
        i = g.add(layer, label, group, kind, path=path, d=desc, claim=True)
        if digest:
            g.copies[key] = i
        return i
    n = g.nodes[i]
    if in_git(path) and not in_git(n["p"]):
        n["a"] = n.get("a", []) + [n["p"]]
        n["p"] = tilde(path)
    else:
        n["a"] = n.get("a", []) + [tilde(path)]
    g.by_path[path] = i
    return i


def add_skill_dir(g, b, base: str, group: str):
    for p in sorted(glob.glob(os.path.join(base, "skills", "*", "SKILL.md"))):
        name, desc = frontmatter_name(p, b)
        add_copy(g, "skill", name or os.path.basename(os.path.dirname(p)), group, "skill", p, desc)
    for p in sorted(glob.glob(os.path.join(base, "agents", "*.md"))):
        name, desc = frontmatter_name(p, b)
        add_copy(g, "agent", name or Path(p).stem, group, "agent", p, desc)


def mcp_names(path: str) -> list[tuple[str, str]]:
    """Server names and transport only; never env values or arguments."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    out = []
    servers = data.get("mcpServers")
    if servers is None and data and all(isinstance(v, dict) and ("command" in v or "url" in v) for v in data.values()):
        servers = data
    for name, spec in (servers or {}).items():
        if isinstance(spec, dict):
            out.append((name, "http" if "url" in spec else "stdio"))
    for proj in (data.get("projects") or {}).values():
        if isinstance(proj, dict):
            for name, spec in (proj.get("mcpServers") or {}).items():
                out.append((name, "http" if isinstance(spec, dict) and "url" in spec else "stdio"))
    return out


def scan_library(g: Graph, b, cfg):
    """Third-party library skills: one folded node per cloned repo. A skill that is also installed is not drawn
    twice: the installed node links to its repo instead."""
    installed: dict[tuple[str, str], list[int]] = {}
    for n in g.nodes:
        if n["y"] == "skill" and n.get("p"):
            key = (Path(n["p"]).parent.name.lower(), n.get("d", "")[:60])
            installed.setdefault(key, []).append(n["i"])
    for name, proj in (cfg.get("projects") or {}).items():
        if not proj.get("library"):
            continue
        roots = proj.get("paths", [])
        try:
            files = b.library_cached(name, proj)
        except Exception:
            continue
        by_repo: dict[str, list[str]] = {}
        for f in files:
            repo = b.library_repo(f, roots)
            if repo:
                by_repo.setdefault(repo, []).append(f)
        for repo, fs in sorted(by_repo.items()):
            root = next((os.path.join(expand(r), repo) for r in roots if fs[0].startswith(expand(r))), None)
            r = g.add("skill", repo, "library", "librepo", path=root, claim=True, c=True, f=True, n=len(fs))
            fresh, linked = 0, 0
            for f in fs:
                label, desc = frontmatter_name(f, b)
                hits = installed.get((Path(f).parent.name.lower(), desc[:60]))
                if hits:
                    for i in hits:
                        g.link(i, r, "library")
                    linked += 1
                    continue
                g.add("skill", label or Path(f).parent.name, "library", "lib", path=f, d=desc, u=r, r=r)
                fresh += 1
            g.nodes[r]["n"] = fresh
            g.nodes[r]["d"] = (f"{len(fs)} skill{'s' if len(fs) != 1 else ''} in this cloned repo: {fresh} not installed"
                               + (f", {linked} installed elsewhere (linked)" if linked else ""))


SCRATCH = {"tmp", "temp", ".tmp"}
ADAPTED = re.compile(r"^\W*Sources?\W.*?adapted from\s+(.+)$", re.I | re.M)
HINT_SKIP = {"mit", "apache", "bsd", "license", "the", "and", "with", "from", "source", "truth", "skills"}


def scan_adapted(g: Graph):
    """A skill written from others names them on its last lines ("Source: adapted from blast-radius
    (backnotprop/pstack, MIT) and change-impact (affaan-m/ecc, MIT)"). Link it to each source it names, found by
    skill folder name among the library and installed skills; the repo in brackets picks between equal names."""
    by_name: dict[str, list[int]] = {}
    for n in g.nodes:
        if n["y"] == "skill" and n["k"] in ("skill", "lib") and n.get("p"):
            by_name.setdefault(Path(n["p"]).parent.name.lower(), []).append(n["i"])

    def home(i: int) -> str:
        n = g.nodes[i]
        return (g.nodes[n["r"]]["l"] if n["k"] == "lib" else n["g"]).lower()

    for n in list(g.nodes):
        if n["y"] != "skill" or n["k"] != "skill" or not n.get("p"):
            continue
        try:
            with open(expand(n["p"]), "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 3000))
                tail = f.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        for m in ADAPTED.finditer(tail):
            text = m.group(1).lower()
            hints = {w for part in re.findall(r"\(([^)]*)\)", text) for w in re.split(r"[\s/,;.]+", part)
                     if len(w) > 2 and w not in HINT_SKIP}
            for name in re.findall(r"[a-z0-9][a-z0-9-]{2,}", re.sub(r"\([^)]*\)", " ", text)):
                found = [i for i in by_name.get(name, []) if g.nodes[i]["g"] != n["g"]]
                pick = [i for i in found if any(h in home(i) for h in hints)]
                if not pick and "-" in name and len(found) == 1:
                    pick = found
                for i in pick:
                    g.link(n["i"], i, "adapted")


def scan_skills_apps_routines(g: Graph, b, ui, extras: dict):
    center = HOME / ".claude" / "CLAUDE.md"
    g.add("center", "CLAUDE.md", "global", "center", path=str(center) if center.exists() else None, claim=True)
    add_skill_dir(g, b, str(HOME / ".claude"), "user")
    for p in sorted(glob.glob(str(HOME / ".claude" / "skills" / "synced" / "*" / "*" / "SKILL.md"))):
        name, desc = frontmatter_name(p, b)
        g.add("skill", name or os.path.basename(os.path.dirname(p)), "claude.ai", "skill", path=p, d=desc)
    try:
        with open(HOME / ".claude" / "plugins" / "installed_plugins.json") as f:
            installed = json.load(f).get("plugins", {})
    except (OSError, ValueError):
        installed = {}
    for key, entries in installed.items():
        for ent in entries:
            base = ent.get("installPath", "")
            if base and os.path.isdir(base):
                group = "plugin:" + key.split("@")[0]
                add_skill_dir(g, b, base, group)
                for name, kind in mcp_names(os.path.join(base, ".mcp.json")):
                    g.add("app", name, group, "mcp", d=f"MCP server ({kind}) from plugin {key}")
    for claude_dir, dept in extras["claude_dirs"]:
        if not SCRATCH & set(Path(claude_dir).parts):    # an agent's throwaway clone under tmp/ is not a definition
            add_skill_dir(g, b, claude_dir, dept)
    for cfgfile, label in ((HOME / ".claude.json", "Claude Code"),
                           (HOME / "Library/Application Support/Claude/claude_desktop_config.json", "Claude desktop"),
                           (HOME / ".claude" / "settings.json", "Claude Code settings")):
        for name, kind in mcp_names(str(cfgfile)):
            g.add("app", name, "mcp", "mcp", d=f"MCP server ({kind}) in {label} config")
    for path, dept in extras["mcp_files"]:
        for name, kind in mcp_names(path):
            g.add("app", name, dept, "mcp", d=f"MCP server ({kind}) in {tilde(path)}")
    for extra in ui.get("apps_extra", []):
        g.add("app", extra["name"], extra.get("group", "connector"), extra.get("kind", "connector"), d=extra.get("note", ""))
    for cli in ui.get("clis", []):
        where = shutil.which(cli)
        if where:
            g.add("app", cli, "cli", "cli", d=f"CLI at {tilde(where)}")
    scan_agents(g, b, ui)
    try:
        cron = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        cron = ""
    for line in cron.splitlines():
        if line.strip() and not line.startswith("#"):
            parts = line.split()
            g.add("routine", os.path.basename(parts[5]) if len(parts) > 5 else line[:30], "cron", "cron",
                  d=" ".join(parts[:5]) + " (crontab)")
    for extra in ui.get("routines_extra", []):
        g.add("routine", extra["name"], extra.get("group", "scheduled"), extra.get("kind", "scheduled"), d=extra.get("note", ""))


# ------------------------------------------------------------------ agents and OpenBot routines

OPENBOT_DB = HOME / "Library" / "Application Support" / "OpenBot" / "openbot.db"


def schedule_text(js: str) -> str:
    try:
        s = json.loads(js or "{}")
    except ValueError:
        return ""
    days = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"]
    if s.get("kind") == "daily":
        return f"daily {s.get('time', '')}".strip()
    if s.get("kind") == "weekly":
        wd = s.get("weekday")
        return f"{days[wd] if isinstance(wd, int) and 0 <= wd < 7 else 'weekly'} {s.get('time', '')}".strip()
    if s.get("expression"):
        return f"cron {s['expression']}"
    return s.get("kind", "")


def openbot_routines() -> list[dict]:
    """OpenBot's scheduled routines: name, schedule and on/off only (never the instructions they run)."""
    import sqlite3
    if not OPENBOT_DB.exists():
        return []
    sql = ("select r.agent_id, r.name, r.active, t.schedule_json from projection_agent_routines r "
           "left join projection_routine_triggers t using(routine_id) order by r.name")
    rows = None
    # Read-only first; when OpenBot is closed its WAL database cannot be opened read-only (SQLite wants to create the
    # -shm file), so fall back to immutable=1, which reads without locking or writing.
    for opts in ("mode=ro", "mode=ro&immutable=1"):
        try:
            con = sqlite3.connect(f"file:{OPENBOT_DB}?{opts}", uri=True, timeout=1)
            try:
                rows = con.execute(sql).fetchall()
                break
            finally:
                con.close()
        except sqlite3.Error:
            continue
    if rows is None:
        return []
    return [{"agent": a, "name": n, "active": bool(on), "when": schedule_text(js)} for a, n, on, js in rows]


def scan_agents(g: Graph, b, ui):
    """OpenBot agents (with the Claude agents they name and the skills in their folder), their routines, and
    big plugin agent sets folded into one item each."""
    claude_agents: dict[str, list[int]] = {}
    for n in g.nodes:
        if n["y"] == "agent" and n["k"] == "agent" and not n["g"].startswith("plugin:"):
            claude_agents.setdefault(n["l"], []).append(n["i"])
    by_id = {}
    for p in sorted(glob.glob(str(HOME / "OpenBot" / "Agents" / "*" / "AGENTS.md"))):
        title, _ = frontmatter_name(p, b)
        parts = re.split(r"\s+[—-]\s+", title, maxsplit=1) if title else [Path(p).parent.name]
        role = parts[1] if len(parts) > 1 and parts[1].lower() != "instructions" else ""
        try:
            text = Path(p).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        m = re.search(r"^##\s+Role\s*\n+\s*[-*]?\s*(.+)$", text, re.M)   # first line of its "## Role" section
        if m:
            role = re.sub(r"[`*]", "", m.group(1)).strip()[:220]
        i = g.add("agent", parts[0], "openbot", "openbot", path=p, d=role or "OpenBot agent", claim=True)
        by_id[Path(p).parent.name] = i
        for label, ids in claude_agents.items():
            if re.search(rf"(?<![\w-]){re.escape(label)}(?![\w-])", text):
                for j in ids:
                    g.link(i, j, "agent")
        folder = tilde(str(Path(p).parent)) + "/"
        for n in g.nodes:
            if n["k"] == "skill" and any(q.startswith(folder) for q in [n.get("p", "")] + n.get("a", [])):
                g.link(i, n["i"], "skill")
    for r in openbot_routines():
        agent = by_id.get(r["agent"])
        who = g.nodes[agent]["l"] if agent is not None else "an OpenBot agent"
        j = g.add("routine", r["name"], "openbot", "scheduled",
                  d=f"{r['when']} · {who}" + ("" if r["active"] else " · paused"), x=0 if r["active"] else 1)
        g.link(agent, j, "routine")
    # the same agent defined in several repos: name the repo, so the copies tell apart
    for label, ids in claude_agents.items():
        if len(ids) > 1:
            for j in ids:
                owner = Path(expand(g.nodes[j]["p"])).parent.parent.parent.name   # <repo>/.claude/agents/x.md
                g.nodes[j]["l"] = f"{label} · {owner}"
    limit = int(ui.get("agents_collapse_over", 12))
    groups = Counter(n["g"] for n in g.nodes if n["y"] == "agent" and n["k"] == "agent" and n["g"].startswith("plugin:"))
    for group, count in groups.items():
        if count <= limit:
            continue
        gid = g.add("agent", group.split(":", 1)[1].upper() + " agents", group, "agents", c=1, n=count, f=1,
                    d=f"{count} agents from the {group.split(':', 1)[1]} plugin; double-click to show them")
        for n in g.nodes:
            if n["y"] == "agent" and n["k"] == "agent" and n["g"] == group:
                n["u"], n["r"] = gid, gid


# ------------------------------------------------------------------ benchmark page


def bench_summary(b) -> dict:
    """Saved runs of bench/bench.py, and the latest result of each question in each arm."""
    runs, latest = [], {}
    for f in sorted((Path(b.BRAIN) / "bench" / "results").glob("*.json")):
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rows, list):
            continue
        md = f.with_suffix(".md")
        m = re.search(r"model ([\w.-]+)\)", md.read_text(encoding="utf-8", errors="replace")[:400]) if md.exists() else None
        arms = {}
        for r in rows:
            if not isinstance(r, dict) or "id" not in r:
                continue
            a = arms.setdefault(r.get("arm", "?"), {"n": 0, "ok": 0, "in": 0, "out": 0, "ms": 0, "cost": 0.0})
            a["n"] += 1
            a["ok"] += int(bool(r.get("ok")))
            a["in"] += r.get("in_tokens") or 0
            a["out"] += r.get("out_tokens") or 0
            a["ms"] += r.get("ms") or 0
            a["cost"] = round(a["cost"] + (r.get("cost_usd") or 0), 4)
            keep = ("id", "kind", "arm", "ok", "in_tokens", "out_tokens", "ms", "turns", "cost_usd")
            latest[(r["id"], r.get("arm"))] = {**{k: r.get(k) for k in keep}, "answer": str(r.get("answer", ""))[:700], "run": f.stem}
        runs.append({"run": f.stem, "model": m.group(1) if m else "", "arms": arms})
    questions = []
    for i in dict.fromkeys(k[0] for k in latest):
        d, br = latest.get((i, "default")), latest.get((i, "brain"))
        questions.append({"id": i, "kind": (br or d)["kind"], "default": d, "brain": br})
    paired = [q for q in questions if q["default"] and q["brain"]]
    totals = {arm: {"in": sum(q[arm]["in_tokens"] or 0 for q in paired), "ms": sum(q[arm]["ms"] or 0 for q in paired),
                    "ok": sum(int(bool(q[arm]["ok"])) for q in paired), "cost": round(sum(q[arm]["cost_usd"] or 0 for q in paired), 4)}
              for arm in ("default", "brain")}
    return {"runs": runs[::-1], "questions": questions, "paired": len(paired), "totals": totals}


def brain_health(b, cfg) -> dict:
    """What the brain costs every session, how big it is, whether lint is clean, and who uses it."""
    loaded = []

    def add(p):
        try:
            text = Path(p).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        loaded.append({"p": tilde(str(p)), "chars": len(text), "tokens": round(len(text) / 4)})
        return text

    top = add(HOME / ".claude" / "CLAUDE.md")
    for m in re.finditer(r"^@(\S+)", top, re.M):
        add(expand(m.group(1)))
    cat = b.ensure_catalog(cfg)
    try:
        map_lines = sum(1 for line in Path(b.MAP).read_text(encoding="utf-8").splitlines() if line.startswith("- "))
    except OSError:
        map_lines = 0
    try:
        out = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "brain"), "lint"], capture_output=True,
                             text=True, timeout=30, env={**os.environ, "BRAIN_HOME": str(b.BRAIN)}).stdout
        lint = next((line for line in reversed(out.splitlines()) if line.strip()), "")
    except (OSError, subprocess.SubprocessError):
        lint = "lint did not run"
    usage = {"calls": 0, "clients": Counter(), "conf": Counter()}
    since = time.time() - 30 * 86400
    try:
        for line in Path(b.ASK_LOG).read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if time.mktime(time.strptime(r["ts"][:19], "%Y-%m-%dT%H:%M:%S")) < since:
                continue
            usage["calls"] += 1
            usage["clients"][r["client"] + (" via OpenBot" if r.get("openbot") else "")] += 1
            usage["conf"][r.get("conf") or "?"] += 1
    except (OSError, ValueError, KeyError):
        pass
    return {
        "loaded": loaded, "loaded_tokens": sum(x["tokens"] for x in loaded),
        "notes": sum(len(b.notes_of(p)) for p in b.scopes(cfg)), "projects": len(cfg.get("projects", {})),
        "map_lines": map_lines, "handoffs": sum(len(b.handoffs(p)) for p in b.scopes(cfg)),
        "catalog_files": len(cat["files"]), "catalog_sections": sum(len(e["secs"]) for e in cat["files"].values()),
        "lint": lint, "usage": usage,
    }


def handoffs_list(b, cfg) -> dict:
    """Every handoff, open and done, global and per project, with its text (handoffs never hold secrets)."""
    out = []
    for scope in b.scopes(cfg):
        for state, f, fm in b.handoffs(scope, ("open", "done")):
            try:
                _, body, _ = b.split_frontmatter(b.read(f))
            except OSError:
                continue
            meta = {k: str(v) for k, v in fm.items() if isinstance(v, (str, int, float)) and k not in ("title", "project", "status")}
            out.append({"id": f.stem, "title": str(fm.get("title") or f.stem), "project": scope, "state": state,
                        "created": str(fm.get("created", ""))[:16].replace("T", " "),
                        "closed": str(fm.get("done_at", ""))[:16].replace("T", " "), "from": str(fm.get("from", "")),
                        "meta": meta, "path": str(f), "body": body[:30000]})
    out.sort(key=lambda h: (h["state"] != "open", h["created"]), reverse=False)
    opened = [h for h in out if h["state"] == "open"]
    done = sorted((h for h in out if h["state"] == "done"), key=lambda h: h["closed"] or h["created"], reverse=True)
    opened.sort(key=lambda h: h["created"], reverse=True)
    return {"handoffs": opened + done, "open": len(opened), "done": len(done)}


def retrieval_check(b, cfg) -> dict:
    """Run `brain ask` (no model, not logged) on the benchmark questions and bench/retrieval.json."""
    bench = Path(b.BRAIN) / "bench"
    cases = []
    for name, kind in (("questions.json", "benchmark question"), ("retrieval.json", "note lookup")):
        try:
            for q in json.loads((bench / name).read_text(encoding="utf-8")):
                cases.append({**q, "kind": kind})
        except (OSError, ValueError):
            pass
    out = []
    for c in cases:
        try:
            r = b.ask(cfg, c["q"], b.detect_project(cfg, expand(c["cwd"])), quiet=True, log=False)
        except SystemExit:
            r = {"evidence": [], "confidence": "none", "ms": 0}
        ev = r.get("evidence") or []
        top_path = ev[0]["path"] if ev else ""
        if c.get("expect_path"):
            ok = any(top_path.endswith(x) for x in c["expect_path"])
        else:
            text = " ".join(e["text"].lower() for e in ev)
            ok = sum(1 for e in c.get("expect", []) if e.lower() in text) >= c.get("min_hits", 1)
        out.append({"id": c["id"], "kind": c["kind"], "q": c["q"], "ok": ok, "top": top_path,
                    "conf": r.get("confidence"), "ms": r.get("ms", 0)})
    ms = sorted(x["ms"] for x in out)
    return {"cases": out, "ok": sum(x["ok"] for x in out), "n": len(out), "median_ms": ms[len(ms) // 2] if ms else 0}


# ------------------------------------------------------------------ links


def scan_links(g: Graph, b, cfg):
    """Links from markdown files that point at other nodes (not from library repos: other people's docs)."""
    libraries = {"library"} | {name for name, proj in (cfg.get("projects") or {}).items() if proj.get("library")}
    for n in list(g.nodes):
        p = n.get("p")
        if not p or not p.endswith(".md") or n["g"] in libraries:
            continue
        if n.get("s", 0) > 200_000:
            continue
        path = expand(p)
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read(200_000)
        except OSError:
            continue
        targets = set()
        for m in b.LINK_RE.finditer(text):
            t = m.group(2)
            if t.startswith(("http", "mailto:", "#")):
                continue
            t = urllib.parse.unquote(t.split("#", 1)[0])
            if not t:
                continue
            cand = expand(t) if t.startswith("~") else os.path.normpath(os.path.join(os.path.dirname(path), t))
            targets.add(cand)
        for m in PATH_RE.finditer(text):
            targets.add(expand(m.group(1).rstrip(".")))
        for m in b.WIKI_RE.finditer(text):
            f = b.note_by_name(cfg, m.group(1).strip(), None)
            if f:
                targets.add(str(f))
        for t in targets:
            j = g.by_path.get(t)
            if j is not None:
                g.link(n["i"], j, "ref")
    c = next((n["i"] for n in g.nodes if n["y"] == "center"), None)
    for target in (str(b.BRAIN / "index.md"), str(b.BRAIN / "AGENTS.md")):
        g.link(c, g.by_path.get(target), "import")


# ------------------------------------------------------------------ build / cache


def build(b, cfg, cache: Path) -> dict:
    t0 = time.perf_counter()
    ui = ui_config(cfg)
    g = Graph()
    depts = Departments(b, cfg)
    extras = {"claude_dirs": [], "mcp_files": []}
    stats = {"truncated": []}
    scan_memory(g, ui, depts, extras, stats)
    g = compact(g, int(ui.get("collapse_over", 400)), stats)
    t_mem = time.perf_counter()
    scan_skills_apps_routines(g, b, ui, extras)
    scan_library(g, b, cfg)
    scan_adapted(g)
    scan_links(g, b, cfg)
    layers = Counter(n["y"] for n in g.nodes)
    groups = Counter(n["g"] for n in g.nodes if n["y"] == "memory")
    data = {
        "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "ms": round((time.perf_counter() - t0) * 1000),
        "scan_ms": round((t_mem - t0) * 1000),
        "stats": {"layers": layers, "memory_groups": groups, "links": len(g.links), **stats},
        "nodes": g.nodes,
        "links": [list(l) for l in g.links],
    }
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False))
    os.replace(tmp, cache)
    return data


def expand_folder(folder: str, b, cfg) -> list[dict]:
    """Docs inside one collapsed folder, scanned on demand."""
    ui = {**ui_config(cfg), "collapse": []}
    g = Graph()
    walk_root(folder, ui, Departments(b, cfg), g, {"claude_dirs": [], "mcp_files": []}, threading.Event())
    return [n for n in g.nodes if n.get("p") != tilde(folder)]


# ------------------------------------------------------------------ server


def load_token(cache_dir: Path, rotate: bool) -> str:
    """A per-machine token kept in .cache/ui-token (mode 600), so a bookmarked URL keeps working."""
    f = cache_dir / "ui-token"
    if not rotate and f.exists():
        t = f.read_text().strip()
        if len(t) >= 20:
            return t
    t = secrets.token_urlsafe(24)
    cache_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(t + "\n")
    os.chmod(f, 0o600)
    return t


def code_version() -> str:
    """Fingerprint of the server code, so `brain ui` can tell an outdated server still running from before an update."""
    import hashlib
    h = hashlib.sha1()
    for f in (Path(__file__).resolve(), Path(__file__).resolve().parent / "brain"):
        try:
            h.update(f.read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:12]


CODE_VERSION = code_version()


def running_server(port: int, token: str, method: str = "GET", path: str = "/api/status"):
    """The JSON a brain ui server on this port answers, or None when none is there."""
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers={"X-Brain-Token": token})
        with urllib.request.urlopen(req, timeout=0.8) as r:
            return json.loads(r.read() or b"{}") if r.status == 200 else None
    except Exception:
        return None


def port_free(port: int) -> bool:
    import socket
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as Server does: closed connections don't count
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


# Pages of the docs view, in this order. Guide pages ship with the engine; the rest belong to the user's brain.
# Any other docs/*.md joins: the engine's as Guide, the brain's as Background.
DOC_ORDER = [("engine", "docs/how-it-works.md", "Guide"), ("engine", "docs/ui.md", "Guide"),
             ("brain", "AGENTS.md", "Reference"), ("brain", "index.md", "Reference"), ("brain", "map.md", "Reference")]


def docs_list(brain_dir: Path, engine_dir: Path = ENGINE) -> list[dict]:
    bases = {"engine": engine_dir, "brain": brain_dir}
    known = {(base, rel) for base, rel, _ in DOC_ORDER}
    extra = [(base, f"docs/{f.name}", group) for base, group in (("engine", "Guide"), ("brain", "Background"))
             for f in sorted((bases[base] / "docs").glob("*.md")) if (base, f"docs/{f.name}") not in known]
    out, seen = [], set()
    for base, rel, group in DOC_ORDER + extra:
        f = bases[base] / rel
        if not f.is_file() or secret_like(f.name) or f.resolve() in seen:
            continue
        seen.add(f.resolve())
        title = rel
        try:
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[:40]:
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
        except OSError:
            pass
        out.append({"t": title, "p": tilde(expand(str(f))), "g": group, "f": rel})
    return out


class State:
    def __init__(self, b, cfg, cache: Path, token: str):
        self.b, self.cfg, self.cache = b, cfg, cache
        self.token = token
        self.port = 0
        self.httpd = None
        self.lock = threading.Lock()
        self.building = False
        self.allowed: set[str] = set()
        self.gz = b""
        self.built = ""
        self.brain_dir = Path(b.BRAIN)
        self.guide = expand(str(ENGINE / "docs" / "how-it-works.md"))
        self.load()

    def docs(self) -> list[dict]:
        return docs_list(self.brain_dir)

    def doc_paths(self) -> set[str]:
        # docs pages are always readable, even before a rescan puts them in the graph
        return {expand(d["p"]) for d in self.docs()}

    def load(self):
        if not self.cache.exists():
            return
        raw = self.cache.read_bytes()
        data = json.loads(raw)
        self.allowed = {expand(n["p"]) for n in data["nodes"] if n.get("p")}
        self.gz = gzip.compress(raw, 5)
        self.built = data.get("built", "")

    def rebuild(self):
        with self.lock:
            if self.building:
                return
            self.building = True
        try:
            self.cfg = self.b.load_config()
            build(self.b, self.cfg, self.cache)
            self.load()
        finally:
            self.building = False


def make_handler(state: State):
    class H(http.server.BaseHTTPRequestHandler):
        server_version = "brain-ui"

        def log_message(self, fmt, *args):
            pass

        def ok_host(self) -> bool:
            return self.headers.get("Host", "") in (f"127.0.0.1:{state.port}", f"localhost:{state.port}")

        def ok_token(self, qs) -> bool:
            t = self.headers.get("X-Brain-Token") or (qs.get("t") or [""])[0]
            return secrets.compare_digest(t.encode("utf-8", "replace"), state.token.encode())

        def send(self, code, body: bytes, ctype="application/json", gz=False):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if gz:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def js(self, code, obj):
            self.send(code, json.dumps(obj, ensure_ascii=False).encode())

        def path_param(self, qs):
            p = (qs.get("p") or [""])[0]
            full = expand(p) if p else ""
            if not full or secret_like(os.path.basename(full)):
                return None
            if full not in state.allowed and full not in state.doc_paths():
                return None
            return full

        def do_GET(self):
            self.guard(self.get)

        def do_POST(self):
            self.guard(self.post)

        def guard(self, fn):
            try:
                fn()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:      # answer instead of dropping the connection
                try:
                    self.js(500, {"error": type(e).__name__})
                except OSError:
                    pass

        def get(self):
            u = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(u.query)
            if not self.ok_host():
                return self.send(403, b"bad host", "text/plain")
            if u.path == "/":
                if not self.ok_token(qs):
                    return self.send(403, b"missing or wrong token: open the URL printed by `brain ui`", "text/plain")
                html = (UI_DIR / "index.html").read_text(encoding="utf-8").replace("__BRAIN_TOKEN__", state.token)
                docs = json.dumps(state.docs(), ensure_ascii=False).replace("<", "\\u003c")
                html = html.replace('"__BRAIN_DOCS__"', docs)
                return self.send(200, html.encode(), "text/html; charset=utf-8")
            if not self.ok_token(qs):
                return self.send(403, b"{}")
            if u.path == "/api/graph":
                if not state.gz:
                    return self.js(503, {"error": "graph not built yet"})
                return self.send(200, state.gz, gz=True)
            if u.path == "/api/status":
                return self.js(200, {"building": state.building, "built": state.built, "code": CODE_VERSION})
            if u.path == "/api/file":
                full = self.path_param(qs)
                if not full:
                    return self.js(403, {"error": "not a node in the graph"})
                if os.path.splitext(full)[1].lower() not in TEXT_EXT or os.path.isdir(full):
                    return self.js(200, {"binary": True})
                with open(full, "rb") as f:
                    raw = f.read(MAX_VIEW_BYTES + 1)
                return self.js(200, {"text": raw[:MAX_VIEW_BYTES].decode("utf-8", "replace"),
                                     "truncated": len(raw) > MAX_VIEW_BYTES})
            if u.path == "/api/ask":
                q = (qs.get("q") or [""])[0].strip()[:300]
                files = max(1, min(3, int((qs.get("f") or ["1"])[0] or 1)))
                if not q:
                    return self.js(400, {"error": "empty question"})
                try:
                    res = state.b.ask(state.cfg, q, None, files=files, quiet=True)
                except SystemExit:
                    return self.js(200, {"question": q, "confidence": "none", "evidence": [], "others": [],
                                         "note": "no keywords left after removing filler words"})
                return self.js(200, res)
            if u.path == "/api/handoffs":
                return self.js(200, handoffs_list(state.b, state.cfg))
            if u.path == "/api/bench":
                return self.js(200, {"summary": bench_summary(state.b), "health": brain_health(state.b, state.cfg)})
            if u.path == "/api/expand":
                full = self.path_param(qs)
                if not full or not os.path.isdir(full):
                    return self.js(403, {"error": "not an expandable node"})
                nodes = expand_folder(full, state.b, state.cfg)
                state.allowed |= {expand(n["p"]) for n in nodes if n.get("p")}
                return self.js(200, {"nodes": nodes})
            return self.send(404, b"{}")

        def post(self):
            u = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(u.query)
            if not self.ok_host() or not self.ok_token(qs):
                return self.send(403, b"{}")
            if u.path == "/api/shutdown":     # a newer `brain ui` takes over this port
                self.js(200, {"ok": True})
                if state.httpd:
                    threading.Thread(target=state.httpd.shutdown, daemon=True).start()
                return
            if u.path == "/api/open":
                full = self.path_param(qs)
                if not full:
                    return self.js(403, {"error": "not a node in the graph"})
                reveal = (qs.get("reveal") or ["0"])[0] == "1"
                opener = ["open", "-R", full] if reveal else ["open", full]
                if sys.platform != "darwin":
                    opener = ["xdg-open", os.path.dirname(full) if reveal else full]
                subprocess.Popen(opener, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.js(200, {"ok": True})
            if u.path == "/api/bench/check":     # free: brain ask only, no model calls
                return self.js(200, retrieval_check(state.b, state.cfg))
            if u.path == "/api/rebuild":
                threading.Thread(target=state.rebuild, daemon=True).start()
                return self.js(202, {"building": True})
            return self.send(404, b"{}")

    return H


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main(a, b):
    cfg = b.load_config()
    cache = b.BRAIN / ".cache" / "graph.json"
    if a.build_only or a.rebuild or not cache.exists():
        print("scanning your home folder…", flush=True)
        data = build(b, cfg, cache)
        st = data["stats"]
        print(f"graph: {len(data['nodes'])} nodes, {st['links']} links, {data['ms']} ms "
              f"(scan {data['scan_ms']} ms) · layers {dict(st['layers'])}")
        if st["truncated"]:
            print(f"stopped early (slow folders): {', '.join(st['truncated'])}")
        if a.build_only:
            return
    token = load_token(cache.parent, a.new_token)
    running = None if a.new_token else running_server(a.port, token)
    if running is not None:
        if running.get("code") == CODE_VERSION:
            url = f"http://127.0.0.1:{a.port}/?t={token}"
            print(f"brain ui is already running: {url}")
            if not a.no_open:
                webbrowser.open(url)
            return
        if "code" in running:          # an outdated server that can hand the port over
            running_server(a.port, token, "POST", "/api/shutdown")
            for _ in range(30):
                if port_free(a.port):
                    break
                time.sleep(0.1)
            print("replaced an outdated brain ui that was still running", flush=True)
        else:                          # from before handover existed: it has to be stopped by hand
            print(f"an outdated brain ui is still running on port {a.port}: press Ctrl-C in its terminal "
                  "(it no longer matches the code). Starting a fresh one on the next free port.", flush=True)
    state = State(b, cfg, cache, token)
    httpd = None
    for port in [a.port] + list(range(a.port + 1, a.port + 20)):
        try:
            httpd = Server(("127.0.0.1", port), make_handler(state))
            state.port, state.httpd = port, httpd
            break
        except OSError:
            continue
    if not httpd:
        b.die("no free port")
    if time.time() - cache.stat().st_mtime > 3600:
        threading.Thread(target=state.rebuild, daemon=True).start()
    url = f"http://127.0.0.1:{state.port}/?t={state.token}"
    print(f"brain ui: {url}\n(local only; Ctrl-C to stop)", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
        print("stopped: a newer brain ui took over this port", flush=True)
    except KeyboardInterrupt:
        pass
