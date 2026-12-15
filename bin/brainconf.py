"""Where settings come from. Three layers, each overriding the one before:

1. engine defaults   <engine>/defaults.json                     (this repo; not edited by users)
2. machine config    ~/.config/agent-second-brain/config         (where the brain is on this machine; no repo)
3. the brain         <brain>/brain.json                          (projects, rules files, map tweaks; your repo)

The BRAIN_HOME environment variable overrides where the brain is. In brain.json a plain key replaces the
default and a key ending in "+" adds to a default list ("ui": {"skip+": ["~/big"]}).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
DEFAULTS_FILE = ENGINE / "defaults.json"
MACHINE_KEYS = ("brain_home", "ui_port")


def machine_config_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base).expanduser() / "agent-second-brain" / "config"


def machine_config() -> dict:
    """`key = value` lines; `#` starts a comment. Unknown keys are ignored."""
    out = {}
    f = machine_config_file()
    try:
        text = f.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = (x.strip() for x in line.split("=", 1))
            if k in MACHINE_KEYS and v:
                out[k] = v.strip("\"'")
    return out


def brain_home() -> tuple[Path, str]:
    """The brain folder and which layer chose it: env, config or default."""
    if os.environ.get("BRAIN_HOME"):
        return Path(os.environ["BRAIN_HOME"]).expanduser(), "env BRAIN_HOME"
    cfg = machine_config()
    if cfg.get("brain_home"):
        return Path(cfg["brain_home"]).expanduser(), f"config {machine_config_file()}"
    return Path.home() / "brain", "default"


def write_machine_config(values: dict) -> Path:
    """Set keys in the machine config, keeping its other lines and comments."""
    f = machine_config_file()
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else [
        "# agent-second-brain: settings for this machine only (see README, Configuration)."]
    done = set()
    for i, line in enumerate(lines):
        k = line.split("#", 1)[0].split("=", 1)[0].strip()
        if k in values:
            lines[i] = f"{k} = {values[k]}"
            done.add(k)
    lines += [f"{k} = {v}" for k, v in values.items() if k not in done]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f


def defaults() -> dict:
    try:
        data = json.loads(DEFAULTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.pop("_about", None)
    return data


def merge(base, over):
    """Overlay `over` on `base`: dicts merge key by key, a plain key replaces, `key+` appends to a list."""
    if not isinstance(base, dict) or not isinstance(over, dict):
        return over
    out = dict(base)
    for k, v in over.items():
        if k.endswith("+") and isinstance(v, list):
            k = k[:-1]
            cur = out.get(k)
            out[k] = (list(cur) if isinstance(cur, list) else []) + [x for x in v if not (isinstance(cur, list) and x in cur)]
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out
