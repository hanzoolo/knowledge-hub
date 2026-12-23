"""Extend a finished pack in rounds, instead of starting over.

    kh extend JOB --chapter "title | scope"   Opus plans a new chapter's cards
    kh extend JOB --question "…"              Opus plans 1–3 cards that answer it
    kh extend JOB --suggestions [N…]          the cards Gemini suggested while filling
    kh extend JOB --retry-unverified          other sources for claims that couldn't be checked

A round (job.json › rounds[]) is planned → approved (`kh approve`, like the first
plan; a retry round needs no approval) → run (`kh run`): only the round's cards or
claims are filled, checked and reviewed, in round folders (03-fill/round-2/ …), and
merged into the job's combined files. Then merge runs again (source ids stay stable),
only the chapters the round touched are rewritten, and the same pack is republished.
"""

import datetime as dt
import os
import shutil
from string import Template

from . import formats, models, pack, paths
from .job import STEP_DIRS, JobError
from .steps import fill, merge, review, verify, write

RETRY_CHECKS = ("blocked", "no-text", "not-found", "dead", "paywall")

PLAN_PROMPT = """You planned the study pack "$title" on "$topic". The reader wants more:

$request

The pack so far:
$existing

Plan only the new material, in the same line format, and nothing else:
$chapter_line
CARD | <new id> | <TYPE> | <name> | <chapter nn> | <one-line focus>
LINK | <id> | depends_on|explains|contradicts|example_of|part_of | <id>
TERM | <term> | <definition>      (only terms the pack doesn't define yet)

Rules: $size New card ids must not reuse existing ones; the next free ids are: $free.
Cards may link to existing cards. Don't repeat what existing cards cover.
"""

RETRY_PROMPT = """These claims from a study pack on "$topic" couldn't be checked: a script opened the cited page and couldn't find the key phrase on it (the reason is given for each). Using live web search, find for each claim a DIFFERENT, openly accessible source (no paywall, no login, not a JS-only page) that supports it, and copy 5 to 12 words exactly from that page as the key phrase. If the claim turns out to be wrong, correct the claim sentence.
$sources
$claims

Reply with ONE plain-text code block, keeping each claim's card and claim id:
CARD <id> | <TYPE> | <name>
C03 | <field> | <claim sentence> | <new url> | <exact key phrase> | <YYYY-MM or YYYY>
"""


def _rounds(job):
    return job.data.setdefault("rounds", [])


def pending(job):
    """The round waiting to run (approved, not done), if any."""
    return next((r for r in _rounds(job) if r.get("approved") and not r.get("done")), None)


def _unapproved(job):
    return next((r for r in _rounds(job) if not r.get("approved")), None)


def _free_ids(plan, extra=()):
    used = {c["id"] for c in plan["cards"]} | set(extra)
    out = {}
    for t, (letter, _) in formats.CARD_TYPES.items():
        n = 1
        while f"{letter}{n:02d}" in used:
            n += 1
        out[t] = f"{letter}{n:02d}"
    return out


def _existing(plan):
    lines = []
    for ch in plan["chapters"]:
        lines.append(f"CHAPTER {ch['n']}: {ch['title']}")
        lines += [f"  {c['id']} {c['type']}: {c['name']}" for c in plan["cards"] if c["chapter"] == ch["n"]]
    lines.append("Terms: " + ", ".join(t["term"] for t in plan["terms"]))
    return "\n".join(lines)


def start(job, mode, value, emit=None):
    """Plan a new round. Returns the round dict."""
    if not job.data.get("published"):
        raise JobError("extend works on a finished pack: run the job to the end first")
    if pending(job) or _unapproved(job):
        raise JobError("a round is already waiting; approve and run it, or remove it from job.json")
    plan = job.plan()
    n = len(_rounds(job)) + 2
    d = job.step_dir("plan")
    rnd = {"n": n, "kind": mode, "request": value, "cards": [], "claims": [],
           "approved": False, "done": False, "needs_approval": True,
           "file": f"{STEP_DIRS['plan']}/round-{n}.md", "created": dt.datetime.now().isoformat(timespec="seconds")}

    if mode in ("chapter", "question"):
        if mode == "chapter":
            title, _, scope = value.partition("|")
            nn = f"{max(int(c['n']) for c in plan['chapters']) + 1:02d}"
            request = f"A new chapter {nn}: \"{title.strip()}\"" + (f", covering: {scope.strip()}" if scope.strip() else "")
            chapter_line = f"CHAPTER | {nn} | {title.strip()} | <one-line scope>"
            size = f"put 3 to 6 cards in the new chapter {nn}."
        else:
            request = f"A question the pack should answer: \"{value.strip()}\""
            chapter_line = "(no CHAPTER line: put the cards in the existing chapter they fit best)"
            size = "plan 1 to 3 cards, the fewest that answer the question."
        free = ", ".join(f"{t} {i}" for t, i in _free_ids(plan).items())
        prompt = Template(PLAN_PROMPT).substitute(title=plan["title"], topic=job.topic, request=request,
                                                  existing=_existing(plan), chapter_line=chapter_line,
                                                  size=size, free=free)
        reply = models.opus(job, "extend", prompt, paths.prompt_template("system"),
                            d / f"round-{n}.reply.md", f"extend round {n}")
        text = _round_file(job, plan, reply, n)
    elif mode == "suggestions":
        sugg = paths.read_json(job.dir / STEP_DIRS["fill"] / "suggestions.json") or []
        for r in _rounds(job):
            sugg += paths.read_json(job.dir / STEP_DIRS["fill"] / f"round-{r['n']}" / "suggestions.json") or []
        if not sugg:
            raise JobError("Gemini made no suggestions for this pack")
        picked = sugg if not value else [sugg[int(i) - 1] for i in value if 0 < int(i) <= len(sugg)]
        by_id = {c["id"]: c for c in plan["cards"]}
        lines, taken = [], []
        for s in picked:
            if s["type"] not in formats.CARD_TYPES:
                continue
            cid = _free_ids(plan, taken)[s["type"]]
            taken.append(cid)
            chapter = by_id.get(s.get("after"), plan["cards"][-1])["chapter"]
            lines.append(f"CARD | {cid} | {s['type']} | {s['name']} | {chapter} | {s.get('why', '')}")
        text = _round_file(job, plan, "\n".join(lines), n)
    elif mode == "retry_unverified":
        merged = paths.read_json(job.dir / STEP_DIRS["merge"] / "merged.json")
        claims = [[cid, cl["id"]] for cid, c in merged["cards"].items() for cl in c["claims"]
                  if cl["status"] == "unverified" and cl["check"] in RETRY_CHECKS]
        if not claims:
            raise JobError("no unverified claims to retry")
        rnd.update(claims=claims, cards=sorted({c for c, _ in claims}), needs_approval=False,
                   approved=True, file=None)
        _rounds(job).append(rnd)
        job.save()
        job.log(f"extend: round {n} retries {len(claims)} claims")
        return rnd
    else:
        raise JobError(f"unknown extend mode {mode}")

    paths.write_atomic(job.dir / rnd["file"], text)
    new, _ = formats.parse_plan(text)
    rnd["cards"] = [c["id"] for c in new["cards"]]
    _rounds(job).append(rnd)
    job.save()
    job.log(f"extend: round {n} ({mode}) planned {len(rnd['cards'])} cards")
    return rnd


def _round_file(job, plan, reply, n):
    new, rejects = formats.parse_plan(reply)
    head = (f"# Round {n} for: {job.topic}\n# New material only. Edit freely, then `kh approve {job.name}`.\n"
            f"# Existing cards: {', '.join(c['id'] for c in plan['cards'])}\n")
    problems = _check(plan, new)
    if problems or rejects:
        head += "#\n# PROBLEMS to fix before approving:\n" + "".join(f"#   {p}\n" for p in problems)
        head += "".join(f"#   unparsed: {raw.strip()}  ({why})\n" for raw, why in rejects)
    body = formats.render_plan(new).replace("TITLE | \n", "")
    return head + "\n" + body


def _check(plan, new):
    problems = []
    if not new["cards"]:
        problems.append("no CARD lines")
    old_ids = {c["id"] for c in plan["cards"]}
    chapters = {c["n"] for c in plan["chapters"]} | {c["n"] for c in new["chapters"]}
    for c in new["cards"]:
        if c["id"] in old_ids:
            problems.append(f"card {c['id']} already exists in the pack")
        if c["chapter"] not in chapters:
            problems.append(f"card {c['id']} is in chapter {c['chapter']}, which doesn't exist")
    for ch in new["chapters"]:
        if ch["n"] in {c["n"] for c in plan["chapters"]}:
            problems.append(f"chapter {ch['n']} already exists")
    ids = old_ids | {c["id"] for c in new["cards"]}
    for l in new["links"]:
        if l["from"] not in ids or l["to"] not in ids:
            problems.append(f"link {l['from']} {l['kind']} {l['to']}: unknown card")
    return problems


def approve(job):
    rnd = _unapproved(job)
    if rnd is None:
        raise JobError("nothing to approve: the plan is approved and no extension round is waiting")
    plan = job.plan()
    new, rejects = formats.parse_plan((job.dir / rnd["file"]).read_text(encoding="utf-8"))
    problems = _check(plan, new) + [f"line not understood: {raw.strip()} ({why})" for raw, why in rejects]
    if problems:
        raise JobError("the round has problems:\n  " + "\n  ".join(problems))
    base = paths.read_json(job.dir / STEP_DIRS["plan"] / "plan.json")
    for c in new["cards"]:
        c["round"] = rnd["n"]
    base["chapters"] += new["chapters"]
    base["cards"] += new["cards"]
    base["links"] += new["links"]
    known = {t["term"].lower() for t in base["terms"]}
    base["terms"] += [t for t in new["terms"] if t["term"].lower() not in known]
    paths.write_json(job.dir / STEP_DIRS["plan"] / "plan.json", base)
    rnd.update(approved=True, cards=[c["id"] for c in new["cards"]],
               new_chapters=[c["n"] for c in new["chapters"]])
    job.save()
    job.log(f"extend: round {rnd['n']} approved ({len(new['cards'])} cards)")
    return rnd


def run(job, emit=None):
    """Run the pending round: fill/retry → verify → review → merge → rewrite chapters → publish."""
    from .pipeline import alive, text_emit
    emit = emit or text_emit()
    job.on_event = emit
    rnd = pending(job)
    if rnd is None:
        raise JobError("no approved extension round to run")
    if alive(job.data.get("pid")) and job.data["pid"] != os.getpid():
        raise JobError(f"this job is already running (pid {job.data['pid']})")
    job.data["pid"] = os.getpid()
    rnd.pop("failed", None)                          # a retry of a failed round starts clean
    job.data.pop("stopped", None)
    job.save()
    n, tag = rnd["n"], f"round-{rnd['n']}"
    try:
        plan = job.plan()
        fill_dir = job.step_dir("fill") / tag
        cards_path = job.dir / STEP_DIRS["fill"] / "cards.json"
        cards = paths.read_json(cards_path) or {}

        def step(name, label):
            job.data["round_step"] = [name, f"Round {n}: {label}"]
            job.save()
            emit({"event": "step", "step": name, "state": "running", "label": label, "round": n})

        # 1. fill new cards, or find other sources for the claims to retry
        step("fill", "Researching (Gemini)")
        rcards = _round_cards_path(job, tag)
        if paths.read_json(rcards) is None:
            if rnd["kind"] == "retry_unverified":
                got = _retry_fill(job, plan, cards, rnd, fill_dir)
            else:
                order = [c for c in plan["cards"] if c["id"] in rnd["cards"]]
                got, sugg, rejects, _missing = fill.fill_cards(job, plan, order, fill_dir)
                paths.write_json(fill_dir / "suggestions.json", sugg)
                fill.write_rejects(fill_dir, rejects)
            paths.write_json(rcards, got)
        got = paths.read_json(rcards)
        for cid, card in got.items():
            if rnd["kind"] == "retry_unverified":
                old = {cl["id"]: cl for cl in cards[cid]["claims"]}
                asked = {clid for c, clid in rnd["claims"] if c == cid}
                for cl in card["claims"]:
                    if cl["id"] in old and cl["id"] in asked:  # only the claims we asked about
                        old[cl["id"]].update({k: cl[k] for k in ("text", "url", "key", "date", "date_raw")})
            else:
                cards[cid] = card
        paths.write_json(cards_path, cards)

        # the claims this round touches: (card, claim) pairs
        if rnd["kind"] == "retry_unverified":
            touched = {(c, cl) for c, cl in rnd["claims"]
                       if any(x["id"] == cl for x in got.get(c, {}).get("claims", []))}
        else:
            touched = {(cid, cl["id"]) for cid, card in got.items() for cl in card["claims"]}
        sub = {}
        for cid, clid in sorted(touched):
            sub.setdefault(cid, dict(cards[cid], claims=[]))["claims"].append(
                next(cl for cl in cards[cid]["claims"] if cl["id"] == clid))

        # 2. check them
        step("verify", "Checking sources")
        vdir = job.step_dir("verify")
        vpath = vdir / "verify.json"
        vall = paths.read_json(vpath)
        rv = verify.verify_cards(job, sub, vdir / "cache")
        for cid, r in rv.items():
            entry = vall["cards"].setdefault(cid, {"flags": [], "claims": {}})
            entry["claims"].update(r["claims"])
            entry["flags"] = verify.card_flags(cards[cid])
        verify.write_report(vdir, cards, vall["cards"])

        # 3. review them
        step("review", "Reviewing (ChatGPT)")
        rdir = job.step_dir("review") / tag
        rpath = job.dir / STEP_DIRS["review"] / "review.json"
        rall = paths.read_json(rpath)
        done_path = rdir / "review.json"
        if paths.read_json(done_path) is None:
            checks = paths.read_json(vpath)["cards"]
            patches, unreviewed, rejects = review.review_cards(job, plan, list(sub.values()), checks, rdir)
            paths.write_json(done_path, {"patches": patches, "unreviewed": unreviewed,
                                         "rejects": [{"batch": b, "line": r, "why": w} for b, r, w in rejects]})
        rr = paths.read_json(done_path)
        rall["patches"] = [p for p in rall["patches"] if (p["card"], p["claim"]) not in touched] + rr["patches"]
        touched_cards = set(sub)
        rall["unreviewed"] = [c for c in rall["unreviewed"] if c not in touched_cards] + rr["unreviewed"]
        paths.write_json(rpath, rall)

        # 4. merge everything again (source ids stay stable)
        step("merge", "Merging")
        job.data["steps"].pop("merge", None)
        merge.run(job)

        # 5. rewrite only the chapters this round touched (+ any new chapter)
        step("write", "Writing chapters (Opus)")
        plan = job.plan()
        chapters = {c["chapter"] for c in plan["cards"] if c["id"] in touched_cards} | set(rnd.get("new_chapters", []))
        wdir = job.step_dir("write")
        trash = job.dir / "trash" / f"{tag}-08-write"
        for ch in sorted(chapters):
            for f in (f"ch{ch}.reply.md", f"ch{ch}.prompt.md", f"ch{ch}.md"):
                if (wdir / f).exists():
                    trash.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(wdir / f), str(trash / f))
        job.data["steps"].pop("write", None)
        write.run(job)

        # 6. same pack, updated
        step("publish", "Publishing the pack")
        dest = pack.publish(job)
        stats = paths.read_json(job.dir / STEP_DIRS["merge"] / "merged.json")["stats"]
        job.data.pop("round_step", None)
        rnd.update(done=True, chapters=sorted(chapters), claims_touched=len(touched), stats=stats,
                   finished=dt.datetime.now().isoformat(timespec="seconds"))
        job.save()
        job.log(f"extend: round {n} done, chapters {sorted(chapters)} rewritten")
        emit({"event": "published", "job": job.name, "pack": str(dest), "round": n})
        return rnd
    except KeyboardInterrupt:                        # Stop
        job.data["stopped"] = True
        job.data.pop("round_step", None)
        raise
    except JobError as e:
        rnd["failed"] = str(e)[:500]                 # `kh status` reports the round as failed
        job.data.pop("round_step", None)
        job.save()
        emit({"event": "step", "step": "round", "state": "failed", "error": str(e)[:500], "round": n})
        raise
    finally:
        job.data["pid"] = None
        job.save()


def _round_cards_path(job, tag):
    return job.dir / STEP_DIRS["fill"] / tag / "cards.json"


def _retry_fill(job, plan, cards, rnd, d):
    from . import brief as brief_mod
    verify_all = paths.read_json(job.dir / STEP_DIRS["verify"] / "verify.json")["cards"]
    blocks = []
    for cid in rnd["cards"]:
        card = cards[cid]
        lines = [f"CARD {cid} | {card['type']} | {card['name']}"]
        for c, clid in rnd["claims"]:
            if c != cid:
                continue
            cl = next(x for x in card["claims"] if x["id"] == clid)
            chk = verify_all[cid]["claims"][clid]
            lines.append(f"{clid} | {cl['field']} | {cl['text']}\n    was: {cl['url']} ({chk['status']}: {chk['reason']})")
        blocks.append("\n".join(lines))
    got = {}
    for i in range(0, len(blocks), 4):
        job.progress("fill", f"asking Gemini for other sources (message {i // 4 + 1} of {(len(blocks) + 3) // 4})")
        prompt = Template(RETRY_PROMPT).substitute(topic=job.topic, claims="\n\n".join(blocks[i:i + 4]),
                                                   sources=brief_mod.for_fill(job.data.get("brief")))
        reply = models.bridge(job, "fill", "gemini", prompt, d / f"retry-{i // 4 + 1:02d}.reply.md",
                              f"retry {i // 4 + 1}")
        parsed, _sugg, _rej = formats.parse_fill(reply)
        for cid, card in parsed.items():
            if cid in cards:
                got[cid] = card
    return got
