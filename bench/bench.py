#!/usr/bin/env python3
"""Default Claude Code vs brain-first: same questions, compare tokens, time and correctness.

Both arms run `claude -p` with the same model, tools, working folder and
`--setting-sources project,local` (no user hooks/plugins, so nothing but the
brain differs). The project CLAUDE.md and Claude's own per-project memory load
in both arms, as they do today.

  default  ~/.claude/CLAUDE.md is moved aside for the run (no brain index, no
           routing note); restored afterwards, even on Ctrl-C.
  brain    the real setup: ~/.claude/CLAUDE.md loads your brain's index.md and the
           "brain ask first" routing note.

Questions are yours: write them, with the answer each must contain, in <brain>/bench/questions.json
(see example/bench/questions.json in the engine). This calls a model: every question costs tokens.

Usage: python3 <engine>/bench/bench.py [--only id1,id2] [--arms default,brain] [--model sonnet]
Results: <brain>/bench/results/<YYYY-MM-DD-HHMM>.{json,md}   (<brain> is the folder `brain where` shows)
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import brainconf  # noqa: E402

HERE = brainconf.brain_home()[0] / "bench"   # questions and results live in the brain, not in the engine
GLOBAL_MD = Path.home() / ".claude" / "CLAUDE.md"
PARKED = GLOBAL_MD.with_name("CLAUDE.md.bench-off")
TOOLS = ["Read", "Grep", "Glob", "Bash(brain:*)", "Bash(rg:*)", "Bash(grep:*)", "Bash(ls:*)",
         "Bash(find:*)", "Bash(cat:*)", "Bash(head:*)", "Bash(sed:*)"]
SUFFIX = "\n\nAnswer in 1-3 sentences and name the file you got it from."


def restore_global():
    if PARKED.exists() and not GLOBAL_MD.exists():
        PARKED.rename(GLOBAL_MD)


def run_one(q: dict, arm: str, model: str) -> dict:
    cwd = os.path.expanduser(q["cwd"])
    cmd = ["claude", "-p", q["q"] + SUFFIX, "--output-format", "json", "--model", model,
           "--setting-sources", "project,local", "--no-session-persistence", "--max-turns", "15",
           "--allowedTools", *TOOLS]
    t0 = time.perf_counter()
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=420, stdin=subprocess.DEVNULL)
        data = json.loads(r.stdout or "{}")
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        data = {"result": f"ERROR: {e}", "usage": {}}
    wall = time.perf_counter() - t0
    u = data.get("usage") or {}
    in_tok = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    answer = str(data.get("result", ""))
    low = answer.lower()
    hits = [e for e in q["expect"] if e.lower() in low]
    return {
        "id": q["id"], "kind": q["kind"], "arm": arm, "ok": len(hits) >= q["min_hits"], "hits": hits,
        "in_tokens": in_tok, "out_tokens": u.get("output_tokens") or 0,
        "cost_usd": round(data.get("total_cost_usd") or 0, 4), "ms": int(data.get("duration_ms") or wall * 1000),
        "turns": data.get("num_turns"), "answer": answer.strip(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--arms", default="default,brain")
    ap.add_argument("--model", default="sonnet")
    a = ap.parse_args()
    questions = json.loads((HERE / "questions.json").read_text())
    if a.only:
        keep = set(a.only.split(","))
        questions = [q for q in questions if q["id"] in keep]
    restore_global()
    rows = []
    for arm in a.arms.split(","):
        if arm == "default" and GLOBAL_MD.exists():
            GLOBAL_MD.rename(PARKED)
        try:
            for q in questions:
                row = run_one(q, arm, a.model)
                rows.append(row)
                print(f"{arm:7} {q['id']:18} ok={row['ok']!s:5} in={row['in_tokens']:>7} "
                      f"out={row['out_tokens']:>5} {row['ms'] / 1000:6.1f}s turns={row['turns']}", flush=True)
        finally:
            restore_global()
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"{stamp}.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    md = report(rows, a.model)
    (out / f"{stamp}.md").write_text(md)
    print("\n" + md)


def report(rows, model) -> str:
    by = {(r["id"], r["arm"]): r for r in rows}
    ids = list(dict.fromkeys(r["id"] for r in rows))
    lines = [f"# Default vs brain ({dt.date.today()}, model {model})", "",
             "Rerun: `python3 <engine>/bench/bench.py` (questions in `bench/questions.json` of the brain).", "",
             "| Question | Kind | Default: tokens in / out · time · turns · correct | Brain: tokens in / out · time · turns · correct |",
             "|---|---|---|---|"]
    tot = {"default": [0, 0, 0, 0], "brain": [0, 0, 0, 0]}
    for i in ids:
        cells = []
        for arm in ("default", "brain"):
            r = by.get((i, arm))
            if not r:
                cells.append("—")
                continue
            t = tot[arm]
            t[0] += r["in_tokens"]; t[1] += r["out_tokens"]; t[2] += r["ms"]; t[3] += int(r["ok"])
            cells.append(f"{r['in_tokens']:,} / {r['out_tokens']:,} · {r['ms'] / 1000:.1f}s · {r['turns']} · {'✅' if r['ok'] else '❌'}")
        kind = next(r["kind"] for r in rows if r["id"] == i)
        lines.append(f"| {i} | {kind} | {cells[0]} | {cells[1]} |")
    n = len(ids)
    for arm in ("default", "brain"):
        t = tot[arm]
        lines.append(f"\n**{arm}:** {t[0]:,} input tokens, {t[1]:,} output tokens, {t[2] / 1000:.0f}s total, {t[3]}/{n} correct")
    lines.append("\nInput tokens = fresh + cache-read + cache-write. Answers are in the matching .json file.")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    try:
        main()
    finally:
        restore_global()
