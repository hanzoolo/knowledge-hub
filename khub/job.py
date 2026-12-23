"""A research job: one folder, one job.json, a file per step's input and output.

Layout (NN = step number):
    job.json                 topic, options, step states, chat URLs, model usage
    log.txt                  one line per event, newest last
    01-plan/                 prompt, reply, plan.md (editable), plan.json (after approve)
    02-audit/  03-fill/  04-verify/  05-review/  06-grok/  07-merge/  08-write/
"""

import datetime as dt
import json
from pathlib import Path

from . import paths

STEPS = ["plan", "audit", "fill", "verify", "review", "grok", "merge", "write"]
STEP_DIRS = {name: f"{i:02d}-{name}" for i, name in enumerate(STEPS, 1)}


class JobError(Exception):
    """A problem the user has to act on (printed without a traceback)."""


class Job:
    def __init__(self, folder):
        self.dir = Path(folder)
        self.file = self.dir / "job.json"
        self.data = paths.read_json(self.file)
        if self.data is None:
            raise JobError(f"not a job folder: {self.dir}")
        for key, default in (("brief", None), ("origin", None), ("rounds", []), ("pid", None)):
            self.data.setdefault(key, default)
        self.on_event = None  # set by the pipeline: progress lines for `kh run --json`

    # ---- creation / lookup -------------------------------------------------
    @classmethod
    def create(cls, topic, chapters=None, cards=None, jobs_dir=None, brief=None, origin=None):
        jobs_dir = Path(jobs_dir or paths.jobs_dir())
        base = f"{dt.date.today().isoformat()}-{paths.slugify(topic, 40)}"
        folder, n = jobs_dir / base, 2
        while folder.exists():
            folder, n = jobs_dir / f"{base}-{n}", n + 1
        folder.mkdir(parents=True)
        data = {"topic": topic, "created": now(), "options": {"chapters": chapters, "cards": cards},
                "approved": False, "steps": {}, "chats": [], "usage": [], "published": None,
                "brief": brief, "origin": origin, "rounds": [], "pid": None}
        paths.write_json(folder / "job.json", data)
        if brief:
            from . import brief as brief_mod
            paths.write_atomic(folder / "00-brief.md", brief_mod.render(brief))
        return cls(folder)

    @classmethod
    def find(cls, name, jobs_dir=None):
        """A job by folder path, exact name, or unique name prefix/substring."""
        p = Path(name).expanduser()
        if (p / "job.json").exists():
            return cls(p)
        jobs_dir = Path(jobs_dir or paths.jobs_dir())
        if (jobs_dir / name / "job.json").exists():
            return cls(jobs_dir / name)
        hits = [d for d in sorted(jobs_dir.glob("*")) if (d / "job.json").exists() and name in d.name]
        if len(hits) == 1:
            return cls(hits[0])
        if not hits:
            raise JobError(f"no job matches {name!r} (see `kh list`)")
        raise JobError(f"{name!r} matches {len(hits)} jobs: " + ", ".join(h.name for h in hits))

    @staticmethod
    def all(jobs_dir=None):
        jobs_dir = Path(jobs_dir or paths.jobs_dir())
        return [Job(d) for d in sorted(jobs_dir.glob("*")) if (d / "job.json").exists()]

    # ---- state -------------------------------------------------------------
    @property
    def name(self):
        return self.dir.name

    @property
    def topic(self):
        return self.data["topic"]

    def save(self):
        paths.write_json(self.file, self.data)

    def step_dir(self, step):
        d = self.dir / STEP_DIRS[step]
        d.mkdir(exist_ok=True)
        return d

    def step_state(self, step):
        return self.data["steps"].get(step, {}).get("state", "todo")

    def set_step(self, step, state, **extra):
        rec = self.data["steps"].setdefault(step, {})
        if state != "failed":
            rec.pop("error", None)  # an earlier failed attempt's message no longer applies
        rec.update(state=state, at=now(), **extra)
        self.save()
        self.log(f"{step}: {state}" + (f" ({extra})" if extra else ""))

    def log(self, line):
        with open(self.dir / "log.txt", "a", encoding="utf-8") as f:
            f.write(f"{now()}  {line}\n")

    def progress(self, step, text):
        """A plain-words progress line ("asking Gemini, batch 1 of 3"): logged, and passed to
        whoever runs the pipeline (UYANIXUS reads them from `kh run --json`)."""
        self.log(f"{step}: {text}")
        if self.on_event:
            self.on_event({"event": "progress", "step": step, "text": text})

    def record_chat(self, step, provider, url, label):
        self.data["chats"].append({"step": step, "provider": provider, "url": url, "label": label, "at": now()})
        self.save()

    def record_usage(self, step, label, usage):
        self.data["usage"].append({"step": step, "label": label, "at": now(), **usage})
        self.save()

    def plan(self):
        plan = paths.read_json(self.dir / STEP_DIRS["plan"] / "plan.json")
        if plan is None:
            raise JobError("the plan isn't approved yet (`kh approve`)")
        audited = paths.read_json(self.dir / STEP_DIRS["audit"] / "terms.json")
        if audited:  # the definition audit's settled terms replace the plan's
            plan["terms"] = audited
        return plan


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def dump(obj):
    return json.dumps(obj, ensure_ascii=False)
