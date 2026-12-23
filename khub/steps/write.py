"""Step 8: Opus writes each chapter in a fresh context from that chapter's merged cards.

Rejected claims are never shown to it. Afterwards the runner checks every [Sxx]
it cited exists in this chapter's sources, and lists unverified ones it used.

Output: 08-write/chNN.md (+ prompt/reply), report.json.
"""

import re
from string import Template

from .. import brief as brief_mod
from .. import models, paths

CITE = re.compile(r"\[(S\d{2,3})\]")


def chapter_material(plan, merged, ch):
    cards = [c for c in merged["cards"].values() if c["chapter"] == ch["n"]]
    ids = {c["id"] for c in cards}
    lines, allowed, unverified = [], set(), set()
    for card in cards:
        lines.append(f"\n{card['id']} | {card['type']} | {card['name']}")
        for cl in card["claims"]:
            if cl["status"] == "rejected":
                continue
            allowed.add(cl["source"])
            tag = cl["status"] + (", heterodox view" if cl["heterodox"] else "")
            lines.append(f"  [{cl['source']}] ({tag}) {cl['field']}: {cl['text']}")
            if cl["status"] == "unverified":
                unverified.add(cl["source"])
            if cl.get("counter"):
                c = cl["counter"]
                if c.get("source"):
                    allowed.add(c["source"])
                    lines.append(f"      other position [{c['source']}]: {c['text']}")
                else:
                    lines.append(f"      other position (no source given): {c['text']}")
    links = [f"- {l['from']} {l['kind'].replace('_', ' ')} {l['to']}" for l in plan["links"]
             if l["from"] in ids or l["to"] in ids]
    return cards, "\n".join(lines), links, allowed, unverified


def run(job):
    if job.step_state("write") == "done":
        return
    plan = job.plan()
    merged = paths.read_json(job.dir / "07-merge" / "merged.json")
    d = job.step_dir("write")
    chapters = plan["chapters"]
    terms = "\n".join(f"- {t['term']}: {t['definition']}" for t in plan["terms"]) or "- (none)"
    report = {}
    for i, ch in enumerate(chapters):
        cards, claims, links, allowed, unverified = chapter_material(plan, merged, ch)
        if not cards:
            report[ch["n"]] = {"skipped": "no filled cards"}
            continue
        n_claims = claims.count("\n  [")
        neighbours = ""
        if i > 0:
            neighbours += f"The previous chapter was \"{chapters[i - 1]['title']}\". "
        if i + 1 < len(chapters):
            neighbours += f"The next chapter is \"{chapters[i + 1]['title']}\"; leave its material for it."
        prompt = Template(paths.prompt_template("write")).substitute(
            n=int(ch["n"]), title=plan["title"], chapter=ch["title"], scope=ch["scope"] or "-",
            neighbours=("\n" + neighbours + "\n") if neighbours else "", terms=terms,
            links="\n".join(links) or "- (none)", claims=claims,
            words=f"{max(600, min(2200, n_claims * 70))}",
            audience=brief_mod.for_write(job.data.get("brief")))
        if not (d / f"ch{ch['n']}.reply.md").exists():
            job.progress("write", f"Opus is writing chapter {int(ch['n'])}: {ch['title']}")
        text = models.opus(job, "write", prompt, paths.prompt_template("system"),
                           d / f"ch{ch['n']}.reply.md", f"chapter {ch['n']}").strip()
        cited = CITE.findall(text)
        report[ch["n"]] = {
            "words": len(text.split()), "citations": len(cited),
            "unknown_sources": sorted(set(cited) - allowed),
            "unverified_used": sorted(set(cited) & unverified),
            "sources_unused": sorted(allowed - set(cited)),
        }
        paths.write_atomic(d / f"ch{ch['n']}.md", text + "\n")
    paths.write_json(d / "report.json", report)
    bad = {n: r["unknown_sources"] for n, r in report.items() if r.get("unknown_sources")}
    job.set_step("write", "done", chapters=len([r for r in report.values() if "words" in r]),
                 unknown_citations=bad)
