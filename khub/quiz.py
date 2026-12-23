"""A multiple-choice quiz from a pack's verified claims (`kh quiz JOB`).

One Opus call writes the questions; the runner keeps only questions whose claim
exists and is verified or corrected, so every answer traces back to a checked
source. The quiz goes into the pack as quiz.json; the reader asks it and appends
your answers to quiz-results.jsonl next to it.

Line format:  Q | <chapter nn> | <card.claim> | <question> | <A> | <B> | <C> | <D> | <answer letter> | <why>
"""

import datetime as dt
from pathlib import Path

from . import formats, models, paths
from .job import STEP_DIRS, JobError

OK = ("verified", "corrected")

PROMPT = """Write a multiple-choice quiz for the study pack "{title}". Each question tests understanding (not wording) of exactly ONE of the checked claims below, and can be answered from that claim alone.

- {n} questions, spread across the cards{chapter_note}.
- 4 options: one correct, three plausible but clearly wrong for someone who understood the claim. Vary which letter is correct.
- "why" is one sentence explaining the right answer from the claim.
- Use only the facts in the claims.

Claims (ref | chapter | field: claim):
{claims}

Reply with lines only, one question per line, exactly:
Q | <chapter nn> | <card.claim ref> | <question> | <option A> | <option B> | <option C> | <option D> | <A|B|C|D> | <why>
"""


def make(job, n=15, chapter=None):
    pack_dir = job.data.get("published")
    if not pack_dir:
        raise JobError("the pack isn't published yet: run the job to the end first")
    merged = paths.read_json(job.dir / STEP_DIRS["merge"] / "merged.json")
    plan = job.plan()
    chapter = f"{int(chapter):02d}" if chapter else None
    claims = {}
    for cid, card in merged["cards"].items():
        if chapter and card["chapter"] != chapter:
            continue
        for cl in card["claims"]:
            if cl["status"] in OK:
                claims[f"{cid}.{cl['id']}"] = (card, cl)
    if len(claims) < 3:
        raise JobError("not enough verified claims for a quiz")
    listing = "\n".join(f"{ref} | {card['chapter']} | {cl['field']}: {cl['text']}"
                        for ref, (card, cl) in claims.items())
    d = job.dir / "09-quiz"
    d.mkdir(exist_ok=True)
    nth = len(list(d.glob("quiz-*.reply.md"))) + 1  # a new quiz each time; earlier replies stay
    text = PROMPT.format(title=plan["title"], n=n, claims=listing,
                         chapter_note=f" of chapter {int(chapter)}" if chapter else "")
    reply = models.opus(job, "quiz", text, paths.prompt_template("system"),
                        d / f"quiz-{nth}.reply.md", f"quiz {nth}")
    questions, dropped = parse(reply, claims, merged)
    out = {"title": plan["title"], "made": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
           "chapter": chapter, "questions": questions}
    path = Path(pack_dir) / "quiz.json"
    paths.write_json(path, out)
    job.log(f"quiz: {len(questions)} questions, {dropped} dropped → {path}")
    return {"path": str(path), "questions": questions, "dropped": dropped}


def parse(reply, claims, merged):
    sources = {s["id"]: s for s in merged["sources"]}
    questions, dropped = [], 0
    for _raw, s in formats.lines_of(reply):
        f = formats.split_fields(s)
        if f[0].upper() != "Q":
            continue
        if len(f) < 10:
            dropped += 1
            continue
        ref = f[2].upper().replace("/", ".").replace(" ", "")
        answer = f[8].strip().upper()[:1]
        if ref not in claims or answer not in "ABCD" or not answer:
            dropped += 1
            continue
        card, cl = claims[ref]
        src = sources.get(cl["source"], {})
        questions.append({
            "id": f"Q{len(questions) + 1:02d}", "chapter": card["chapter"], "ref": ref,
            "card_name": card["name"], "question": f[3], "options": f[4:8], "answer": "ABCD".index(answer),
            "why": " | ".join(f[9:]).strip(), "claim": cl["text"], "status": cl["status"],
            "passage": cl.get("passage", ""), "source": cl["source"], "badge": src.get("badge", ""),
            "url": src.get("url", "")})
    return questions, dropped


def results(pack_dir):
    """Per-chapter scores from quiz-results.jsonl: {chapter: {"right": n, "asked": n}}."""
    import json
    out = {}
    p = Path(pack_dir) / "quiz-results.jsonl"
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        s = out.setdefault(r.get("chapter", "?"), {"right": 0, "asked": 0})
        s["asked"] += 1
        s["right"] += 1 if r.get("right") else 0
    return out

