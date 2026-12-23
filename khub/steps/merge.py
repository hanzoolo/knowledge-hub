"""Step 7: merge fill + verify + review (+ Grok) into one final status per claim.

Final status:
    verified    passage found (or weak) and the reviewer raised nothing major
    corrected   the reviewer fixed it and a real page shows the fix (the claim's own
                source or the reviewer's evidence URL, checked by the same matcher)
    disputed    credible sources disagree; both positions kept, never "corrected"
    unverified  no usable passage, not reviewed, or a problem whose fix no page backs
An unbacked fix is kept as `note` (shown on cards, never given to the writer).
A minor "missing" with an unbacked fix leaves a verified claim verified.
    rejected    major "wrong" with no backed fix: left out of the chapters
Sources get pack-wide ids S01, S02 … in reading order.

Output: 07-merge/merged.json.
"""

import re

from .. import fetch, match, paths, tiers
from .verify import WEAK, classify

ORDER = {"wrong": 0, "outdated": 1, "unsupported": 2, "missing": 3, "disputed": 4}
HETERODOX = re.compile(r"^\s*heterodox view\s*[:\-–]\s*", re.I)


def worst(patches):
    return min(patches, key=lambda p: (p["severity"] != "major", ORDER[p["kind"]]))


class Sources:
    """Pack-wide source ids. Ids are stable across re-merges (extend rounds): a URL keeps the
    id the previous merge gave it, so chapters written earlier still cite the right source;
    new URLs get numbers after the highest one ever used."""

    def __init__(self, previous=None):
        self.by_url, self.items = {}, []
        self.prev = {s["url"]: s["id"] for s in (previous or [])}
        self.next = max((int(s["id"][1:]) for s in (previous or [])), default=0) + 1

    def add(self, url, page=None):
        if url in self.by_url:
            return self.by_url[url]
        if url in self.prev:
            sid = self.prev[url]
        else:
            sid = f"S{self.next:02d}"
            self.next += 1
        page = page or {}
        self.items.append({"id": sid, "url": url, "final_url": page.get("final_url") or url,
                           "badge": tiers.badge(page.get("final_url") or url),
                           "title": page.get("title", ""), "page_date": page.get("page_date") or page.get("date", ""),
                           "http": page.get("http") or page.get("status")})
        self.by_url[url] = sid
        self.items.sort(key=lambda x: int(x["id"][1:]))
        return sid


def _evidence(job, url, fix):
    """Check a reviewer's evidence URL: (ok, passage, page). Uses the verify cache."""
    if not url:
        return False, "", None
    page = fetch.fetch(url, job.dir / "04-verify" / "cache")
    problem, _ = classify(page)
    if problem:
        return False, "", page
    m = match.find_passage(page["text"], fix)
    return m["score"] >= WEAK, m["passage"], page


def merge_claim(job, cl, chk, patches, reviewed, sources):
    text, heterodox = cl["text"], False
    if HETERODOX.match(text):
        text, heterodox = HETERODOX.sub("", text), True
    out = {"id": cl["id"], "field": cl["field"], "text": text, "original": text, "date": cl["date"],
           "heterodox": heterodox, "check": chk["status"], "score": chk["score"],
           "passage": chk["passage"], "flags": list(chk["flags"]), "patches": patches,
           "source": sources.add(cl["url"], chk), "counter": None, "status": "", "reason": ""}
    has_passage = chk["status"] in ("found", "weak")

    if not reviewed:
        out["status"] = "unverified"
        out["reason"] = ("passage found but not reviewed" if has_passage
                         else f"{chk['status']}: {chk['reason']}; not reviewed")
        return out
    if not patches:
        if has_passage:
            out["status"], out["reason"] = "verified", f"passage {chk['status']} ({chk['score']:.2f})"
        else:
            out["status"], out["reason"] = "unverified", f"{chk['status']}: {chk['reason']}"
        return out

    p = worst(patches)
    disputes = [x for x in patches if x["kind"] == "disputed"]
    if disputes:
        d = disputes[0]
        ok, passage, page = _evidence(job, d["evidence"], d["fix"])
        out["counter"] = {"text": d["fix"], "source": sources.add(d["evidence"], page and {
            "final_url": page["final_url"], "title": page["title"], "date": page["date"],
            "status": page["status"]}) if d["evidence"] else None,
            "passage": passage, "backed": ok}
    if p["kind"] == "disputed":
        out["status"], out["reason"] = "disputed", "reviewer: credible sources disagree"
        return out

    fix = p["fix"] if p["fix"] and p["fix"] != "-" else ""
    # A fix replaces the claim only when a real page backs it: the claim's own
    # source first, then the reviewer's evidence URL. Otherwise the original
    # stays and the fix is kept as an unchecked reviewer note (cards only).
    backed = None
    if fix:
        ok, passage, page = _evidence(job, cl["url"], fix) if has_passage else (False, "", None)
        if ok:
            backed = (cl["url"], passage, page)
        elif p["evidence"] and p["evidence"] != cl["url"]:
            ok, passage, page = _evidence(job, p["evidence"], fix)
            if ok:
                backed = (p["evidence"], passage, page)
    if backed:
        url, passage, page = backed
        out["text"], out["passage"] = fix, passage
        out["source"] = sources.add(url, {"final_url": page["final_url"], "title": page["title"],
                                          "date": page["date"], "status": page["status"]})
        out["status"] = "corrected"
        out["reason"] = f"{p['severity']} {p['kind']}: fixed, and the fix is on " + \
            ("the same source" if url == cl["url"] else "the reviewer's source")
        return out

    out["note"] = fix or None
    if p["severity"] == "major" and p["kind"] == "wrong":
        out["status"], out["reason"] = "rejected", "major error, and no source page shows the fix"
    elif p["severity"] == "minor" and p["kind"] == "missing" and has_passage:
        out["status"] = "verified"
        out["reason"] = f"passage {chk['status']} ({chk['score']:.2f}); reviewer suggests a qualification (unchecked)"
    else:
        out["status"] = "unverified"
        out["reason"] = f"{p['severity']} {p['kind']}; the fix isn't backed by a source page" + \
            ("" if has_passage else f"; {chk['status']}: {chk['reason']}")
    return out


def run(job):
    if job.step_state("merge") == "done":
        return
    plan = job.plan()
    d = job.step_dir("merge")
    cards = paths.read_json(job.dir / "03-fill" / "cards.json") or {}
    checks = paths.read_json(job.dir / "04-verify" / "verify.json")["cards"]
    review = paths.read_json(job.dir / "05-review" / "review.json") or {"patches": [], "unreviewed": []}
    grok = paths.read_json(job.dir / "06-grok" / "grok.json") or {"notes": []}

    by_claim = {}
    for p in review["patches"]:
        by_claim.setdefault((p["card"], p["claim"]), []).append(p)
    grok_notes = {(n["card"], n["claim"]): n for n in grok.get("notes", [])}

    previous = (paths.read_json(d / "merged.json") or {}).get("sources")
    sources, merged = Sources(previous), {}
    for cid, card in cards.items():
        reviewed = cid not in review["unreviewed"]
        claims = []
        for cl in card["claims"]:
            m = merge_claim(job, cl, checks[cid]["claims"][cl["id"]],
                            by_claim.get((cid, cl["id"]), []), reviewed, sources)
            if (cid, cl["id"]) in grok_notes:
                m["grok"] = grok_notes[(cid, cl["id"])]
            claims.append(m)
        merged[cid] = {k: card[k] for k in ("id", "type", "name", "chapter", "focus")}
        merged[cid].update(flags=checks[cid]["flags"], claims=claims, reviewed=reviewed)

    statuses = [c["status"] for card in merged.values() for c in card["claims"]]
    stats = {s: statuses.count(s) for s in ("verified", "corrected", "disputed", "unverified", "rejected")}
    stats["total"] = len(statuses)
    paths.write_json(d / "merged.json", {"title": plan["title"], "stats": stats,
                                         "sources": sources.items, "cards": merged})
    job.set_step("merge", "done", **stats)
