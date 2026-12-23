"""Line formats between the runner and the models (spec: docs/FORMATS.md).

Chat sites return Markdown, not the raw text the model typed, so every parser
first normalises a line: code fences, bullets, bold, `\\|` escapes and
[text](url) / <url> links are stripped. Lines that still don't parse are
returned as rejects with the reason, never silently dropped.
"""

import re

# ---- card types -------------------------------------------------------------------
CARD_TYPES = {
    "PERSON": ("P", ["identity", "key ideas", "contributions", "major works", "criticisms"]),
    "REFERENCE": ("R", ["thesis", "evidence/method", "findings", "reception", "access url"]),
    "CONCEPT": ("C", ["definition", "why it matters", "example", "misconceptions", "disputes"]),
    "MECHANISM": ("M", ["actors", "inputs", "steps", "outputs", "failure conditions"]),
    "EVENT": ("E", ["date", "participants", "causes", "sequence", "consequences", "interpretations"]),
    "TECHNIQUE": ("T", ["purpose", "prerequisites", "procedure", "example", "limits"]),
    "STRATEGY": ("S", ["objective", "approach", "conditions", "trade-offs", "risks"]),
    "INSTITUTION": ("I", ["mandate", "structure", "powers", "operations", "accountability"]),
}
LINK_KINDS = ("depends_on", "explains", "contradicts", "example_of", "part_of")
ISSUE_KINDS = ("wrong", "missing", "disputed", "unsupported", "outdated")
SEVERITIES = ("minor", "major")

CARD_ID = re.compile(r"^[A-Z]\d{2,3}$")
CLAIM_ID = re.compile(r"^C\d{2,3}$")
DATE = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-\d{2})?$")


# ---- normalising Markdown back to lines ---------------------------------------
_MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
_ANGLE = re.compile(r"<(https?://[^>\s]+)>")


def clean_line(line):
    s = line.strip()
    if s.startswith("```") or s.startswith("~~~"):
        return ""
    s = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+|>\s*)", "", s)   # bullets, numbering, quotes
    # "### CARD M01 | …" — a heading the chat UI made of a format line
    s = re.sub(r"^#{1,6}\s+(?=\**(?:CARD|TITLE|CHAPTER|TERM|LINK|CONTESTED|SUGGEST|END)\b)", "", s,
               flags=re.I)
    s = s.replace("\\|", "|").replace("\\_", "_").replace("\\-", "-").replace("\\*", "*")

    def link(m):  # keep the URL; Markdown often wraps a bare URL as [url](url)
        text, url = m.group(1), m.group(2)
        return url if text.strip() in ("", url) or text.startswith("http") else f"{text} {url}"
    s = _MD_LINK.sub(link, s)
    s = _ANGLE.sub(r"\1", s)
    s = re.sub(r"\*\*|__", "", s)                          # bold markers
    s = s.strip("`").strip()
    return s


def split_fields(line):
    return [p.strip() for p in line.split("|")]


def lines_of(text, comments=False):
    """(raw, cleaned) pairs. comments=True: a raw line starting with '#' is a
    comment (plan.md), not a Markdown heading around a format line."""
    for raw in text.splitlines():
        if comments and raw.lstrip().startswith("#"):
            continue
        s = clean_line(raw)
        if s and not s.startswith("#"):
            yield raw, s


# ---- the plan (Opus → plan.md, user-editable) ------------------------------------
def parse_plan(text):
    """Returns (plan dict, rejects). plan.md comments start with '#'."""
    plan = {"title": "", "chapters": [], "terms": [], "cards": [], "links": [], "contested": []}
    rejects = []
    for raw, s in lines_of(text, comments=True):
        f = split_fields(s)
        kind = f[0].upper()
        try:
            if kind == "TITLE" and len(f) >= 2:
                plan["title"] = f[1]
            elif kind == "CHAPTER" and len(f) >= 3:
                plan["chapters"].append({"n": f"{int(f[1]):02d}", "title": f[2],
                                         "scope": f[3] if len(f) > 3 else ""})
            elif kind == "TERM" and len(f) >= 2:
                plan["terms"].append({"term": f[1], "definition": f[2] if len(f) > 2 else ""})
            elif kind == "CARD" and len(f) >= 5:
                cid, ctype = f[1].upper(), f[2].upper()
                if not CARD_ID.match(cid) or ctype not in CARD_TYPES:
                    raise ValueError("card id must look like M01 and the type be one of "
                                     + ", ".join(CARD_TYPES))
                if cid[0] != CARD_TYPES[ctype][0]:
                    raise ValueError(f"{ctype} card ids start with {CARD_TYPES[ctype][0]}")
                plan["cards"].append({"id": cid, "type": ctype, "name": f[3],
                                      "chapter": f"{int(f[4]):02d}",
                                      "focus": f[5] if len(f) > 5 else ""})
            elif kind == "LINK" and len(f) >= 4:
                if f[2] not in LINK_KINDS:
                    raise ValueError("link kind must be one of " + ", ".join(LINK_KINDS))
                plan["links"].append({"from": f[1].upper(), "kind": f[2], "to": f[3].upper()})
            elif kind == "CONTESTED" and len(f) >= 4:
                plan["contested"].append({"question": f[1], "mainstream": f[2], "heterodox": f[3],
                                          "cards": [c.strip().upper() for c in re.split(r"[ ,]+", f[4])
                                                    if c.strip()] if len(f) > 4 else []})
            else:
                raise ValueError("unknown or short line")
        except ValueError as e:
            rejects.append((raw, str(e)))
    return plan, rejects


def check_plan(plan):
    """Problems that make a plan unusable (empty list = fine)."""
    problems = []
    if not plan["chapters"]:
        problems.append("no CHAPTER lines")
    if not plan["cards"]:
        problems.append("no CARD lines")
    chapters = {c["n"] for c in plan["chapters"]}
    ids = [c["id"] for c in plan["cards"]]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        problems.append(f"card {dup} appears twice")
    for c in plan["cards"]:
        if c["chapter"] not in chapters:
            problems.append(f"card {c['id']} is in chapter {c['chapter']}, which doesn't exist")
    for link in plan["links"]:
        for end in (link["from"], link["to"]):
            if end not in ids:
                problems.append(f"link {link['from']} {link['kind']} {link['to']}: no card {end}")
    return problems


def render_plan(plan):
    out = [f"TITLE | {plan['title']}", ""]
    out += [f"CHAPTER | {c['n']} | {c['title']} | {c['scope']}" for c in plan["chapters"]] + [""]
    out += [f"TERM | {t['term']} | {t['definition']}" for t in plan["terms"]] + [""]
    out += [f"CARD | {c['id']} | {c['type']} | {c['name']} | {c['chapter']} | {c['focus']}"
            for c in plan["cards"]] + [""]
    out += [f"LINK | {l['from']} | {l['kind']} | {l['to']}" for l in plan["links"]] + [""]
    out += [f"CONTESTED | {c['question']} | {c['mainstream']} | {c['heterodox']} | {' '.join(c['cards'])}"
            for c in plan["contested"]]
    return "\n".join(out).rstrip() + "\n"


# ---- filled cards (Gemini) ----------------------------------------------------------
def _url_in(text):
    m = re.search(r"https?://\S+", text)
    return m.group(0).rstrip(").,;]>\"'") if m else ""


def _placeholder(field):
    """'-', 'none', 'n/a' in a URL slot: the model's way of saying 'no URL'."""
    return field.strip().lower() in ("", "-", "–", "—", "none", "n/a", "na", "no url")


def parse_fill(text):
    """Returns (cards {id: {type, name, claims: [...]}}, suggestions, rejects).

    Claim line: C01 | field | claim | url | key phrase | date. A claim sentence
    that itself contains '|' is rejoined: the first two and last three fields are fixed.
    """
    cards, suggestions, rejects = {}, [], []
    current = None
    for raw, s in lines_of(text):
        f = split_fields(s)
        head = f[0].upper()
        if head.startswith("CARD") and len(f) >= 3:
            # "CARD M01 | MECHANISM | name" (settled) or "CARD | M01 | MECHANISM | name"
            first = f[0].split()
            if len(first) == 2:
                cid, ctype, name = first[1].upper(), f[1].upper(), " | ".join(f[2:])
            elif len(f) >= 4:
                cid, ctype, name = f[1].upper(), f[2].upper(), " | ".join(f[3:])
            else:
                rejects.append((raw, "card header needs an id, a type and a name"))
                current = None
                continue
            if not CARD_ID.match(cid) or ctype not in CARD_TYPES:
                rejects.append((raw, "bad card id or type"))
                current = None
                continue
            current = cards.setdefault(cid, {"id": cid, "type": ctype, "name": name, "claims": []})
            continue
        if head == "SUGGEST" and len(f) >= 3:
            suggestions.append({"type": f[1].upper(), "name": f[2], "why": f[3] if len(f) > 3 else "",
                                "after": current["id"] if current else ""})
            continue
        if CLAIM_ID.match(head):
            if current is None:
                rejects.append((raw, "claim before any CARD header"))
                continue
            if len(f) < 6:
                rejects.append((raw, f"claim needs 6 fields, has {len(f)}"))
                continue
            cid, field, date, key, url_field = f[0].upper(), f[1].lower(), f[-1], f[-2], f[-3]
            claim = " | ".join(f[2:-3]).strip()
            url = _url_in(url_field)
            if not url:
                rejects.append((raw, "no URL in the url field"))
                continue
            date_ok = DATE.match(date.strip())
            current["claims"].append({
                "id": cid, "field": field, "text": claim, "url": url,
                "key": key.strip().strip('"“”'), "date": date.strip() if date_ok else "",
                "date_raw": "" if date_ok else date.strip()})
            continue
        # Prose around the block (greetings, notes) is expected; only flag lines
        # that look like an attempt at the format.
        if "|" in s:
            rejects.append((raw, "unrecognised line"))
    return cards, suggestions, rejects


# ---- review patches (ChatGPT) ---------------------------------------------------------
END_REVIEWED = re.compile(r"^END\s+REVIEWED\b[:\s]*(.*)$", re.I)


def parse_review(text):
    """Returns (patches, reviewed card ids or None if the END line is missing, rejects).

    Patch: M01.C03 | wrong | major | <fix> | <evidence url>
    """
    patches, reviewed, rejects = [], None, []
    for raw, s in lines_of(text):
        m = END_REVIEWED.match(s)
        if m:
            reviewed = [c.upper() for c in re.split(r"[\s,]+", m.group(1)) if CARD_ID.match(c.upper())]
            continue
        f = split_fields(s)
        ref = f[0].upper().replace("/", ".").replace(" ", "")
        if not re.match(r"^[A-Z]\d{2,3}\.C\d{2,3}$", ref):
            if "|" in s:
                rejects.append((raw, "patch must start with CARD.CLAIM, e.g. M01.C03"))
            continue
        if len(f) < 4:
            rejects.append((raw, "patch needs: ref | kind | severity | fix | evidence url"))
            continue
        kind, sev = f[1].lower(), f[2].lower()
        if kind not in ISSUE_KINDS or sev not in SEVERITIES:
            rejects.append((raw, f"kind must be {'/'.join(ISSUE_KINDS)}, severity {'/'.join(SEVERITIES)}"))
            continue
        evidence = _url_in(f[-1]) if len(f) >= 5 else ""
        if len(f) >= 5 and (evidence or _placeholder(f[-1])):
            fix = " | ".join(f[3:-1])
        else:  # no URL slot at the end: everything after the severity is the fix
            fix = " | ".join(f[3:])
        card, claim = ref.split(".")
        patches.append({"card": card, "claim": claim, "kind": kind, "severity": sev,
                        "fix": fix.strip(), "evidence": evidence})
    return patches, reviewed, rejects


# ---- definition audit -------------------------------------------------------------------
def parse_audit(text):
    """TERM | definition | source url  →  {term_lower: {term, definition, url}}"""
    out, rejects = {}, []
    for raw, s in lines_of(text):
        f = split_fields(s)
        if f[0].upper() == "TERM" and len(f) >= 3:
            f = f[1:]
        if len(f) >= 2 and "|" in s:
            url = _url_in(f[-1]) if len(f) >= 3 else ""
            has_slot = len(f) >= 3 and (url or _placeholder(f[-1]))
            definition = " | ".join(f[1:-1]) if has_slot else " | ".join(f[1:])
            out[f[0].lower()] = {"term": f[0], "definition": definition.strip(), "url": url}
        elif "|" in s:
            rejects.append((raw, "unrecognised line"))
    return out, rejects
