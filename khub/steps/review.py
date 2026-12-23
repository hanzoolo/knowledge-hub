"""Step 5: ChatGPT reviews each claim against the real passage; returns only patches.

Every reply must end with `END REVIEWED <card ids>`: an empty reply is then
"all fine", never "cut off". A batch without it is asked once more in a new chat;
if it's still missing, its cards are recorded as unreviewed.

Output: 05-review/review.json {patches, unreviewed, rejects}.
"""

from string import Template

from .. import formats, models, paths

BATCH = 4


def _claims_block(cards, checks):
    out = []
    for card in cards:
        out.append(f"### {card['id']} | {card['type']} | {card['name']}")
        for cl in card["claims"]:
            chk = checks[card["id"]]["claims"][cl["id"]]
            src = f"{cl['url']} [{chk['badge']}]" + (f", dated {cl['date']}" if cl["date"] else "")
            if chk["passage"]:
                ev = f"passage ({chk['status']}, match {chk['score']:.2f}): \"{chk['passage']}\""
            else:
                ev = f"no passage: {chk['status']} ({chk['reason']})"
            out.append(f"{card['id']}.{cl['id']} | {cl['field']} | {cl['text']}\n"
                       f"    source: {src}\n    {ev}")
        out.append("")
    return "\n".join(out)


def review_cards(job, plan, cards, checks, d, prefix="batch"):
    """ChatGPT reviews `cards` (list) against `checks`. Returns (patches, unreviewed ids, rejects)."""
    batches = [cards[i:i + BATCH] for i in range(0, len(cards), BATCH)]
    patches, unreviewed, rejects = [], [], []
    for i, batch in enumerate(batches, 1):
        ids = " ".join(c["id"] for c in batch)
        job.progress("review", f"ChatGPT is reviewing {', '.join(c['id'] for c in batch)} "
                               f"(message {i} of {len(batches)})")
        prompt = Template(paths.prompt_template("review")).substitute(
            title=plan["title"], topic=job.topic, claims=_claims_block(batch, checks), card_ids=ids)
        valid = {(c["id"], cl["id"]) for c in batch for cl in c["claims"]}
        for label in (f"{prefix}-{i:02d}", f"{prefix}-{i:02d}-again"):
            reply = models.bridge(job, "review", "chatgpt", prompt, d / f"{label}.reply.md", label)
            got, reviewed, rej = formats.parse_review(reply)
            if reviewed is not None:
                break
            job.progress("review", "ChatGPT's reply had no END REVIEWED line; asking again")
        rejects += [(label, raw, why) for raw, why in rej]
        if reviewed is None:
            unreviewed += [c["id"] for c in batch]
            continue
        not_covered = [c["id"] for c in batch if c["id"] not in reviewed]
        if not_covered:  # END line present but names fewer cards: treat those as unreviewed
            unreviewed += not_covered
        for p in got:
            if (p["card"], p["claim"]) in valid:
                patches.append(p)
            else:
                rejects.append((label, f"{p['card']}.{p['claim']}", "patch for a claim not in this batch"))
    job.progress("review", f"ChatGPT flagged {len(patches)} claims")
    return patches, unreviewed, rejects


def run(job):
    if job.step_state("review") == "done":
        return
    plan = job.plan()
    d = job.step_dir("review")
    cards = list((paths.read_json(job.dir / "03-fill" / "cards.json") or {}).values())
    checks = paths.read_json(job.dir / "04-verify" / "verify.json")["cards"]
    patches, unreviewed, rejects = review_cards(job, plan, cards, checks, d)
    paths.write_json(d / "review.json", {"patches": patches, "unreviewed": unreviewed,
                                         "rejects": [{"batch": b, "line": r, "why": w} for b, r, w in rejects]})
    job.set_step("review", "done", patches=len(patches), unreviewed=unreviewed, rejects=len(rejects))
