"""Step 3: Gemini fills the cards, 4 per message, each claim with URL + key phrase + date.

Output: 03-fill/cards.json {id: {id, type, name, chapter, claims: [...]}},
suggestions.json, rejects.txt. Cards missing from a reply are asked for once more.
"""

from string import Template

from .. import brief as brief_mod
from .. import formats, models, paths

BATCH = 4


def _card_block(card, contested):
    _, fields = formats.CARD_TYPES[card["type"]]
    lines = [f"CARD {card['id']} | {card['type']} | {card['name']}",
             f"  focus: {card['focus'] or '-'}",
             f"  fields: {', '.join(fields)}"]
    for c in contested:
        if card["id"] in c["cards"]:
            lines.append(f"  contested: {c['question']}. Mainstream: {c['mainstream']}. "
                         f"Heterodox: {c['heterodox']}")
    return "\n".join(lines)


def _prompt(job, plan, cards):
    contested = plan["contested"]
    has_contested = any(card["id"] in c["cards"] for card in cards for c in contested)
    note = ""
    if has_contested:
        note = ("- Some cards touch a contested question. Give the mainstream position and the credible "
                "heterodox one, each from real literature. Start each heterodox claim with "
                "\"Heterodox view:\".\n")
    terms = "\n".join(f"- {t['term']}: {t['definition']}" for t in plan["terms"]) or "- (none)"
    return Template(paths.prompt_template("fill")).substitute(
        title=plan["title"], topic=job.topic, contested_note=note, terms=terms,
        sources=brief_mod.for_fill(job.data.get("brief")),
        cards="\n\n".join(_card_block(c, contested) for c in cards))


def fill_cards(job, plan, order, d, prefix="batch"):
    """Ask Gemini for `order` (plan cards), BATCH per message, missing ones once more.
    Returns (cards {id: plan card + claims}, suggestions, rejects, missing ids)."""
    batches = [order[i:i + BATCH] for i in range(0, len(order), BATCH)]
    filled, suggestions, rejects = {}, [], []

    def ask(cards, label):
        reply = models.bridge(job, "fill", "gemini", _prompt(job, plan, cards),
                              d / f"{label}.reply.md", label)
        got, sugg, rej = formats.parse_fill(reply)
        suggestions.extend(sugg)
        rejects.extend((label, raw, why) for raw, why in rej)
        wanted = {c["id"] for c in cards}
        for cid, card in got.items():
            if cid in wanted and card["claims"]:
                filled[cid] = card
            elif cid not in wanted:
                rejects.append((label, f"CARD {cid}", "card not asked for in this batch"))

    for i, batch in enumerate(batches, 1):
        job.progress("fill", f"asking Gemini for {', '.join(c['id'] for c in batch)} "
                             f"(message {i} of {len(batches)})")
        ask(batch, f"{prefix}-{i:02d}")
        missing = [c for c in batch if c["id"] not in filled]
        if missing:
            job.progress("fill", f"Gemini skipped {', '.join(c['id'] for c in missing)}; asking once more")
            ask(missing, f"{prefix}-{i:02d}-again")

    by_id = {c["id"]: c for c in plan["cards"]}
    cards = {}
    for cid in [c["id"] for c in order]:
        if cid not in filled:
            continue
        card = dict(by_id[cid])
        claims, seen = [], set()
        for cl in filled[cid]["claims"]:
            if cl["id"] in seen:  # duplicate numbering from the model: renumber
                cl["id"] = f"C{len(claims) + 1:02d}"
            seen.add(cl["id"])
            claims.append(cl)
        card["claims"] = claims
        cards[cid] = card
    missing = [c["id"] for c in order if c["id"] not in cards]
    job.progress("fill", f"Gemini filled {sum(len(c['claims']) for c in cards.values())} claims "
                         f"in {len(cards)} cards")
    return cards, suggestions, rejects, missing


def write_rejects(d, rejects):
    paths.write_atomic(d / "rejects.txt", "".join(f"[{lbl}] {why}: {raw.strip()}\n" for lbl, raw, why in rejects))


def run(job):
    if job.step_state("fill") == "done":
        return
    plan = job.plan()
    d = job.step_dir("fill")
    order = sorted(plan["cards"], key=lambda c: (c["chapter"], c["id"]))
    cards, suggestions, rejects, missing = fill_cards(job, plan, order, d)
    paths.write_json(d / "cards.json", cards)
    paths.write_json(d / "suggestions.json", suggestions)
    write_rejects(d, rejects)
    n_claims = sum(len(c["claims"]) for c in cards.values())
    job.set_step("fill", "done", cards=len(cards), claims=n_claims, missing=missing,
                 rejects=len(rejects), suggestions=len(suggestions))
