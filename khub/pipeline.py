"""Runs a job's steps in order, resuming from the first unfinished one.

plan → (approve) → [audit] → fill → verify → review → [grok] → merge → write → publish
Steps in [] are optional (job option); a done step is skipped.

Progress goes to `emit(event dict)`: the CLI prints it as text, or as one JSON line
per event with `--json` (what UYANIXUS reads). While running, job.json holds the
runner's pid, so `kh status` can tell "running" from "stopped".
"""

import importlib
import os

from . import pack
from .job import JobError

ORDER = ["fill", "verify", "review", "merge", "write"]
OPTIONAL = {"audit": "fill", "grok": "merge"}  # optional step → runs before this one
LABELS = {"plan": "Planning (Opus)", "audit": "Definition audit", "fill": "Researching claims (Gemini)",
          "verify": "Checking every source", "review": "Reviewing claims (ChatGPT)",
          "grok": "Second look at disputes (Grok)", "merge": "Merging results",
          "write": "Writing chapters (Opus)", "publish": "Publishing the pack"}


def steps_for(job):
    order = list(ORDER)
    for step, before in OPTIONAL.items():
        if job.data["options"].get(step):
            order.insert(order.index(before), step)
    return order


def text_emit(echo=print):
    """The human form of the events (the old echo lines)."""
    def emit(ev):
        e = ev["event"]
        if e == "step" and ev["state"] == "running":
            echo(f"{ev['step']}: running…")
        elif e == "step" and ev["state"] == "done":
            extra = ", ".join(f"{k}={v}" for k, v in ev.get("record", {}).items() if k not in ("state", "at"))
            echo(f"{ev['step']}: done {extra}")
        elif e == "plan-ready":
            echo(f"plan ready for review: {ev['plan']}\n"
                 f"edit it if you like, then: kh approve {ev['job']} && kh run {ev['job']}")
        elif e == "published":
            echo(f"published: {ev['pack']}")
        elif e == "progress":
            pass  # in the log; the text form stays as terse as before
    return emit


def alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    try:  # a recycled pid that isn't kh's: check it's a python running kh
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ")
        return b"kh" in cmd or b"khub" in cmd
    except OSError:
        return False


def run(job, until=None, echo=print, emit=None):
    emit = emit or text_emit(echo)
    job.on_event = emit
    from .steps import plan as plan_step
    if job.step_state("plan") == "todo":
        emit({"event": "step", "step": "plan", "state": "running", "label": LABELS["plan"]})
        plan_step.run(job)
    if not job.data["approved"]:
        emit({"event": "plan-ready", "job": job.name, "plan": str(job.dir / "01-plan" / "plan.md")})
        return False
    if alive(job.data.get("pid")) and job.data["pid"] != os.getpid():
        raise JobError(f"this job is already running (pid {job.data['pid']})")
    job.data["pid"] = os.getpid()
    job.data.pop("stopped", None)
    job.save()
    try:
        for step in steps_for(job):
            if job.step_state(step) == "done":
                continue
            emit({"event": "step", "step": step, "state": "running", "label": LABELS[step]})
            mod = importlib.import_module(f".steps.{step}", __package__)
            try:
                mod.run(job)
            except JobError as e:
                job.set_step(step, "failed", error=str(e)[:500])
                emit({"event": "step", "step": step, "state": "failed", "label": LABELS[step],
                      "error": str(e)[:500]})
                raise
            emit({"event": "step", "step": step, "state": "done", "label": LABELS[step],
                  "record": job.data["steps"][step]})
            if step == until:
                return False
        emit({"event": "step", "step": "publish", "state": "running", "label": LABELS["publish"]})
        dest = pack.publish(job)
        emit({"event": "published", "job": job.name, "pack": str(dest)})
        return True
    except KeyboardInterrupt:                        # Stop (Ctrl+C, or the app's Stop button)
        job.data["stopped"] = True
        raise
    finally:
        job.data["pid"] = None
        job.save()


def summary(job):
    """Everything an app needs to show a job, as one dict (`kh status --json`)."""
    from . import paths
    steps = ["plan"] + steps_for(job)
    recs = job.data["steps"]
    failed = next((s for s in steps if recs.get(s, {}).get("state") == "failed"), None)
    running = alive(job.data.get("pid"))
    current = next((s for s in steps if recs.get(s, {}).get("state") != "done"), None)
    rounds = job.data.get("rounds") or []
    round_due = next((r for r in rounds if r.get("approved") and not r.get("done")), None)
    if running:
        state = "running"
    elif job.data.get("published") and current is None:
        # an approved extension round waits to run (or failed: `kh run` retries it)
        state = ("failed" if round_due.get("failed") else "stopped" if job.data.get("stopped")
                 else "approved") if round_due else "done"
    elif failed:
        state = "failed"
    elif not job.data["approved"]:
        state = {"todo": "planning", "review": "plan-ready"}.get(recs.get("plan", {}).get("state", "todo"),
                                                                "planning")
    elif current is None:
        state = "written"  # all steps done, not published (rare: publish failed)
    elif all(recs.get(s, {}).get("state") in (None, "todo") for s in steps_for(job)):
        state = "stopped" if job.data.get("stopped") else "approved"
    else:
        state = "stopped"
    merged = paths.read_json(job.dir / "07-merge" / "merged.json") or {}
    plan_title = (paths.read_json(job.dir / "01-plan" / "plan.json") or {}).get("title", "")
    current_label = LABELS.get(current, "") if current else ""
    if running and round_due:                       # an extension round: its own step
        current, current_label = job.data.get("round_step") or ("round", "Extending the pack")
    return {
        "job": job.name, "dir": str(job.dir), "topic": job.topic, "title": plan_title or job.topic,
        "created": job.data["created"], "origin": job.data.get("origin"), "approved": job.data["approved"],
        "state": state, "running": running, "pid": job.data.get("pid") if running else None,
        "current": current if state not in ("done",) else None,
        "current_label": current_label if state not in ("done",) else "",
        "failed": failed or ("round" if round_due and round_due.get("failed") and not running else None),
        "error": (recs.get(failed, {}).get("error") if failed else
                  round_due.get("failed") if round_due and not running else None),
        "steps": [{"step": s, "label": LABELS[s], **{k: v for k, v in recs.get(s, {"state": "todo"}).items()}}
                  for s in steps],
        "stats": merged.get("stats"), "pack": job.data.get("published"),
        "plan": str(job.dir / "01-plan" / "plan.md"), "brief": job.data.get("brief"),
        "rounds": rounds, "pending_round": next((r for r in rounds if not r.get("done")), None),
        "usage": {"calls": len(job.data["usage"]),
                  "output_tokens": sum(u.get("output", 0) for u in job.data["usage"]),
                  "cost_usd": round(sum(u.get("cost_usd") or 0 for u in job.data["usage"]), 2)},
    }
