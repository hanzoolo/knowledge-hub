"""Publish a finished job as a plain pack folder that Obsidian (and the reader) can open.

<packs>/<slug>/
    pack.md            overview, verification summary, chapter list
    chapters/NN-*.md   the chapters, with their sources listed at the end
    cards/<id>-*.md    every card with its claims, statuses and passages
    sources.md         every source with the claims that use it
    sources.json       the same, for the reader app
    glossary.md        key terms
    provenance.md      models, chats, dates, tokens, checks
    manifest.json      what the reader loads first
Links are relative Markdown links, which work in Obsidian and in the reader.
"""

import datetime as dt
import re
from pathlib import Path

from . import paths, tiers
from .job import JobError

STATUS_MARK = {"verified": "✓", "corrected": "✎", "disputed": "⇄", "unverified": "?", "rejected": "✗"}
FORMAT = 1


def _dest(job, title, packs_dir):
    base = Path(packs_dir) / paths.slugify(title)
    dest, n = base, 2
    while dest.exists():
        man = paths.read_json(dest / "manifest.json") or {}
        if man.get("job") == job.name:
            return dest
        dest, n = Path(f"{base}-{n}"), n + 1
    return dest


def _q(text):
    return text.replace("\n", " ").strip()


def publish(job, packs_dir=None):
    plan = job.plan()
    merged = paths.read_json(job.dir / "07-merge" / "merged.json")
    report = paths.read_json(job.dir / "08-write" / "report.json")
    if merged is None or report is None:
        raise JobError("the job isn't finished: run `kh run` first")
    dest = _dest(job, plan["title"], packs_dir or paths.packs_dir())
    (dest / "chapters").mkdir(parents=True, exist_ok=True)
    (dest / "cards").mkdir(exist_ok=True)
    sources = {s["id"]: s for s in merged["sources"]}
    cards = merged["cards"]
    stats = merged["stats"]

    # who cites what
    uses = {sid: [] for sid in sources}
    for card in cards.values():
        for cl in card["claims"]:
            uses[cl["source"]].append((card, cl, "claim"))
            if cl.get("counter") and cl["counter"].get("source"):
                uses[cl["counter"]["source"]].append((card, cl, "counter"))

    # ---- chapters
    chapter_files, man_chapters = {}, []
    for ch in plan["chapters"]:
        if ch["n"] in report and "words" in report[ch["n"]]:
            chapter_files[ch["n"]] = f"chapters/{ch['n']}-{paths.slugify(ch['title'], 40)}.md"
    order = [c for c in plan["chapters"] if c["n"] in chapter_files]
    for i, ch in enumerate(order):
        body = (job.dir / "08-write" / f"ch{ch['n']}.md").read_text(encoding="utf-8").strip()
        nav = ["[← Pack](../pack.md)"]
        if i > 0:
            nav.insert(0, f"[← {order[i - 1]['title']}](../{chapter_files[order[i - 1]['n']]})")
        if i + 1 < len(order):
            nav.append(f"[{order[i + 1]['title']} →](../{chapter_files[order[i + 1]['n']]})")
        cited = sorted(set(re.findall(r"\[(S\d{2,3})\]", body)))
        src_lines = []
        for sid in cited:
            s = sources.get(sid)
            if s:
                st = sorted({cl["status"] for _, cl, _ in uses[sid]})
                src_lines.append(f"- **[{sid}]** [{s['badge']}] {s['title'] or tiers.host(s['url'])}: "
                                 f"<{s['url']}> ({', '.join(st)})")
        text = (f"# {int(ch['n'])}. {ch['title']}\n\n" + " · ".join(nav) + "\n\n" + body +
                "\n\n## Sources\n\n" + ("\n".join(src_lines) or "- none") +
                f"\n\nFull detail: [sources](../sources.md) · [cards](../pack.md#cards)\n")
        paths.write_atomic(dest / chapter_files[ch["n"]], text)
        r = report[ch["n"]]
        man_chapters.append({"n": ch["n"], "title": ch["title"], "scope": ch["scope"],
                             "file": chapter_files[ch["n"]], "words": r["words"],
                             "citations": r["citations"], "unknown_sources": r["unknown_sources"]})

    # ---- cards
    card_files = {}
    for cid, card in cards.items():
        f = f"cards/{cid}-{paths.slugify(card['name'], 40)}.md"
        card_files[cid] = f
        lines = [f"# {cid} · {card['name']}", "",
                 f"**{card['type'].title()}** · chapter {int(card['chapter'])}"
                 + (f" · focus: {card['focus']}" if card["focus"] else ""), ""]
        if card["flags"]:
            lines += [f"> [!warning] {fl}" for fl in card["flags"]] + [""]
        if not card["reviewed"]:
            lines += ["> [!warning] This card wasn't reviewed (the reviewer's reply was incomplete).", ""]
        for cl in card["claims"]:
            mark = STATUS_MARK[cl["status"]]
            s = sources[cl["source"]]
            lines.append(f"### {mark} {cl['id']} · {cl['field']}")
            lines.append(f"{cl['text']} **[{cl['source']}]** [{s['badge']}]"
                         + (" [DISSENT]" if cl["heterodox"] else ""))
            lines.append(f"*{cl['status']}: {cl['reason']}*")
            if cl["text"] != cl["original"]:
                lines.append(f"Originally: ~~{cl['original']}~~")
            if cl["passage"]:
                lines.append(f"> {_q(cl['passage'])}")
            if cl.get("note"):
                lines.append(f"*Reviewer note (unchecked):* {cl['note']}")
            if cl.get("counter"):
                c = cl["counter"]
                lines.append(f"**Other position:** {c['text']}" + (f" **[{c['source']}]**" if c.get("source") else ""))
            if cl.get("grok"):
                gk = cl["grok"]
                lines.append(f"**Grok's view ({gk['verdict']}):** {gk['note']}" + (f" <{gk['url']}>" if gk["url"] else ""))
            for fl in cl["flags"]:
                lines.append(f"- ⚠ {fl}")
            lines.append("")
        paths.write_atomic(dest / f, "\n".join(lines))

    # ---- sources.md / sources.json
    s_lines = ["# Sources", "", "Badges: " + " · ".join(f"[{k}] {v}" for k, v in tiers.LABELS.items()), ""]
    s_json = []
    for sid, s in sources.items():
        s_lines.append(f"## {sid} [{s['badge']}] {s['title'] or tiers.host(s['url'])}")
        s_lines.append(f"<{s['url']}>" + (f" · dated {s['page_date']}" if s["page_date"] else ""))
        claims = []
        for card, cl, role in uses[sid]:
            text = cl["counter"]["text"] if role == "counter" else cl["text"]
            passage = cl["counter"].get("passage", "") if role == "counter" else cl["passage"]
            s_lines.append(f"- {STATUS_MARK[cl['status']]} [{card['id']}.{cl['id']}](cards/"
                           f"{card_files[card['id']].split('/', 1)[1]}) {text}"
                           + (" *(other position)*" if role == "counter" else ""))
            if passage:
                s_lines.append(f"  > {_q(passage)}")
            claims.append({"card": card["id"], "card_name": card["name"], "claim": cl["id"],
                           "field": cl["field"], "text": text, "role": role, "status": cl["status"],
                           "reason": cl["reason"], "passage": passage, "heterodox": cl["heterodox"],
                           "flags": cl["flags"]})
        s_lines.append("")
        s_json.append({**s, "claims": claims})
    paths.write_atomic(dest / "sources.md", "\n".join(s_lines))
    paths.write_json(dest / "sources.json", s_json)

    # ---- glossary
    g = ["# Glossary", ""]
    for t in plan["terms"]:
        g.append(f"**{t['term']}**: {t['definition']}")
        if t.get("note"):
            g.append(f"*Definitions differ: {t['note']}*")
        if t.get("sources"):
            g.append("Sources: " + " · ".join(f"<{u}>" for u in t["sources"]))
        g.append("")
    paths.write_atomic(dest / "glossary.md", "\n".join(g))

    # ---- provenance
    usage = job.data["usage"]
    tok = lambda k: sum(u.get(k, 0) or 0 for u in usage)  # noqa: E731
    cost = sum(u.get("cost_usd") or 0 for u in usage)
    vstats = (paths.read_json(job.dir / "04-verify" / "verify.json") or {}).get("stats", {})
    fill = job.data["steps"].get("fill", {})
    sugg = paths.read_json(job.dir / "03-fill" / "suggestions.json") or []
    p = ["# Provenance", "",
         f"- **Topic:** {job.topic}", f"- **Job:** `{job.name}` (created {job.data['created'][:10]})",
         f"- **Published:** {dt.datetime.now().astimezone().isoformat(timespec='minutes')}",
         "- **Pipeline:** Opus plans → Gemini fills cards → the runner fetches every source and "
         "finds the passage → ChatGPT reviews each claim against it → merge → Opus writes each chapter",
         "", "## Verification", "",
         "Claims: " + " · ".join(f"{k} {v}" for k, v in stats.items()),
         "Source checks: " + " · ".join(f"{k} {v}" for k, v in vstats.items()),
         f"Fill: {fill.get('claims', 0)} claims in {fill.get('cards', 0)} cards, "
         f"{fill.get('rejects', 0)} unparsed lines, missing cards: {', '.join(fill.get('missing') or []) or 'none'}",
         "", "## Claude usage", "",
         f"{len(usage)} calls · input {tok('input')} + cache write {tok('cache_write')} + cache read "
         f"{tok('cache_read')} · output {tok('output')} tokens · ${cost:.2f} (list price)", ""]
    p += [f"- {u['step']} · {u['label']} · {u['model']} · {u['seconds']}s · out {u['output']}" for u in usage]
    p += ["", "## Web chats", ""]
    p += [f"- {c['step']} · {c['provider']} · {c['label']}: {c['url']}" for c in job.data["chats"]]
    if sugg:
        p += ["", "## Cards the filler suggested (not added)", ""]
        p += [f"- {s['type']} · {s['name']}: {s['why']}" for s in sugg]
    paths.write_atomic(dest / "provenance.md", "\n".join(p) + "\n")

    # ---- pack.md + manifest
    total = stats["total"] or 1
    good = stats["verified"] + stats["corrected"]
    pk = [f"# {plan['title']}", "", f"*Study pack on “{job.topic}”, made {dt.date.today().isoformat()}.*", "",
          f"**{good} of {stats['total']} claims verified ({round(100 * good / total)}%)** · "
          f"{stats['disputed']} disputed · {stats['unverified']} unverified · {stats['rejected']} rejected",
          "", "## Chapters", ""]
    pk += [f"{int(c['n'])}. [{c['title']}]({c['file']})" + (f": {c['scope']}" if c["scope"] else "")
           for c in man_chapters]
    pk += ["", "## Cards", ""]
    pk += [f"- [{cid} · {cards[cid]['name']}]({f})" for cid, f in card_files.items()]
    pk += ["", "## Also", "", "- [Sources](sources.md) · [Glossary](glossary.md) · [Provenance](provenance.md)", "",
           "Claim marks: ✓ verified · ✎ corrected · ⇄ disputed · ? unverified · ✗ rejected (left out)", ""]
    if plan["contested"]:
        pk += ["## Contested questions", ""]
        pk += [f"- **{c['question']}** Mainstream: {c['mainstream']}. Heterodox: {c['heterodox']}."
               for c in plan["contested"]]
    paths.write_atomic(dest / "pack.md", "\n".join(pk) + "\n")
    paths.write_json(dest / "manifest.json", {
        "format": FORMAT, "title": plan["title"], "topic": job.topic, "job": job.name,
        "published": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "stats": stats, "chapters": man_chapters,
        "cards": [{"id": cid, "type": c["type"], "name": c["name"], "chapter": c["chapter"],
                   "file": card_files[cid]} for cid, c in cards.items()],
        "terms": plan["terms"], "contested": plan["contested"],
        "files": {"pack": "pack.md", "sources": "sources.json", "glossary": "glossary.md",
                  "provenance": "provenance.md"}})
    job.data["published"] = str(dest)
    job.save()
    job.log(f"published to {dest}")
    return dest
