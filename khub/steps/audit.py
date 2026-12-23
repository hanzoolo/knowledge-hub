"""Step 2 (optional, `kh new --audit`): the definition audit.

ChatGPT and Gemini each define the plan's key terms separately, with a source.
One small Opus call settles each term's working definition and says what the two
disagreed on; a term counts as diverged when it names a real disagreement. (Word
overlap is recorded too, but it was a poor judge in the first live run: it
flagged 5 of 6 terms whose definitions differed only in wording.)

Output: 02-audit/terms.json, which replaces the plan's terms for the later
steps (Job.plan() reads it), and audit.md for the user.
"""

import re
from string import Template

from .. import formats, match, models, paths


PROMPT = """For a study pack on "$topic", give your working definition of each term below, as used in this field. Add one authoritative source (central bank, statistics office, textbook publisher, peer-reviewed paper) that defines it that way.

Terms:
$terms

Reply with ONE plain-text code block, one line per term, exactly:
<term> | <one-sentence definition> | <source url>
"""

RESOLVE = """Settle the working definitions for a study pack on "$topic". Two models defined each term independently.

$rows

For every term, give the definition the pack should use: precise, one sentence, and fair to real disagreements. Note in a few words what the two models disagreed on in substance, or "-" if they differ only in wording or emphasis.

Reply only with lines, one per term:
TERM | <term> | <definition> | <disagreement note or ->
"""


def overlap(a, b):
    ta, tb = set(match.tokens(a)), set(match.tokens(b))
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def run(job):
    if job.step_state("audit") == "done":
        return
    plan = job.plan()
    d = job.step_dir("audit")
    if not plan["terms"]:
        paths.write_json(d / "terms.json", [])
        job.set_step("audit", "done", terms=0)
        return
    terms = "\n".join(f"- {t['term']}" for t in plan["terms"])
    prompt = Template(PROMPT).substitute(topic=job.topic, terms=terms)
    got = {}
    for provider in ("chatgpt", "gemini"):
        reply = models.bridge(job, "audit", provider, prompt, d / f"{provider}.reply.md", provider)
        got[provider], _ = formats.parse_audit(reply)

    rows, table = [], []
    for t in plan["terms"]:
        key = t["term"].lower()
        a, b = got["chatgpt"].get(key, {}), got["gemini"].get(key, {})
        score = overlap(a.get("definition", ""), b.get("definition", ""))
        diverges = not a or not b  # refined below by Opus's disagreement note
        table.append({"term": t["term"], "plan": t["definition"], "chatgpt": a, "gemini": b,
                      "overlap": round(score, 2), "diverges": diverges})
        rows.append(f"{t['term']}{'  (one model gave no definition)' if diverges else ''}\n  plan: {t['definition']}\n"
                    f"  chatgpt: {a.get('definition', '(none)')}\n  gemini: {b.get('definition', '(none)')}")

    reply = models.opus(job, "audit", Template(RESOLVE).substitute(topic=job.topic, rows="\n\n".join(rows)),
                        paths.prompt_template("system"), d / "resolve.reply.md", "resolve terms")
    settled = {}
    for _raw, s in formats.lines_of(reply):
        f = formats.split_fields(s)
        if f[0].upper() == "TERM" and len(f) >= 3:
            settled[f[1].lower()] = {"definition": f[2], "note": f[3] if len(f) > 3 and f[3] != "-" else ""}

    out = []
    for row in table:
        s = settled.get(row["term"].lower(), {})
        sources = [x["url"] for x in (row["chatgpt"], row["gemini"]) if x.get("url")]
        out.append({"term": row["term"], "definition": s.get("definition") or row["plan"],
                    "note": s.get("note", ""), "sources": sources,
                    "diverged": row["diverges"] or bool(s.get("note"))})
    paths.write_json(d / "terms.json", out)
    md = ["# Definition audit", ""]
    for row, o in zip(table, out):
        md += [f"## {row['term']}" + ("  ⚠ the models diverged" if o["diverged"] else ""),
               f"- **Settled:** {o['definition']}" + (f"  *({o['note']})*" if o["note"] else ""),
               f"- ChatGPT: {row['chatgpt'].get('definition', '(none)')} <{row['chatgpt'].get('url', '')}>",
               f"- Gemini: {row['gemini'].get('definition', '(none)')} <{row['gemini'].get('url', '')}>",
               f"- word overlap {row['overlap']}", ""]
    paths.write_atomic(d / "audit.md", "\n".join(md))
    job.set_step("audit", "done", terms=len(out), diverged=sum(o["diverged"] for o in out))
