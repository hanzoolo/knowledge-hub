"""The research brief: what the user wants from a pack, settled in a UYANIXUS discussion
(or written by hand). Line format, one field per line; GOAL and CONTESTED may repeat:

    TOPIC | how money works in a modern economy
    TITLE | How Money Works
    LEVEL | beginner | intermediate | expert
    GOAL | Where does new money come from?
    CHAPTERS | 3
    CARDS | 12
    EMPHASIS | MECHANISM, INSTITUTION
    PREFER | central banks, peer-reviewed papers
    AVOID | blogs, news
    INCLUDE | one country as an example
    EXCLUDE | crypto
    CONTESTED | Does QE work?
    NOTES | any free text

Each step takes the part it needs: the plan gets all of it, the fill step the
source preferences, the write step the level and the goals.
"""

from . import formats

LIST_FIELDS = ("goal", "contested", "emphasis", "prefer", "avoid", "include", "exclude")
ONE_FIELDS = ("topic", "title", "level", "chapters", "cards", "notes")
LEVELS = ("beginner", "intermediate", "expert")


def parse(text):
    """Returns (brief dict, problems)."""
    b = {k: [] for k in LIST_FIELDS}
    b.update({k: "" for k in ONE_FIELDS})
    problems = []
    for raw, s in formats.lines_of(text, comments=True):
        f = formats.split_fields(s)
        key, rest = f[0].lower(), " | ".join(f[1:]).strip()
        if key in ("goals", "goal"):
            key = "goal"
        if key in LIST_FIELDS:
            if key in ("emphasis", "prefer", "avoid", "include", "exclude") and "," in rest:
                b[key] += [x.strip() for x in rest.split(",") if x.strip()]
            elif rest:
                b[key].append(rest)
        elif key in ONE_FIELDS:
            b[key] = rest
        else:
            problems.append(f"line not understood: {raw.strip()}")
    for key in ("chapters", "cards"):
        if b[key]:
            try:
                b[key] = int(b[key])
            except ValueError:
                problems.append(f"{key.upper()} must be a number, got {b[key]!r}")
                b[key] = ""
    if b["level"] and b["level"].lower() not in LEVELS:
        problems.append(f"LEVEL must be one of {', '.join(LEVELS)}")
    b["level"] = b["level"].lower()
    b["emphasis"] = [e.upper() for e in b["emphasis"] if e.upper() in formats.CARD_TYPES]
    if not b["topic"]:
        problems.append("a TOPIC line is required")
    return b, problems


def render(b):
    out = []
    for key in ("topic", "title", "level"):
        if b.get(key):
            out.append(f"{key.upper()} | {b[key]}")
    out += [f"GOAL | {g}" for g in b.get("goal", [])]
    for key in ("chapters", "cards"):
        if b.get(key):
            out.append(f"{key.upper()} | {b[key]}")
    for key in ("emphasis", "prefer", "avoid", "include", "exclude"):
        if b.get(key):
            out.append(f"{key.upper()} | {', '.join(b[key])}")
    out += [f"CONTESTED | {c}" for c in b.get("contested", [])]
    if b.get("notes"):
        out.append(f"NOTES | {b['notes']}")
    return "\n".join(out) + "\n"


def from_fields(d):
    """A brief from loose fields (e.g. UYANIXUS's MCP tool arguments): lists or strings."""
    b = {k: [] for k in LIST_FIELDS}
    b.update({k: "" for k in ONE_FIELDS})
    for k in ONE_FIELDS:
        if d.get(k) not in (None, ""):
            b[k] = d[k]
    for k in LIST_FIELDS:
        v = d.get(k if k != "goal" else "goals", d.get(k))
        if isinstance(v, str):
            v = [x.strip() for x in v.split("\n" if k in ("goal", "contested") else ",") if x.strip()]
        b[k] = list(v or [])
    text = render(b)
    return parse(text)


# ---- the pieces each prompt gets -----------------------------------------------------
def for_plan(b):
    if not b:
        return ""
    lines = ["The reader's brief, settled with them beforehand. Follow it:"]
    if b.get("level"):
        lines.append(f"- Reader's level: {b['level']}.")
    if b.get("goal"):
        lines.append("- The pack must answer these questions:")
        lines += [f"    - {g}" for g in b["goal"]]
    if b.get("emphasis"):
        lines.append(f"- Favour these card types: {', '.join(b['emphasis'])}.")
    if b.get("include"):
        lines.append(f"- Include: {'; '.join(b['include'])}.")
    if b.get("exclude"):
        lines.append(f"- Leave out: {'; '.join(b['exclude'])}.")
    if b.get("contested"):
        lines.append("- Debates the reader wants covered: " + "; ".join(b["contested"]) + ".")
    if b.get("notes"):
        lines.append(f"- Also: {b['notes']}")
    if b.get("title"):
        lines.append(f"- Use this pack title: {b['title']}")
    return "\n".join(lines) + "\n"


def for_fill(b):
    if not b or not (b.get("prefer") or b.get("avoid")):
        return ""
    out = ""
    if b.get("prefer"):
        out += f"- The reader prefers these sources: {', '.join(b['prefer'])}.\n"
    if b.get("avoid"):
        out += f"- Avoid these sources: {', '.join(b['avoid'])}.\n"
    return out


def for_write(b):
    if not b:
        return ""
    out = ""
    if b.get("level"):
        out += {"beginner": "The reader is a beginner: define every term the first time, and use everyday examples.",
                "intermediate": "The reader knows the basics: skip the most elementary definitions.",
                "expert": "The reader is an expert: be precise and dense, and focus on mechanisms and debates."
                }[b["level"]] + "\n"
    if b.get("goal"):
        out += ("Where this chapter's claims allow it, make sure these questions of the reader's get answered "
                "(and say so when the claims can't answer one):\n" + "".join(f"- {g}\n" for g in b["goal"]))
    return out
