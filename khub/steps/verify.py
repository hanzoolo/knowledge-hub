"""Step 4: the runner checks every claim against its real source. No models.

Per claim: fetch the URL (HTML or PDF), classify the page, find the passage near
the key phrase, compare dates. Per card: flag cards that rely on one domain.

Claim check status:
    found      passage matched (score >= FOUND)
    weak       a plausible passage (WEAK <= score < FOUND), the reviewer decides
    not-found  page fine, phrase not on it
    dead       404/410, DNS failure, soft-404, redirected to the home page
    blocked    401/403/429/5xx: the site refused the script; not the claim's fault
    paywall    paywalled page without the phrase
    no-text    page has no readable text (JS-only app, image PDF)
Only found/weak carry a passage forward.

Output: 04-verify/verify.json, verify.tsv, cache/ (pages, reused on re-runs).
"""

import re
from concurrent.futures import ThreadPoolExecutor

import httpx

from .. import fetch, match, paths, tiers

FOUND, WEAK = 0.8, 0.55
PAYWALL_HOSTS = {"jstor.org", "sciencedirect.com", "wsj.com", "ft.com", "nytimes.com",
                 "economist.com", "bloomberg.com", "tandfonline.com", "wiley.com",
                 "onlinelibrary.wiley.com", "springer.com", "link.springer.com", "oup.com",
                 "academic.oup.com", "cambridge.org", "sagepub.com", "washingtonpost.com",
                 "elgaronline.com", "hbr.org", "nature.com", "science.org"}
PAYWALL_TEXT = re.compile(
    r"subscribe to (continue|read)|purchase (this|the) (article|pdf)|access through your institution|"
    r"sign in to (read|continue)|log in to (read|continue)|this content is for subscribers|"
    r"buy (this|the) article|get full access|rent this article", re.I)
SOFT_404 = re.compile(
    r"page not found|404|not be found|cannot be found|can't be found|doesn.t exist|does not exist|"
    r"no longer available|has been (re)?moved|nothing (was )?found", re.I)


def classify(page):
    """(problem status or None, reason) for a fetched page, before matching."""
    st = page["status"]
    if page["error"] and not st:
        return "dead", page["error"]
    if st in (404, 410):
        return "dead", f"HTTP {st}"
    if st in (401, 402, 403, 429) or st >= 500:
        return "blocked", f"HTTP {st}"
    if st >= 400:
        return "dead", f"HTTP {st}"
    if page["home_redirect"]:
        return "dead", f"redirected to the home page ({page['final_url']})"
    head = (page["title"] + " " + page["text"][:400])
    if len(page["text"]) < 3000 and SOFT_404.search(head):
        return "dead", "looks like a 'page not found' page (soft 404)"
    if len(page["text"].strip()) < 400:
        return "no-text", f"almost no readable text ({len(page['text'].strip())} chars; JS-only or image PDF?)"
    return None, ""


def paywalled(page):
    h = tiers.host(page["final_url"])
    return any(h == d or h.endswith("." + d) for d in PAYWALL_HOSTS) or \
        bool(PAYWALL_TEXT.search(page["text"][:5000]))


def year(s):
    m = re.match(r"(\d{4})", s or "")
    return int(m.group(1)) if m else None


def check_claim(claim, page):
    problem, reason = classify(page)
    out = {"url": claim["url"], "final_url": page["final_url"], "http": page["status"],
           "kind": page["kind"], "title": page["title"], "page_date": page["date"],
           "badge": tiers.badge(page["final_url"] or claim["url"]),
           "status": problem or "", "reason": reason, "score": 0.0, "method": "none",
           "passage": "", "flags": []}
    if problem is None:
        m = match.find_passage(page["text"], claim["key"])
        out.update(score=m["score"], method=m["method"])
        if m["score"] >= FOUND:
            out.update(status="found", passage=m["passage"])
        elif m["score"] >= WEAK:
            out.update(status="weak", passage=m["passage"])
        elif paywalled(page):
            out.update(status="paywall", reason="paywalled; phrase not in the free part")
        else:
            out.update(status="not-found", reason="key phrase not on the page")
    cy, py = year(claim["date"]), year(page["date"])
    if cy and py and abs(cy - py) >= 2:
        out["flags"].append(f"date: claim says {claim['date']}, page dated {page['date']}")
    if not claim["date"]:
        out["flags"].append(f"date missing or unreadable: {claim.get('date_raw') or '-'}")
    return out


STATS = ("found", "weak", "not-found", "dead", "blocked", "paywall", "no-text")


def card_flags(card):
    hosts = {tiers.host(cl["url"]) for cl in card["claims"]}
    if len(card["claims"]) > 1 and len(hosts) == 1:
        return [f"single source: every claim comes from {next(iter(hosts))}"]
    return []


def verify_cards(job, cards, cache):
    """Check every claim of `cards` {id: card}. Returns {card id: {flags, claims: {id: check}}}."""
    urls = sorted({cl["url"] for c in cards.values() for cl in c["claims"]})
    job.progress("verify", f"opening {len(urls)} source pages")
    with httpx.Client(follow_redirects=True, timeout=fetch.TIMEOUT,
                      headers={"User-Agent": fetch.UA, "Accept-Language": "en"}) as client:
        with ThreadPoolExecutor(max_workers=6) as pool:
            pages = dict(zip(urls, pool.map(lambda u: fetch.fetch(u, cache, client), urls)))
    result = {}
    for cid, card in cards.items():
        result[cid] = {"flags": card_flags(card),
                       "claims": {cl["id"]: check_claim(cl, pages[cl["url"]]) for cl in card["claims"]}}
    found = sum(1 for r in result.values() for c in r["claims"].values() if c["status"] in ("found", "weak"))
    total = sum(len(r["claims"]) for r in result.values())
    job.progress("verify", f"found the passage for {found} of {total} claims on {len(urls)} pages")
    return result


def write_report(d, cards, result):
    """verify.json (with stats) + verify.tsv from the full result."""
    rows = []
    for cid, r in result.items():
        for clid, chk in r["claims"].items():
            url = next((cl["url"] for cl in cards.get(cid, {}).get("claims", []) if cl["id"] == clid), chk["url"])
            rows.append([cid, clid, chk["status"], f"{chk['score']:.2f}", chk["badge"], url, chk["reason"],
                         "; ".join(chk["flags"])])
    statuses = [c["status"] for r in result.values() for c in r["claims"].values()]
    stats = {s: statuses.count(s) for s in STATS}
    paths.write_json(d / "verify.json", {"stats": stats, "cards": result})
    header = "card\tclaim\tstatus\tscore\tbadge\turl\treason\tflags\n"
    paths.write_atomic(d / "verify.tsv", header + "".join("\t".join(r) + "\n" for r in rows))
    return stats


def run(job):
    if job.step_state("verify") == "done":
        return
    d = job.step_dir("verify")
    cards = paths.read_json(job.dir / "03-fill" / "cards.json") or {}
    result = verify_cards(job, cards, d / "cache")
    stats = write_report(d, cards, result)
    pages = len({cl["url"] for c in cards.values() for cl in c["claims"]})
    job.set_step("verify", "done", pages=pages, **stats)
