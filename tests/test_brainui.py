"""Tests for `brain ui` (bin/brainui.py): filters, departments, graph compaction and the local server.

Run: python3 -m unittest discover -s ~/brain/tests -v
Stdlib only; no network beyond 127.0.0.1; nothing outside a temporary folder is written.
"""
import http.client
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import fixture  # noqa: F401  sets BRAIN_HOME to a throwaway copy of example/

BIN = Path(__file__).resolve().parent.parent / "bin"
sys.path.insert(0, str(BIN))
import brainui  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("brain_cli", str(BIN / "brain"))
_spec = importlib.util.spec_from_loader("brain_cli", _loader)
brain = importlib.util.module_from_spec(_spec)
_loader.exec_module(brain)
HOME = str(Path.home())


class SecretFilter(unittest.TestCase):
    def test_documents_are_never_judged_by_name(self):
        for name in ["token-budget.md", "ExtendAwsSecretsManager.md", "design-tokens.md", "passwords-policy.pdf"]:
            self.assertFalse(brainui.secret_like(name), name)

    def test_data_and_key_files_are_hidden(self):
        for name in [".env", ".env.local", "secrets.txt", "api_key.json", "passwd.txt", "test_credentials.csv",
                     "id_rsa", "id_ed25519", "server.pem", "vault.kdbx"]:
            self.assertTrue(brainui.secret_like(name), name)

    def test_plain_data_files_pass(self):
        for name in ["notes.txt", "foods.csv", "refs.txt"]:
            self.assertFalse(brainui.secret_like(name), name)


class McpNames(unittest.TestCase):
    def test_only_names_and_transport_leave_the_config(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / ".mcp.json"
            f.write_text(json.dumps({"mcpServers": {
                "local": {"command": "npx", "args": ["--token", "SECRET-ARG"], "env": {"API_KEY": "SECRET-ENV"}},
                "remote": {"url": "https://example.test/mcp", "headers": {"Authorization": "Bearer SECRET-HDR"}}}}))
            out = brainui.mcp_names(str(f))
        self.assertEqual(sorted(out), [("local", "stdio"), ("remote", "http")])
        self.assertNotIn("SECRET", json.dumps(out))

    def test_broken_or_odd_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.json"
            bad.write_text("{not json")
            lst = Path(d) / "list.json"
            lst.write_text("[1, 2]")
            self.assertEqual(brainui.mcp_names(str(bad)), [])
            self.assertEqual(brainui.mcp_names(str(lst)), [])
            self.assertEqual(brainui.mcp_names(str(Path(d) / "missing.json")), [])


class LibraryRing(unittest.TestCase):
    def test_library_repos_fold_and_installed_skills_link_instead_of_repeating(self):
        import types
        with tempfile.TemporaryDirectory() as d:
            def skill(path, name, desc):
                p = Path(d) / path / "SKILL.md"
                p.parent.mkdir(parents=True)
                p.write_text(f"---\nname: {name}\ndescription: {desc}\n---\n# {name}\n")
                return str(p)
            lib = Path(d) / "lib"
            files = [skill("lib/repo-a/skills/tdd", "tdd", "Write the test first."),
                     skill("lib/repo-a/skills/fresh", "fresh", "Only in the library."),
                     skill("lib/repo-b/one", "one", "A lone skill.")]
            installed = skill("plugin/skills/tdd", "tdd", "Write the test first.")
            b = types.SimpleNamespace(split_frontmatter=brain.split_frontmatter, library_repo=brain.library_repo,
                                      library_cached=lambda name, proj: files)
            g = brainui.Graph()
            i = g.add("skill", "tdd", "plugin:x", "skill", path=installed, d="Write the test first.")
            brainui.scan_library(g, b, {"projects": {"skills": {"library": True, "paths": [str(lib)]}}})
            repos = {n["l"]: n for n in g.nodes if n["k"] == "librepo"}
            self.assertEqual(set(repos), {"repo-a", "repo-b"})
            self.assertTrue(repos["repo-a"]["c"] and repos["repo-a"]["f"])     # folded, nothing to fetch
            self.assertEqual(repos["repo-a"]["n"], 1)                          # tdd is installed: not drawn twice
            libs = [n for n in g.nodes if n["k"] == "lib"]
            self.assertEqual(sorted(n["l"] for n in libs), ["fresh", "one"])
            under = {n["l"]: g.nodes[n["u"]]["l"] for n in libs}
            self.assertEqual(under, {"fresh": "repo-a", "one": "repo-b"})
            self.assertIn((i, repos["repo-a"]["i"], "library"), g.links)
            self.assertIn("1 installed elsewhere", repos["repo-a"]["d"])


    def test_adapted_skill_links_to_each_source_it_names(self):
        with tempfile.TemporaryDirectory() as d:
            def put(path, text):
                p = Path(d) / path / "SKILL.md"
                p.parent.mkdir(parents=True)
                p.write_text(text)
                return str(p)
            g = brainui.Graph()
            mine = g.add("skill", "Blast radius", "bw", "skill", path=put("bw/blast-radius", "---\nname: Blast radius\n---\n"
                         "Body.\n\nSource: adapted from blast-radius (backnotprop/pstack, MIT) and change-impact (affaan-m/ecc, MIT).\n"))
            repo = g.add("skill", "poteto-pstack", "library", "librepo")
            other = g.add("skill", "other", "library", "librepo")
            src = g.add("skill", "blast-radius", "library", "lib", path=put("lib/pstack/blast-radius", "x"), u=repo, r=repo)
            g.add("skill", "blast-radius", "library", "lib", path=put("lib/other/blast-radius", "x"), u=other, r=other)
            ecc = g.add("skill", "change-impact", "plugin:ecc", "skill", path=put("ecc/change-impact", "y"))
            plain = g.add("skill", "Own", "bw", "skill", path=put("bw/own", "Source: project work.\n"))
            brainui.scan_adapted(g)
            adapted = {(a, b) for a, b, k in g.links if k == "adapted"}
            self.assertEqual(adapted, {(mine, src), (mine, ecc)})   # the bracketed repo picks pstack's copy
            self.assertFalse(any(a == plain for a, _ in adapted))


    def test_library_projects_are_always_collapsed(self):
        cfg = {"projects": {"skills": {"library": True, "paths": ["~/code/skills"]}, "app": {"paths": ["~/code/app"]}},
               "ui": {"collapse": ["~/big"]}}
        self.assertEqual(brainui.ui_config(cfg)["collapse"], ["~/big", "~/code/skills"])

class Copies(unittest.TestCase):
    def test_identical_agent_files_are_one_node_and_scratch_clones_are_skipped(self):
        import types
        with tempfile.TemporaryDirectory() as d:
            text = "---\nname: upstream-merge\ndescription: Merge upstream.\n---\n"
            for where in ("root/.claude", "root/sub/.claude", "other/.claude"):
                (Path(d) / where / "agents").mkdir(parents=True)
                (Path(d) / where / "agents" / "upstream-merge.md").write_text(text if where != "other/.claude" else text + "changed\n")
            b = types.SimpleNamespace(split_frontmatter=brain.split_frontmatter)
            g = brainui.Graph()
            for where in ("root/.claude", "root/sub/.claude", "other/.claude"):
                brainui.add_skill_dir(g, b, str(Path(d) / where), "bw")
            agents = [n for n in g.nodes if n["y"] == "agent"]
            self.assertEqual(len(agents), 2)                           # the changed copy stays its own node
            same = next(n for n in agents if n.get("a"))
            self.assertEqual(len(same["a"]), 1)
            self.assertIn("tmp", brainui.SCRATCH)

class Departments(unittest.TestCase):
    def setUp(self):
        self.d = brainui.Departments(brain, brain.load_config())

    def test_brain_files(self):
        b = str(brain.BRAIN)
        self.assertEqual(self.d.of(b), "brain")
        self.assertEqual(self.d.of(b + "/index.md"), "brain")
        self.assertEqual(self.d.of(b + "/notes/user-profile.md"), "brain")
        self.assertEqual(self.d.of(b + "/projects/acme-shop/notes/x.md"), "acme-shop")

    def test_home_areas(self):
        self.assertEqual(self.d.of(os.path.realpath(HOME + "/code") + "/acme/README.md"), "acme")
        self.assertEqual(self.d.of(HOME + "/Downloads/file.pdf"), "personal")
        self.assertEqual(self.d.of("/tmp/elsewhere.md"), "other")


class Compact(unittest.TestCase):
    def test_big_repo_collapses_and_ids_stay_valid(self):
        g = brainui.Graph()
        repo = g.add("memory", "big", "x", "repo", path="/r")
        small = g.add("memory", "small", "x", "repo", path="/s")
        for i in range(5):
            g.add("memory", f"d{i}.md", "x", "doc", path=f"/r/d{i}.md", r=repo)
        g.add("memory", "keep.md", "x", "doc", path="/s/keep.md", r=small)
        stats = {}
        out = brainui.compact(g, 3, stats)
        self.assertEqual([n["l"] for n in out.nodes], ["big", "small", "keep.md"])
        big = out.nodes[0]
        self.assertEqual((big.get("c"), big.get("n")), (1, 5))
        self.assertEqual(out.nodes[2]["r"], 1)
        self.assertTrue(all(n["i"] == i for i, n in enumerate(out.nodes)))
        self.assertEqual(len(stats["collapsed"]), 1)


class Routines(unittest.TestCase):
    def test_schedules_read_as_words(self):
        self.assertEqual(brainui.schedule_text('{"kind":"daily","time":"00:00"}'), "daily 00:00")
        self.assertEqual(brainui.schedule_text('{"kind":"weekly","weekday":1,"time":"09:00"}'), "Mondays 09:00")
        self.assertEqual(brainui.schedule_text('{"kind":"custom","expression":"0 12 * * *"}'), "cron 0 12 * * *")
        self.assertEqual(brainui.schedule_text("not json"), "")

    def test_no_openbot_database_means_no_routines(self):
        saved = brainui.OPENBOT_DB
        try:
            brainui.OPENBOT_DB = Path(tempfile.gettempdir()) / "no-such-openbot.db"
            self.assertEqual(brainui.openbot_routines(), [])
        finally:
            brainui.OPENBOT_DB = saved


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.doc = d / "visible.md"
        cls.doc.write_text("# Visible\nhello")
        (d / "hidden.md").write_text("not in the graph")
        cls.sub = d / "sub"
        cls.sub.mkdir()
        (cls.sub / "inside.md").write_text("revealed by expanding sub")
        cache = d / "graph.json"
        cache.write_text(json.dumps({"built": "test", "nodes": [
            {"i": 0, "y": "memory", "l": "visible.md", "g": "t", "k": "doc", "p": str(cls.doc)},
            {"i": 1, "y": "memory", "l": "sub", "g": "t", "k": "folder", "c": 1, "p": str(cls.sub)}], "links": []}))
        cls.token = brainui.load_token(d, rotate=True)
        cls.state = brainui.State(brain, brain.load_config(), cache, cls.token)
        cls.httpd = brainui.Server(("127.0.0.1", 0), brainui.make_handler(cls.state))
        cls.state.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def req(self, method, path, token=True, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.state.port, timeout=5)
        h = {"Host": host or f"127.0.0.1:{self.state.port}"}
        if token:
            h["X-Brain-Token"] = self.token
        c.request(method, path, headers=h)
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, body

    def test_token_file_is_private(self):
        mode = (Path(self.tmp.name) / "ui-token").stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_page_needs_the_token(self):
        self.assertEqual(self.req("GET", "/", token=False)[0], 403)
        status, body = self.req("GET", f"/?t={self.token}", token=False)
        self.assertEqual(status, 200)
        self.assertIn(self.token.encode(), body)

    def test_other_hosts_are_refused(self):
        self.assertEqual(self.req("GET", "/api/status", host="attacker.test")[0], 403)

    def test_api_needs_the_token(self):
        self.assertEqual(self.req("GET", "/api/graph", token=False)[0], 403)
        self.assertEqual(self.req("POST", "/api/rebuild", token=False)[0], 403)

    def test_files_in_the_graph_are_served(self):
        status, body = self.req("GET", "/api/file?p=" + str(self.doc))
        self.assertEqual(status, 200)
        self.assertIn("hello", json.loads(body)["text"])

    def test_files_outside_the_graph_are_refused(self):
        for p in [str(Path(self.tmp.name) / "hidden.md"), "/etc/passwd", str(self.doc.parent / ".." / "x.md"), "~/.zshrc"]:
            self.assertEqual(self.req("GET", "/api/file?p=" + p)[0], 403, p)

    def test_expand_only_folders_in_the_graph(self):
        status, body = self.req("GET", "/api/expand?p=" + str(self.sub))
        self.assertEqual(status, 200)
        self.assertEqual([n["l"] for n in json.loads(body)["nodes"]], ["inside.md"])
        self.assertEqual(self.req("GET", "/api/file?p=" + str(self.sub / "inside.md"))[0], 200)
        self.assertEqual(self.req("GET", "/api/expand?p=" + self.tmp.name)[0], 403)
        self.assertEqual(self.req("GET", "/api/expand?p=" + str(self.doc))[0], 403)
        self.assertEqual(self.req("GET", "/api/expand?p=/etc")[0], 403)

    def test_docs_pages_are_listed_and_served_outside_the_graph(self):
        status, body = self.req("GET", f"/?t={self.token}", token=False)
        self.assertNotIn(b"__BRAIN_DOCS__", body)
        docs = self.state.docs()
        self.assertEqual(docs[0]["f"], "docs/how-it-works.md")
        self.assertIn("AGENTS.md", [d["f"] for d in docs])
        self.assertIn(json.dumps(docs[0]["p"]).encode(), body)
        status, body = self.req("GET", "/api/file?p=" + self.state.guide)
        self.assertEqual(status, 200)
        self.assertIn("How the brain works", json.loads(body)["text"])

    def test_benchmark_needs_the_token_and_reports_results(self):
        self.assertEqual(self.req("GET", "/api/bench", token=False)[0], 403)
        self.assertEqual(self.req("POST", "/api/bench/check", token=False)[0], 403)
        status, body = self.req("GET", "/api/bench")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIn("totals", data["summary"])
        self.assertGreater(data["health"]["loaded_tokens"], 0)

    def test_retrieval_check_runs_without_logging(self):
        log = Path(brain.ASK_LOG)
        before = log.read_text() if log.exists() else None
        status, body = self.req("POST", "/api/bench/check")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["n"], len(data["cases"]))
        self.assertGreater(data["n"], 0)
        self.assertEqual(log.read_text() if log.exists() else None, before)

    def test_handoffs_need_the_token_and_list_open_before_done(self):
        self.assertEqual(self.req("GET", "/api/handoffs", token=False)[0], 403)
        status, body = self.req("GET", "/api/handoffs")
        self.assertEqual(status, 200)
        data = json.loads(body)
        states = [h["state"] for h in data["handoffs"]]
        self.assertEqual(states, sorted(states, key=lambda s: s != "open"))
        self.assertEqual(data["open"], states.count("open"))
        for h in data["handoffs"]:
            self.assertFalse(h["body"].startswith("---"))   # frontmatter is shown as metadata, not as text

    def test_status_reports_the_code_version(self):
        status, body = self.req("GET", "/api/status")
        self.assertEqual(json.loads(body)["code"], brainui.CODE_VERSION)

    def test_shutdown_needs_the_token_and_stops_the_server(self):
        self.assertEqual(self.req("POST", "/api/shutdown", token=False)[0], 403)
        state = brainui.State(brain, brain.load_config(), Path(self.tmp.name) / "none.json", self.token)
        httpd = brainui.Server(("127.0.0.1", 0), brainui.make_handler(state))
        state.port, state.httpd = httpd.server_address[1], httpd
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        self.assertIsNotNone(brainui.running_server(state.port, self.token))
        brainui.running_server(state.port, self.token, "POST", "/api/shutdown")
        t.join(3)
        httpd.server_close()
        self.assertFalse(t.is_alive())
        self.assertTrue(brainui.port_free(state.port))

    def test_docs_list_skips_secret_like_files(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "docs").mkdir()
            (Path(d) / "docs" / "extra.md").write_text("# Extra page\n")
            (Path(d) / "docs" / ".env.md").write_text("X=1\n")
            with tempfile.TemporaryDirectory() as e:
                (Path(e) / "docs").mkdir()
                (Path(e) / "docs" / "guide.md").write_text("# Guide page\n")
                docs = brainui.docs_list(Path(d), Path(e))
            self.assertEqual([(x["f"], x["t"], x["g"]) for x in docs],
                             [("docs/guide.md", "Guide page", "Guide"), ("docs/extra.md", "Extra page", "Background")])

    def test_open_is_post_only(self):
        self.assertEqual(self.req("GET", "/api/open?p=" + str(self.doc))[0], 404)

    def test_ask_answers_without_a_model(self):
        status, body = self.req("GET", "/api/ask?q=the%20and%20of")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["confidence"], "none")


if __name__ == "__main__":
    unittest.main()
