"""Step 1: Opus turns the topic into chapters, terms, cards, links, contested questions.

Writes 01-plan/plan.md in the line format, which the user can edit. `kh approve`
parses and checks it into plan.json, the gate before any web-chat work starts.
"""

from string import Template

from .. import brief as brief_mod
from .. import formats, models, paths
from ..job import JobError
from ..job import now as job_now

HEADER = """\
# Plan for: {topic}
# Edit freely, then run `kh approve {job}`. Lines starting with # are ignored.
# Formats: CHAPTER | nn | title | scope    TERM | term | definition
#          CARD | id | TYPE | name | chapter nn | focus    LINK | id | kind | id
#          CONTESTED | question | mainstream | heterodox | card ids
# Card types (id letter): {types}
"""


def run(job):
    if job.step_state("plan") in ("review", "done"):
        return
    d = job.step_dir("plan")
    opts = job.data["options"]
    limits = []
    if opts.get("chapters"):
        limits.append(f"Make exactly {opts['chapters']} chapter(s).")
    if opts.get("cards"):
        limits.append(f"Use at most {opts['cards']} cards in total.")
    if not limits:
        limits.append("Use 4 to 8 chapters with 3 to 8 cards each.")
    card_types = "\n".join(f"- {t} ({p}): {', '.join(fields)}" for t, (p, fields) in formats.CARD_TYPES.items())
    prompt = Template(paths.prompt_template("plan")).substitute(
        topic=job.topic, limits=" ".join(limits), card_types=card_types,
        brief=brief_mod.for_plan(job.data.get("brief")))
    reply = models.opus(job, "plan", prompt, paths.prompt_template("system"),
                        d / "plan.reply.md", "plan")
    write_plan_md(job, reply)


def write_plan_md(job, text):
    """Parse a plan in line format and write the editable plan.md (problems as comments)."""
    plan, rejects = formats.parse_plan(text)
    problems = formats.check_plan(plan)
    out = HEADER.format(topic=job.topic, job=job.name,
                        types=", ".join(f"{t} {p}" for t, (p, _) in formats.CARD_TYPES.items()))
    if rejects or problems:
        out += "#\n# PROBLEMS to fix before approving:\n"
        out += "".join(f"#   {p}\n" for p in problems)
        out += "".join(f"#   unparsed: {raw.strip()}  ({why})\n" for raw, why in rejects)
    out += "\n" + formats.render_plan(plan)
    paths.write_atomic(job.step_dir("plan") / "plan.md", out)
    job.set_step("plan", "review", cards=len(plan["cards"]), chapters=len(plan["chapters"]),
                 problems=len(problems) + len(rejects))
    return plan


def current(job):
    """The plan as it stands in plan.md (parsed), before or after approval."""
    src = job.step_dir("plan") / "plan.md"
    if not src.exists():
        raise JobError("no plan yet")
    return formats.parse_plan(src.read_text(encoding="utf-8"))[0]


def _not_approved(job):
    if job.data["approved"]:
        raise JobError("the plan is already approved; use `kh extend` to add to the pack")


def replan(job, note):
    """Opus revises the current plan from the user's feedback (no chat tokens)."""
    _not_approved(job)
    plan = current(job)
    n = len(job.data.setdefault("replans", [])) + 2
    prompt = Template(paths.prompt_template("replan")).substitute(
        topic=job.topic, brief=brief_mod.for_plan(job.data.get("brief")),
        plan=formats.render_plan(plan), note=note.strip())
    reply = models.opus(job, "plan", prompt, paths.prompt_template("system"),
                        job.step_dir("plan") / f"plan-{n}.reply.md", f"replan {n}")
    job.data["replans"].append({"note": note.strip(), "at": job_now()})
    job.save()
    return write_plan_md(job, reply)


def edit(job, drop_cards=(), drop_chapters=()):
    """Deterministic edits for the app's ✕ buttons: drop cards or whole chapters (with their
    cards), and every link or contested mention of a dropped card."""
    _not_approved(job)
    plan = current(job)
    drop_ch = {f"{int(c):02d}" for c in drop_chapters}
    gone = {c.upper() for c in drop_cards} | {c["id"] for c in plan["cards"] if c["chapter"] in drop_ch}
    unknown = {c.upper() for c in drop_cards} - {c["id"] for c in plan["cards"]}
    if unknown:
        raise JobError(f"no such card: {', '.join(sorted(unknown))}")
    plan["chapters"] = [c for c in plan["chapters"] if c["n"] not in drop_ch]
    plan["cards"] = [c for c in plan["cards"] if c["id"] not in gone]
    plan["links"] = [l for l in plan["links"] if l["from"] not in gone and l["to"] not in gone]
    for c in plan["contested"]:
        c["cards"] = [x for x in c["cards"] if x not in gone]
    return write_plan_md(job, formats.render_plan(plan))


def approve(job):
    """Parse the (possibly edited) plan.md; on success write plan.json. Returns the plan."""
    d = job.step_dir("plan")
    src = d / "plan.md"
    if not src.exists():
        raise JobError("no plan yet: run `kh run` first")
    plan, rejects = formats.parse_plan(src.read_text(encoding="utf-8"))
    problems = formats.check_plan(plan)
    problems += [f"line not understood: {raw.strip()}  ({why})" for raw, why in rejects]
    if problems:
        raise JobError("the plan has problems:\n  " + "\n  ".join(problems))
    if not plan["title"]:
        plan["title"] = job.topic
    paths.write_json(d / "plan.json", plan)
    job.data["approved"] = True
    job.set_step("plan", "done", cards=len(plan["cards"]), chapters=len(plan["chapters"]))
    return plan
