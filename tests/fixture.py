"""A throwaway brain for the tests: a git copy of example/, set as BRAIN_HOME before the CLI loads.

Importing this module is enough. The tests never read or write the machine's own brain (~/brain)
or its machine config (~/.config/agent-second-brain).
"""
import atexit
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
_tmp = tempfile.TemporaryDirectory(prefix="brain-test-")
atexit.register(_tmp.cleanup)
BRAIN = Path(_tmp.name) / "brain"
shutil.copytree(ENGINE / "example", BRAIN)
for args in (("init", "-q", "-b", "main"), ("config", "user.email", "test@example.invalid"),
             ("config", "user.name", "brain test"), ("add", "-A"), ("commit", "-q", "-m", "example brain")):
    subprocess.run(["git", "-C", str(BRAIN), *args], check=True, capture_output=True)
os.environ["BRAIN_HOME"] = str(BRAIN)
# machine config goes to a throwaway folder too: `brain init` in a test must never touch ~/.config
XDG = Path(_tmp.name) / "config"
os.environ["XDG_CONFIG_HOME"] = str(XDG)
