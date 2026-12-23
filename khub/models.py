"""The only module that talks to models.

bridge(): ChatGPT / Gemini / Grok through the AI bridge's `ask-<provider>`
          (logged-in web chats, one request at a time, a new chat per call).
opus():   Claude headless (`claude -p`), a fresh small context per call.

Every call is file-in, file-out: the prompt is saved next to the reply, and a
reply that already exists is returned as-is, so a re-run never pays twice.

Fakes for tests: KH_FAKE_MODELS=<dir> makes both functions read the reply from
<dir>/<reply path relative to the job folder> instead of calling anything.
"""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import paths
from .job import JobError

_URL_LINE = re.compile(r"^\[ask-\w+\] conversation: (\S+)", re.M)


class ModelUnavailable(JobError):
    """The model refused for a reason a retry won't fix today (e.g. Grok's free-tier limit)."""


def _cached(reply_path):
    p = Path(reply_path)
    if p.exists() and p.read_text(encoding="utf-8").strip():
        return p.read_text(encoding="utf-8")
    return None


def _fake(job, reply_path):
    rel = Path(reply_path).resolve().relative_to(job.dir.resolve())
    src = Path(os.environ["KH_FAKE_MODELS"]) / rel
    if not src.exists():
        raise JobError(f"fake model reply missing: {src}")
    text = src.read_text(encoding="utf-8")
    paths.write_atomic(reply_path, text)
    return text


# ---- web chats through the bridge ------------------------------------------------
LIMIT_WORDS = re.compile(r"limit reached|rate limit|usage limit|too many requests|quota", re.I)


def bridge(job, step, provider, prompt, reply_path, label, timeout=600, retries=1):
    """Send `prompt` (text) to a new chat with `provider`; return the reply text."""
    reply_path = Path(reply_path)
    prompt_path = reply_path.with_name(reply_path.name.replace(".reply.md", ".prompt.md"))
    paths.write_atomic(prompt_path, prompt)
    cached = _cached(reply_path)
    if cached is not None:
        return cached
    if os.environ.get("KH_FAKE_MODELS"):
        return _fake(job, reply_path)

    ask = paths.bridge_dir() / f"ask-{provider}"
    if not ask.exists():
        raise JobError(f"bridge command not found: {ask}")
    last = ""
    for attempt in range(retries + 1):
        job.log(f"{step}: ask-{provider} {label} (attempt {attempt + 1})")
        t0 = time.monotonic()
        r = subprocess.run([str(ask), "-f", str(prompt_path), "-t", str(timeout)],
                           capture_output=True, text=True)
        secs = round(time.monotonic() - t0)
        m = _URL_LINE.search(r.stderr)
        if m:
            job.record_chat(step, provider, m.group(1), label)
        if r.returncode == 0 and r.stdout.strip():
            paths.write_atomic(reply_path, r.stdout)
            job.log(f"{step}: {provider} replied in {secs}s, {len(r.stdout)} chars")
            return r.stdout
        if r.returncode == 3:
            raise JobError("the AI bridge isn't running: systemctl --user start ai-bridge")
        last = (r.stderr.strip() or r.stdout.strip())[-400:]
        if provider == "grok" and LIMIT_WORDS.search(last):
            raise ModelUnavailable(f"grok is out of free messages: {last}")
        job.log(f"{step}: {provider} failed (exit {r.returncode}, {secs}s): {last}")
        if attempt < retries:
            time.sleep(15)
    tries = "once" if retries == 0 else f"{retries + 1} times"
    raise JobError(f"{provider} failed {tries} on {label}: {last}")


# ---- Claude headless ------------------------------------------------------------
def claude_bin():
    # Hyprland's PATH lacks ~/.local/bin, so don't rely on PATH alone.
    return shutil.which("claude") or str(Path.home() / ".local/bin/claude")


def opus(job, step, prompt, system, reply_path, label, model="opus", timeout=900):
    """One fresh Claude call: no tools, no settings, no MCP, no saved session.

    Runs with the job folder as working directory (outside the vault), so no
    project CLAUDE.md is pulled into the context.
    """
    reply_path = Path(reply_path)
    prompt_path = reply_path.with_name(reply_path.name.replace(".reply.md", ".prompt.md"))
    paths.write_atomic(prompt_path, f"<!-- system -->\n{system}\n<!-- user -->\n{prompt}")
    cached = _cached(reply_path)
    if cached is not None:
        return cached
    if os.environ.get("KH_FAKE_MODELS"):
        return _fake(job, reply_path)

    cmd = [claude_bin(), "-p", prompt, "--model", model, "--system-prompt", system,
           "--tools", "", "--disable-slash-commands", "--strict-mcp-config",
           "--setting-sources", "", "--no-session-persistence", "--output-format", "json"]
    job.log(f"{step}: claude {model} {label}")
    t0 = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=job.dir, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise JobError(f"claude {model} took over {timeout}s on {label}") from None
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise JobError(f"claude {model} failed on {label}: {(r.stderr or r.stdout).strip()[-400:]}") from None
    if out.get("is_error") or not out.get("result"):
        raise JobError(f"claude {model} error on {label}: {str(out.get('result'))[:400]}")
    u = out.get("usage") or {}
    job.record_usage(step, label, {
        "model": model, "seconds": round(time.monotonic() - t0),
        "input": u.get("input_tokens", 0), "cache_write": u.get("cache_creation_input_tokens", 0),
        "cache_read": u.get("cache_read_input_tokens", 0), "output": u.get("output_tokens", 0),
        "cost_usd": out.get("total_cost_usd")})
    paths.write_atomic(reply_path, out["result"])
    return out["result"]
