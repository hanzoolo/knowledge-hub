"""Step 6 (optional, `kh new --grok`): Grok's second look, only at disputed claims.

Grok's free tier runs out fast, so it gets one message with just the claims the
reviewer marked disputed. If Grok refuses or fails (limit, stuck tab), the step
is recorded as skipped and the pipeline goes on: its notes are extra, not
required. `kh redo JOB grok` tries again later.

Output: 06-grok/grok.json {notes: [{card, claim, verdict, note, url}], skipped}.
"""

import re
from string import Template

from .. import formats, models, paths
from ..job import JobError
from ..models import ModelUnavailable

VERDICTS = ("both-credible", "claim-stronger", "other-stronger", "neither")

PROMPT = """A reviewer marked these claims from a study pack on "$topic" as disputed. For each one, weigh the claim against the other position. Judge from the real literature, mainstream and credible heterodox alike, and don't just side with the majority.

$items

Reply with ONE plain-text code block, one line per claim, exactly:
<ref> | <both-credible|claim-stronger|other-stronger|neither> | <one or two sentences: why, naming the key literature> | <best source url or ->
"""


def run(job):
    if job.step_state("grok") == "done":
        return
    d = job.step_dir("grok")
    cards = paths.read_json(job.dir / "03-fill" / "cards.json") or {}
    checks = paths.read_json(job.dir / "04-verify" / "verify.json")["cards"]
    review = paths.read_json(job.dir / "05-review" / "review.json") or {"patches": []}
    disputed = [p for p in review["patches"] if p["kind"] == "disputed"]
    if not disputed:
        paths.write_json(d / "grok.json", {"notes": [], "skipped": "no disputed claims"})
        job.set_step("grok", "done", notes=0, skipped="no disputed claims")
        return
    items = []
    for p in disputed:
        cl = next(c for c in cards[p["card"]]["claims"] if c["id"] == p["claim"])
        chk = checks[p["card"]]["claims"][p["claim"]]
        items.append(f"{p['card']}.{p['claim']}\n  claim: {cl['text']}\n  source: {cl['url']}"
                     + (f"\n  passage: \"{chk['passage'][:400]}\"" if chk["passage"] else "")
                     + f"\n  other position: {p['fix']}" + (f" ({p['evidence']})" if p["evidence"] else ""))
    prompt = Template(PROMPT).substitute(topic=job.topic, items="\n\n".join(items))
    try:
        reply = models.bridge(job, "grok", "grok", prompt, d / "disputed.reply.md", "disputed", retries=0)
    except JobError as e:  # Grok is extra: a limit or a stuck tab skips it, never stops the job
        reason = "grok limit reached" if isinstance(e, ModelUnavailable) else f"grok failed: {str(e)[:160]}"
        paths.write_json(d / "grok.json", {"notes": [], "skipped": str(e)[:300]})
        job.set_step("grok", "done", notes=0, skipped=reason)
        return
    notes = []
    for _raw, s in formats.lines_of(reply):
        f = formats.split_fields(s)
        ref = f[0].upper().replace("/", ".")
        if not re.match(r"^[A-Z]\d{2,3}\.C\d{2,3}$", ref) or len(f) < 3:
            continue
        verdict = f[1].lower() if f[1].lower() in VERDICTS else "unclear"
        url = formats._url_in(f[-1]) if len(f) >= 4 else ""
        note = " | ".join(f[2:-1]) if len(f) >= 4 else f[2]
        card, claim = ref.split(".")
        notes.append({"card": card, "claim": claim, "verdict": verdict, "note": note.strip(), "url": url})
    paths.write_json(d / "grok.json", {"notes": notes, "skipped": ""})
    job.set_step("grok", "done", notes=len(notes), disputed=len(disputed))
