"""Regression tests for the brain CLI's git and mirror behaviour, run against a throwaway clone.

- `brain save` commits only memory files (index, log, notes, projects), never unrelated work in progress.
- A brain outside ~/brain (BRAIN_HOME) never rewrites the machine's Claude memory mirror.
"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import fixture  # sets BRAIN_HOME to a throwaway copy of example/

BRAIN_BIN = Path(__file__).resolve().parent.parent / "bin" / "brain"
REAL = fixture.BRAIN


def sh(*args, cwd=None, env=None):
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout


def mirrors():
    """Every machine file the brain might write (Claude memory mirrors, agent rule files), with its current hash."""
    out = {}
    files = list((Path.home() / ".claude" / "projects").glob("*/memory/MEMORY.md"))
    files += [Path.home() / ".codex" / "AGENTS.md", Path.home() / ".gemini" / "GEMINI.md"]
    for f in files:
        out[f] = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None
    return out


def load_cli():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("brain_cli_rules", str(BRAIN_BIN))
    spec = importlib.util.spec_from_loader("brain_cli_rules", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class RulesBlockTests(unittest.TestCase):
    def test_block_replaces_only_itself(self):
        b = load_cli()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "AGENTS.md"
            f.write_text("# My own rules\n\nkeep this\n")
            first = b.with_rules_block(f, f"{b.RULES_START} -->\nv1\n{b.RULES_END}")
            self.assertTrue(first.startswith("# My own rules\n\nkeep this\n\n"))
            f.write_text(first + "\nafter the block\n")
            second = b.with_rules_block(f, f"{b.RULES_START} -->\nv2\n{b.RULES_END}")
            self.assertIn("keep this", second)
            self.assertIn("after the block", second)
            self.assertIn("v2", second)
            self.assertNotIn("v1", second)
            self.assertEqual(second.count(b.RULES_START), 1)
            f.write_text(second)
            self.assertEqual(b.with_rules_block(f, f"{b.RULES_START} -->\nv2\n{b.RULES_END}"), second)

    def test_a_short_summary_with_one_link_is_not_a_link_list(self):
        b = load_cli()
        self.assertFalse(b.mostly_links("Part of [Locks](locks.md). " + "word " * 20, 22))
        self.assertTrue(b.mostly_links("- [A](a.md)\n- [B](b.md)\n- [C](c.md)\n", 3))
        self.assertTrue(b.mostly_links("See [[token-budget]].", 1))
        self.assertFalse(b.mostly_links("no links here at all", 4))

    def test_rules_point_at_the_brain_with_absolute_links(self):
        b = load_cli()
        text = b.render_agent_rules({}, "# Brain index\n\n## Global notes\n- [x](notes/x.md) — y\n")
        self.assertIn("brain ask", text)
        self.assertIn(f"]({b.tilde(b.BRAIN)}/notes/x.md)", text)
        self.assertIn("#### Global notes", text)
        self.assertTrue(text.startswith(b.RULES_START) and text.endswith(b.RULES_END))


@unittest.skipUnless((REAL / ".git").exists(), "needs the brain git repo")
class LibraryTests(unittest.TestCase):
    def test_one_file_per_repo_and_skill_and_the_shortest_path_wins(self):
        b = load_cli()
        root = "/lib"
        found = ["/lib/ecc/docs/ja-JP/skills/tdd/SKILL.md", "/lib/ecc/skills/tdd/SKILL.md",
                 "/lib/ecc/pi/core/skills/tdd/SKILL.md", "/lib/other/skills/tdd/SKILL.md"]
        self.assertEqual(b.library_files(found, [root]),
                         ["/lib/ecc/skills/tdd/SKILL.md", "/lib/other/skills/tdd/SKILL.md"])
        self.assertEqual(b.library_repo("/lib/ecc/skills/tdd/SKILL.md", [root + "/"]), "ecc")

    def test_a_library_skill_is_one_compact_entry_named_by_its_repo(self):
        b = load_cli()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "acme-tools" / "skills" / "lint" / "SKILL.md"
            f.parent.mkdir(parents=True)
            f.write_text("---\nname: lint\ndescription: Lint code fast\n---\n# Lint\n\n## Usage\nrun it\n\n## Flags\nmany\n")
            e = b.catalog_entry(str(f), "lib", 0.0, [d])
            self.assertEqual(e["repo"], "acme-tools")
            self.assertEqual(len(e["secs"]), 1)

    def test_the_library_stays_quiet_unless_the_question_asks_for_skills(self):
        b = load_cli()

        def cands():
            fields = [(b.tokens("token budget rules"), 1.0)]
            return [{"kind": "section", "project": "global", "lib": 0, "fields": fields},
                    {"kind": "section", "project": "lib", "lib": 1, "fields": fields}]
        plain = cands()
        b.score_candidates(plain, b.tokens("token budget"), None)
        self.assertLess(plain[1]["score"], plain[0]["score"] / 2)
        asked = cands()
        b.score_candidates(asked, b.tokens("token budget skill"), None)
        self.assertGreater(asked[1]["score"], asked[0]["score"] / 2)


class OpenBotAgentsTests(unittest.TestCase):
    def fake_openbot(self, d: Path) -> Path:
        import sqlite3
        ws = d / "agent-1"
        (ws / ".openbot").mkdir(parents=True)
        (ws / "AGENTS.md").write_text("# Ada\n\nRead roles/map-reviewer.md before each task.\n")
        (ws / ".openbot" / "skills-lock.json").write_text(json.dumps(
            {"skills": {"x": {"name": "Map check", "slug": "map-check", "version": 2, "bundleSha256": "abc"}}}))
        db = d / "openbot.db"
        con = sqlite3.connect(db)
        con.execute("create table projection_agents (agent_id text, agent_json text)")
        con.execute("create table projection_agent_routines (routine_id text, agent_id text, name text, instruction text, "
                    "active int, timezone text, limit_policy text, missed_policy text, run_in text)")
        con.execute("create table projection_routine_triggers (routine_id text, schedule_json text)")
        con.execute("insert into projection_agents values (?, ?)", ("a1", json.dumps({
            "id": "a1", "name": "Ada", "title": "map-reviewer", "model": "m", "access": "full",
            "threadId": "t-secret", "workspacePath": str(ws), "updatedAt": "now"})))
        con.execute("insert into projection_agent_routines values ('r1', 'a1', 'Nightly', 'DO NOT EXPORT', 1, "
                    "'America/Sao_Paulo', null, null, null)")
        con.execute("insert into projection_routine_triggers values ('r1', '{\"kind\":\"daily\",\"time\":\"07:00\"}')")
        con.commit()
        con.close()
        return db

    def test_manifest_keeps_settings_skills_and_schedules_but_not_instructions_or_ids(self):
        b = load_cli()
        with tempfile.TemporaryDirectory() as d:
            db = self.fake_openbot(Path(d))
            m = b.openbot_manifest(["Ada", "Ghost"], db)
            ada, ghost = m["agents"]
            self.assertEqual(ada["role_file"], "roles/map-reviewer.md")
            self.assertEqual(ada["skills"], [{"name": "Map check", "slug": "map-check", "version": 2}])
            self.assertEqual(ada["routines"][0]["schedule"], {"kind": "daily", "time": "07:00"})
            text = json.dumps(m)
            for leaked in ("DO NOT EXPORT", "t-secret", "workspacePath", "a1"):
                self.assertNotIn(leaked, text)
            self.assertTrue(ghost["missing"])

    def test_check_reports_a_stale_manifest_and_a_missing_role_file(self):
        b = load_cli()
        with tempfile.TemporaryDirectory() as d:
            db = self.fake_openbot(Path(d))
            repo = Path(d) / "repo"
            (repo / ".openbot" / "roles").mkdir(parents=True)
            ob = {"repo": str(repo), "dir": ".openbot", "agents": ["Ada"]}
            m = b.openbot_manifest(["Ada"], db)
            problems = b.openbot_drift(ob, ["Ada"], m, db)
            self.assertTrue(any("out of date" in p for p in problems))
            self.assertTrue(any("role file" in p for p in problems))
            (repo / ".openbot" / "agents.json").write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n")
            (repo / ".openbot" / "roles" / "map-reviewer.md").write_text("# Ada\n")
            self.assertEqual(b.openbot_drift(ob, ["Ada"], m, db), [])

    def test_pausing_a_routine_does_not_change_the_manifest(self):
        b = load_cli()
        with tempfile.TemporaryDirectory() as d:
            db = self.fake_openbot(Path(d))
            before = b.openbot_manifest(["Ada"], db)
            import sqlite3
            con = sqlite3.connect(db)
            con.execute("update projection_agent_routines set active = 0")
            con.commit()
            con.close()
            self.assertEqual(b.openbot_manifest(["Ada"], db), before)
            self.assertNotIn("active", before["agents"][0]["routines"][0])


class CloneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clone = Path(self.tmp.name) / "brain"
        sh("git", "clone", "-q", str(REAL), str(self.clone))
        sh("git", "config", "user.email", "test@example.invalid", cwd=self.clone)
        sh("git", "config", "user.name", "brain test", cwd=self.clone)
        self.env = {**os.environ, "BRAIN_HOME": str(self.clone)}

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, project):
        sh("python3", str(BRAIN_BIN), "save", "--name", "clone-test", "--type", "reference", "--project", project,
           "--desc", "throwaway note written by tests", "--body", "temporary", env=self.env)

    def test_save_commits_only_memory_files(self):
        for f, text in (("docs/design.md", "work in progress\n"), ("bin/wip.py", "x = 1\n")):
            (self.clone / f).parent.mkdir(parents=True, exist_ok=True)
            (self.clone / f).write_text(text)
        self.save("global")
        committed = sh("git", "show", "--name-only", "--format=", "HEAD", cwd=self.clone).split()
        self.assertIn("notes/clone-test.md", committed)
        self.assertTrue(all(p.split("/")[0] in {"index.md", "log.md", "map.md", "notes", "projects"} for p in committed), committed)
        dirty = sh("git", "status", "--porcelain", cwd=self.clone)
        self.assertIn("docs/", dirty)
        self.assertIn("bin/", dirty)

    def test_ask_is_logged_for_brain_usage(self):
        sh("python3", str(BRAIN_BIN), "ask", "merge tests", env=self.env)
        log = (self.clone / ".cache" / "ask-log.jsonl").read_text().splitlines()
        self.assertEqual(len(log), 1)
        self.assertEqual(json.loads(log[0])["q"], "merge tests")
        out = sh("python3", str(BRAIN_BIN), "usage", env=self.env)
        self.assertIn("1 calls", out)
        self.assertIn("merge tests", out)

    def test_a_note_wins_on_the_topic_it_is_named_for(self):
        # 2026-12-13: a question about a note's topic returned unrelated docs from ~, because the rerank
        # ignored the note's name and description.
        out = sh("python3", str(BRAIN_BIN), "ask", "--json", "tests before merge rule", cwd=str(Path.home()), env=self.env)
        self.assertTrue(json.loads(out)["evidence"][0]["path"].endswith("notes/tests-before-merge.md"), out[:300])

    def test_other_brains_leave_the_claude_mirror_alone(self):
        before = mirrors()
        self.save("acme-shop")
        self.assertEqual(mirrors(), before)




class RecallQualityTests(CloneTests):
    def brain(self, *args, check=True):
        r = subprocess.run(["python3", str(BRAIN_BIN), *args], env=self.env, capture_output=True, text=True)
        if check and r.returncode:
            raise AssertionError(r.stderr)
        return r

    def test_bench_scores_the_example_and_gates_on_min_hit1(self):
        r = json.loads(self.brain("bench", "--json").stdout)
        self.assertEqual((r["hit1"], r["hit3"], r["mrr"]), (1.0, 1.0, 1.0))
        (self.clone / "bench" / "retrieval.json").write_text(json.dumps([
            {"id": "wrong", "cwd": "~", "q": "tests before merge rule", "expect_path": ["notes/nowhere.md"]}]))
        bad = self.brain("bench", "--min-hit1", "0.9", check=False)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("below --min-hit1", bad.stderr)

    def test_evidence_says_where_it_comes_from_and_how_old_it_is(self):
        note = self.clone / "notes" / "tests-before-merge.md"
        note.write_text(note.read_text().replace("updated: 2026-12-15", "updated: 2020-01-01"))
        out = self.brain("ask", "--json", "tests before merge rule").stdout
        ev = json.loads(out)["evidence"][0]
        self.assertEqual((ev["trust"], ev["stale"]), ("note", True))
        text = self.brain("ask", "tests before merge rule").stdout
        self.assertIn("your note: a hint", text)
        self.assertIn("may be out of date", text)

    def test_trust_of_tells_notes_handoffs_docs_and_third_party_apart(self):
        b = load_cli()
        lib = Path(self.tmp.name) / "skills"
        cfg = {"projects": {"lib": {"library": True, "paths": [str(lib)]}}}
        self.assertEqual(b.trust_of(b.BRAIN / "notes" / "x.md", cfg), "note")
        self.assertEqual(b.trust_of(b.BRAIN / "projects" / "p" / "handoffs" / "open" / "h.md", cfg), "handoff")
        self.assertEqual(b.trust_of(lib / "repo" / "SKILL.md", cfg), "third-party")
        self.assertEqual(b.trust_of(Path(self.tmp.name) / "code" / "README.md", cfg), "doc")

    def test_save_and_lint_flag_a_note_on_the_same_topic(self):
        out = self.brain("save", "--name", "merge-rule-again", "--type", "feedback", "--project", "global",
                         "--desc", "Run the full test suite before any merge; never merge on a red build",
                         "--body", "Before merging, run the full test suite and never merge a red build.").stdout
        self.assertIn("same topic as notes/tests-before-merge.md", out)
        lint = self.brain("lint", check=False).stdout
        self.assertIn("same topic as", lint)
        quiet = self.brain("save", "--name", "office-plants", "--type", "user", "--project", "global",
                           "--desc", "The user keeps two ferns on the office window", "--body", "Two ferns.").stdout
        self.assertNotIn("same topic", quiet)

class InitTests(unittest.TestCase):
    def test_init_creates_a_working_brain_and_refuses_to_overwrite_one(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "mine"
            env = {**os.environ, "BRAIN_HOME": str(target), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
            out = sh("python3", str(BRAIN_BIN), "init", str(target), "--no-config", env=env)
            self.assertIn("brain_home = ", out)                              # says how to point the CLI at it
            for f in ("brain.json", "AGENTS.md", "CLAUDE.md", "index.md", "map.md", "log.md", ".gitignore"):
                self.assertTrue((target / f).is_file(), f)
            self.assertIn("brain: init", sh("git", "log", "--oneline", cwd=target))
            sh("python3", str(BRAIN_BIN), "save", "--name", "first", "--type", "user", "--project", "global",
               "--desc", "first note", "--body", "hello", env=env)
            self.assertIn("first", (target / "index.md").read_text())
            self.assertIn("update global/first", sh("git", "log", "--oneline", cwd=target).replace("save", "update"))
            again = subprocess.run(["python3", str(BRAIN_BIN), "init", str(target)], env=env, capture_output=True, text=True)
            self.assertNotEqual(again.returncode, 0)
            self.assertIn("already a brain", again.stderr + again.stdout)


class ConfigLayerTests(unittest.TestCase):
    def setUp(self):
        import sys
        sys.path.insert(0, str(BRAIN_BIN.parent))
        import brainconf
        self.c = brainconf
        self.file = brainconf.machine_config_file()
        self.saved = self.file.read_text() if self.file.exists() else None
        self.env = os.environ.pop("BRAIN_HOME")

    def tearDown(self):
        os.environ["BRAIN_HOME"] = self.env
        if self.saved is None:
            self.file.unlink(missing_ok=True)
        else:
            self.file.write_text(self.saved)

    def test_merge_replaces_plain_keys_and_appends_plus_keys(self):
        base = {"ui": {"skip": ["~/Library"], "port": 7787}, "projects": {}}
        self.assertEqual(self.c.merge(base, {"ui": {"skip+": ["~/big", "~/Library"]}})["ui"]["skip"], ["~/Library", "~/big"])
        self.assertEqual(self.c.merge(base, {"ui": {"skip": ["~/only"]}})["ui"]["skip"], ["~/only"])
        self.assertEqual(self.c.merge(base, {"ui": {"port": 9000}})["ui"], {"skip": ["~/Library"], "port": 9000})

    def test_engine_defaults_load_and_document_themselves(self):
        d = self.c.defaults()
        self.assertNotIn("_about", d)
        self.assertEqual(d["ui"]["port"], 7787)
        self.assertIn("~/Library", d["ui"]["skip"])

    def test_brain_home_comes_from_env_then_config_then_default(self):
        self.file.unlink(missing_ok=True)
        self.assertEqual(self.c.brain_home(), (Path.home() / "brain", "default"))
        self.c.write_machine_config({"brain_home": "~/elsewhere"})
        self.assertEqual(self.c.brain_home()[0], Path.home() / "elsewhere")
        self.assertTrue(self.c.brain_home()[1].startswith("config "))
        os.environ["BRAIN_HOME"] = "/tmp/from-env"
        try:
            self.assertEqual(self.c.brain_home(), (Path("/tmp/from-env"), "env BRAIN_HOME"))
        finally:
            del os.environ["BRAIN_HOME"]

    def test_machine_config_keeps_comments_and_ignores_unknown_keys(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text("# mine\nbrain_home = ~/a  # old\nsecret = x\n")
        self.c.write_machine_config({"brain_home": "~/b", "ui_port": "8000"})
        text = self.file.read_text()
        self.assertIn("# mine", text)
        self.assertEqual(self.c.machine_config(), {"brain_home": "~/b", "ui_port": "8000"})

    def test_init_saves_the_path_once_and_where_reports_it(self):
        self.file.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
            first, second = Path(d) / "one", Path(d) / "two"
            out = sh("python3", str(BRAIN_BIN), "init", str(first), env=env)
            self.assertIn("Saved brain_home", out)
            self.assertEqual(Path(self.c.machine_config()["brain_home"]).expanduser().resolve(), first.resolve())
            self.assertIn("(from config", sh("python3", str(BRAIN_BIN), "where", env=env))
            out = sh("python3", str(BRAIN_BIN), "init", str(second), env=env)
            self.assertIn("already points at", out)                        # not replaced without --force
            self.assertEqual(Path(self.c.machine_config()["brain_home"]).expanduser().resolve(), first.resolve())

if __name__ == "__main__":
    unittest.main()
