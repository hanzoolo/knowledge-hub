"""kh: build verified study packs.

    kh new "topic" [--chapters N] [--cards N] [--audit] [--grok]
    kh new --brief brief.md [--origin ID]   start from a research brief (see khub/brief.py)
                                     → Opus plans it, then it stops for your review
    kh replan JOB "feedback"         Opus revises the plan from your feedback
    kh plan JOB                      show the plan (and a waiting extension round)
    kh plan-edit JOB --drop M02 [--drop-chapter 03]   remove cards/chapters from the plan
    kh approve JOB                   check the (edited) plan.md and approve it
    kh run JOB [--until STEP]        run / resume the remaining steps, then publish
    kh extend JOB --chapter "title | scope" | --question "…" | --suggestions [IDS…] | --retry-unverified
                                     plan more for an existing pack (approve, then run, as usual)
    kh quiz JOB [--n 15] [--chapter NN]   multiple-choice quiz from verified claims → pack/quiz.json
    kh status [JOB]                  steps, counts, where things are
    kh list                          all jobs
    kh redo JOB STEP                 redo a step (and everything after it)
    kh publish JOB                   write the pack folder again

Every command takes --json: one JSON object (or, for run/extend, one JSON line per
event), for apps such as UYANIXUS. JOB is a job folder name, or any unique part of one.
"""

import argparse
import datetime as dt
import json
import shutil
import sys

from . import brief as brief_mod
from . import pack, paths, pipeline
from .job import STEP_DIRS, STEPS, Job, JobError


def out(a, obj, text=None):
    if a.json:
        print(json.dumps(obj, ensure_ascii=False), flush=True)
    elif text is not None:
        print(text)


def emitter(a):
    if a.json:
        return lambda ev: print(json.dumps(ev, ensure_ascii=False), flush=True)
    return pipeline.text_emit()


def cmd_new(a):
    b = None
    if a.brief:
        b, problems = brief_mod.parse(open(a.brief, encoding="utf-8").read())
        if problems:
            raise JobError("the brief has problems:\n  " + "\n  ".join(problems))
    topic = a.topic or (b and b["topic"])
    if not topic:
        raise JobError("give a topic, or --brief FILE")
    chapters = a.chapters or (b and b.get("chapters")) or None
    cards = a.cards or (b and b.get("cards")) or None
    job = Job.create(topic, chapters=chapters, cards=cards, brief=b, origin=a.origin)
    job.data["options"].update(audit=a.audit, grok=a.grok)
    job.save()
    if not a.json:
        print(f"job: {job.name}\nfolder: {job.dir}")
    else:
        out(a, {"event": "created", "job": job.name, "dir": str(job.dir)})
    pipeline.run(job, emit=emitter(a))
    if a.json:
        out(a, {"event": "summary", **pipeline.summary(Job(job.dir))})


def cmd_replan(a):
    from .steps import plan as plan_step
    job = Job.find(a.job)
    plan = plan_step.replan(job, a.note)
    out(a, {"event": "plan-ready", **pipeline.summary(job)},
        f"revised plan: {len(plan['chapters'])} chapters, {len(plan['cards'])} cards → {job.dir / '01-plan/plan.md'}")


def cmd_plan(a):
    """The plan as it stands (parsed plan.md, or the approved plan.json), plus a waiting
    extension round's new material: what an app draws for review."""
    from . import extend, formats
    job = Job.find(a.job)
    src = job.dir / STEP_DIRS["plan"] / "plan.md"
    if not src.exists():
        raise JobError("no plan yet")
    plan, rejects = formats.parse_plan(src.read_text(encoding="utf-8"))
    if job.data["approved"]:
        plan = job.plan()
    problems = formats.check_plan(plan) + [f"line not understood: {r.strip()}" for r, _ in rejects]
    rnd = extend._unapproved(job)
    round_plan = None
    if rnd and rnd.get("file"):
        round_plan, rr = formats.parse_plan((job.dir / rnd["file"]).read_text(encoding="utf-8"))
        round_plan["problems"] = extend._check(plan, round_plan) + [f"line not understood: {r.strip()}" for r, _ in rr]
        round_plan["round"] = rnd["n"]
    data = {"job": job.name, "approved": job.data["approved"], "plan": plan, "problems": problems,
            "round": round_plan, "replans": job.data.get("replans", [])}
    if a.json:
        out(a, data)
        return
    print(formats.render_plan(plan))
    if problems:
        print("problems:\n  " + "\n  ".join(problems))


def cmd_plan_edit(a):
    from .steps import plan as plan_step
    job = Job.find(a.job)
    plan = plan_step.edit(job, drop_cards=a.drop or [], drop_chapters=a.drop_chapter or [])
    out(a, pipeline.summary(job), f"plan now: {len(plan['chapters'])} chapters, {len(plan['cards'])} cards")


def cmd_approve(a):
    from . import extend
    job = Job.find(a.job)
    if job.data["approved"]:
        rnd = extend.approve(job)  # a pending extension round
        out(a, pipeline.summary(job), f"approved round {rnd['n']}: {len(rnd['cards'])} cards\n"
                                      f"next: kh run {job.name}")
        return
    from .steps import plan as plan_step
    plan = plan_step.approve(job)
    out(a, pipeline.summary(job),
        f"approved: {plan['title']}: {len(plan['chapters'])} chapters, {len(plan['cards'])} cards, "
        f"{len(plan['terms'])} terms, {len(plan['contested'])} contested questions\nnext: kh run {job.name}")


def cmd_run(a):
    from . import extend
    job = Job.find(a.job)
    emit = emitter(a)
    try:
        waiting = extend._unapproved(job)
        if waiting:
            raise JobError(f"round {waiting['n']} is waiting for approval: kh approve {job.name}")
        if extend.pending(job):
            extend.run(job, emit=emit)
        else:
            pipeline.run(job, until=a.until, emit=emit)
    except JobError as e:
        if a.json:
            emit({"event": "error", "message": str(e)})
        raise
    if a.json:
        emit({"event": "summary", **pipeline.summary(Job(job.dir))})


def cmd_extend(a):
    from . import extend
    job = Job.find(a.job)
    modes = [m for m in ("chapter", "question", "suggestions", "retry_unverified")
             if getattr(a, m) not in (None, False)]
    if len(modes) != 1:
        raise JobError("give exactly one of --chapter, --question, --suggestions, --retry-unverified")
    mode = modes[0]
    rnd = extend.start(job, mode, getattr(a, mode), emit=emitter(a))
    out(a, {"event": "round", **pipeline.summary(Job(job.dir))},
        f"round {rnd['n']} planned ({rnd['kind']}): {len(rnd['cards'])} cards, {len(rnd.get('claims', []))} claims\n"
        + ("review it, then: " if rnd.get("needs_approval") else "") + f"kh approve {job.name} && kh run {job.name}")


def cmd_quiz(a):
    from . import quiz
    job = Job.find(a.job)
    q = quiz.make(job, n=a.n, chapter=a.chapter)
    out(a, {"event": "quiz", "path": q["path"], "questions": len(q["questions"]), "dropped": q["dropped"]},
        f"quiz: {len(q['questions'])} questions ({q['dropped']} dropped) → {q['path']}")


def cmd_status(a):
    jobs = [Job.find(a.job)] if a.job else Job.all()[-1:]
    if not jobs:
        out(a, {"jobs": []}, "no jobs yet: kh new \"topic\"")
        return
    job = jobs[0]
    s = pipeline.summary(job)
    if a.json:
        out(a, s)
        return
    print(f"{job.name}: {job.topic}  [{s['state']}]\n  folder: {job.dir}")
    if s["pack"]:
        print(f"  pack:   {s['pack']}")
    for st in s["steps"]:
        extra = ", ".join(f"{k}={v}" for k, v in st.items() if k not in ("step", "label", "state", "at"))
        print(f"  {st['step']:7} {st['state']:8} {extra}")
    for r in s["rounds"]:
        print(f"  round {r['n']}: {r['kind']} · {len(r['cards'])} cards · "
              f"{'done' if r.get('done') else 'approved' if r.get('approved') else 'awaiting approval'}")
    u = s["usage"]
    if u["calls"]:
        print(f"  claude: {u['calls']} calls, {u['output_tokens']} output tokens, ${u['cost_usd']:.2f} list price")


def cmd_list(a):
    jobs = Job.all()
    if a.json:
        out(a, {"jobs": [pipeline.summary(j) for j in jobs]})
        return
    for job in jobs:
        s = pipeline.summary(job)
        print(f"{job.name:50} {s['state']:11} {s['pack'] or ''}")


def cmd_redo(a):
    job = Job.find(a.job)
    if a.step not in STEPS or a.step == "plan":
        raise JobError(f"step must be one of {', '.join(STEPS[1:])} (to redo the plan, make a new job)")
    if a.step not in pipeline.steps_for(job):
        raise JobError(f"this job doesn't use the {a.step} step")
    later = [s for s in STEPS[STEPS.index(a.step):] if s in pipeline.steps_for(job)]
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    for step in later:
        d = job.dir / STEP_DIRS[step]
        if d.exists():
            keep = d / "cache"  # fetched pages stay: a redo re-checks, it doesn't re-download
            if step == "verify" and keep.exists():
                tmp = job.dir / f".cache-{stamp}"
                keep.rename(tmp)
            trash = job.dir / "trash" / f"{stamp}-{STEP_DIRS[step]}"
            trash.parent.mkdir(exist_ok=True)
            shutil.move(str(d), str(trash))
            if step == "verify" and (job.dir / f".cache-{stamp}").exists():
                (job.dir / STEP_DIRS[step]).mkdir()
                (job.dir / f".cache-{stamp}").rename(job.dir / STEP_DIRS[step] / "cache")
        job.data["steps"].pop(step, None)
    job.save()
    job.log(f"redo from {a.step}: {', '.join(later)} moved to trash/")
    out(a, pipeline.summary(job),
        f"cleared {', '.join(later)} (old files in {job.dir / 'trash'}); now: kh run {job.name}")


def cmd_publish(a):
    dest = pack.publish(Job.find(a.job))
    out(a, {"event": "published", "pack": str(dest)}, str(dest))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kh", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("new", parents=[common], help="create a job and plan it")
    p.add_argument("topic", nargs="?")
    p.add_argument("--brief", help="a research brief file (khub/brief.py)")
    p.add_argument("--origin", help="who asked: e.g. a UYANIXUS conversation id")
    p.add_argument("--chapters", type=int)
    p.add_argument("--cards", type=int, help="at most this many cards in total")
    p.add_argument("--audit", action="store_true", help="definition audit before filling")
    p.add_argument("--grok", action="store_true", help="Grok second look at disputed claims")
    p.set_defaults(fn=cmd_new)

    p = sub.add_parser("replan", parents=[common], help="Opus revises the plan from your feedback")
    p.add_argument("job")
    p.add_argument("note")
    p.set_defaults(fn=cmd_replan)

    p = sub.add_parser("plan", parents=[common], help="show the plan (and a waiting round)")
    p.add_argument("job")
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("plan-edit", parents=[common], help="drop cards or chapters from the plan")
    p.add_argument("job")
    p.add_argument("--drop", nargs="+", metavar="CARD")
    p.add_argument("--drop-chapter", nargs="+", metavar="NN")
    p.set_defaults(fn=cmd_plan_edit)

    for name, fn in (("approve", cmd_approve), ("publish", cmd_publish)):
        p = sub.add_parser(name, parents=[common])
        p.add_argument("job")
        p.set_defaults(fn=fn)

    p = sub.add_parser("run", parents=[common])
    p.add_argument("job")
    p.add_argument("--until", choices=STEPS[1:], help="stop after this step")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("extend", parents=[common], help="plan more research for an existing pack")
    p.add_argument("job")
    p.add_argument("--chapter", help='"title | scope" of a new chapter')
    p.add_argument("--question", help="a question the pack should answer")
    p.add_argument("--suggestions", nargs="*", metavar="N",
                   help="research the cards the filler suggested (all, or these numbers)")
    p.add_argument("--retry-unverified", action="store_true",
                   help="find other sources for claims that couldn't be checked")
    p.set_defaults(fn=cmd_extend)

    p = sub.add_parser("quiz", parents=[common], help="multiple-choice quiz from verified claims")
    p.add_argument("job")
    p.add_argument("--n", type=int, default=15)
    p.add_argument("--chapter")
    p.set_defaults(fn=cmd_quiz)

    p = sub.add_parser("status", parents=[common])
    p.add_argument("job", nargs="?")
    p.set_defaults(fn=cmd_status)
    sub.add_parser("list", parents=[common]).set_defaults(fn=cmd_list)
    p = sub.add_parser("redo", parents=[common])
    p.add_argument("job")
    p.add_argument("step")
    p.set_defaults(fn=cmd_redo)

    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except JobError as e:
        if getattr(a, "json", False) and a.cmd not in ("run",):
            print(json.dumps({"event": "error", "message": str(e)}, ensure_ascii=False), flush=True)
        print(f"kh: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nkh: stopped; `kh run` resumes where it left off", file=sys.stderr)
        return 130
    return 0
