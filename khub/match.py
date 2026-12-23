"""Find the real passage behind a claim: the model gives a key phrase, the page
gives the text. Exact → normalised → fuzzy (stdlib difflib), best window wins.

Scores: 1.0 exact · 0.95 normalised · fuzzy 0–0.9. The verify step decides what
counts (see steps/verify.py: FOUND / WEAK thresholds).
"""

import re
from difflib import SequenceMatcher

PASSAGE_CAP = 700
_SENT = re.compile(r"(?<=[.!?…])[\"”’)]*\s+(?=[\"“‘(]?[A-Z0-9])|\n{2,}")
STOP = set("""a an and are as at be been but by for from has have in into is it its of on or
that the their there these this to was were which with will not can may than then also such""".split())


def norm(s):
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[‐-―−]", "-", s)
    s = re.sub(r"[^a-z0-9%$€£ ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s):
    return [t for t in norm(s).split() if t not in STOP]


def sentences(text):
    parts = [p.strip() for p in _SENT.split(text)]
    return [re.sub(r"\s*\n\s*", " ", p) for p in parts if p and len(p) > 1]


def find_passage(text, phrase):
    """Returns {passage, score, method}; passage is '' when nothing usable is found."""
    empty = {"passage": "", "score": 0.0, "method": "none"}
    phrase = (phrase or "").strip().strip('"“”\'')
    if not text or not phrase:
        return empty
    sents = sentences(text)
    if not sents:
        return empty
    n_phrase = norm(phrase)
    p_tokens = tokens(phrase)
    if not n_phrase:
        return empty

    # Windows of 1–3 sentences, so a phrase that crosses a sentence break still matches.
    windows = []
    for i in range(len(sents)):
        for w in (1, 2, 3):
            if i + w <= len(sents):
                windows.append((i, i + w))

    norm_cache = {}

    def nwin(a, b):
        if (a, b) not in norm_cache:
            norm_cache[(a, b)] = norm(" ".join(sents[a:b]))
        return norm_cache[(a, b)]

    # 1) exact (case-insensitive) or normalised containment: the smallest window
    low = phrase.lower()
    for a, b in windows:
        if low in " ".join(sents[a:b]).lower():
            return {"passage": _passage(sents, a, b), "score": 1.0, "method": "exact"}
    for a, b in windows:
        if n_phrase in nwin(a, b):
            return {"passage": _passage(sents, a, b), "score": 0.95, "method": "normalised"}

    # 2) fuzzy: token recall to shortlist, then difflib on the shortlist
    if not p_tokens:
        return empty
    pset = set(p_tokens)
    scored = []
    for a, b in windows:
        wt = set(nwin(a, b).split())
        recall = len(pset & wt) / len(pset)
        if recall >= 0.4:
            scored.append((recall, a, b))
    scored.sort(key=lambda x: (-x[0], x[2] - x[1]))
    best = (0.0, None, None)
    for recall, a, b in scored[:25]:
        w = nwin(a, b)
        sm = SequenceMatcher(None, n_phrase, w, autojunk=False)
        block = sm.find_longest_match(0, len(n_phrase), 0, len(w)).size / len(n_phrase)
        score = round(min(0.9, 0.6 * recall + 0.4 * block), 3)
        if score > best[0] or (score == best[0] and best[1] is not None and b - a < best[2] - best[1]):
            best = (score, a, b)
    if best[1] is None:
        return empty
    return {"passage": _passage(sents, best[1], best[2]), "score": best[0], "method": "fuzzy"}


def _passage(sents, a, b):
    """The matched window plus a sentence either side, capped around the match."""
    core = " ".join(sents[a:b])
    before = sents[a - 1] if a > 0 else ""
    after = sents[b] if b < len(sents) else ""
    text = " ".join(x for x in (before, core, after) if x)
    if len(text) <= PASSAGE_CAP:
        return text
    if len(core) >= PASSAGE_CAP:
        return core[:PASSAGE_CAP].rsplit(" ", 1)[0] + " …"
    room = PASSAGE_CAP - len(core)
    head = before[-(room // 2):] if before else ""
    tail = after[: room - len(head)] if after else ""
    return (("… " + head.split(" ", 1)[-1] + " ") if head else "") + core + \
        ((" " + tail.rsplit(" ", 1)[0] + " …") if tail else "")
