"""Where things live, and small file helpers. Standard library only.

STATE (jobs, caches) and PACKS (finished packs) are explicit overrides only.
Deliberately NOT derived from XDG_DATA_HOME: on this machine that is already set
to the real data dir, so a `${VAR:-default}` style fallback would silently point
tests at live state (same rule as the AI bridge's protocol.py).
"""

import json
import os
import re
import unicodedata
from pathlib import Path

PROMPTS = Path(__file__).resolve().parent / "prompts"


# Read on every call, not at import: a test that sets the variables after
# importing must never fall through to the real folders.
def state_dir():
    return Path(os.environ.get("KH_STATE") or Path.home() / ".local/share/knowledge-hub")


def jobs_dir():
    return state_dir() / "jobs"


def packs_dir():
    return Path(os.environ.get("KH_PACKS") or Path.home() / "Obsidian/ObsidianMain/knowledge-hub/packs")


def bridge_dir():
    return Path(os.environ.get("KH_BRIDGE") or Path.home() / "development/ai-bridge")


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_json(path, data):
    write_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def slugify(text, limit=48):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return text[:limit].rstrip("-") or "untitled"


def prompt_template(name):
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
