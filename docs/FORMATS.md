# Formats

All model I/O is in plain-text line formats, with fields separated by ` | `. Chat sites mangle JSON. `khub/formats.py` parses these and tolerates the Markdown that chat sites return: fences, bullets, `**bold**`, `\|` escapes, `[url](url)` links, and headings before format lines. Lines it can't parse are kept as rejects, never silently dropped.

## Research brief (`kh new --brief`, khub/brief.py; UYANIXUS writes it from `set_research_brief`)
```
TOPIC | how money works            TITLE | How Money Works        LEVEL | beginner|intermediate|expert
GOAL | a question the pack must answer        (repeats)
CHAPTERS | 3        CARDS | 15                EMPHASIS | MECHANISM, INSTITUTION
PREFER | central banks, papers     AVOID | blogs     INCLUDE | …     EXCLUDE | …
CONTESTED | a debate to show both sides of    (repeats)            NOTES | free text
```
The plan prompt gets all of it, the fill prompt PREFER/AVOID, the write prompt LEVEL and GOAL.

## Plan (Opus → `01-plan/plan.md`, editable; `#` lines are comments)
```
TITLE | <pack title>
CHAPTER | <nn> | <title> | <scope>
TERM | <term> | <working definition>
CARD | <id> | <TYPE> | <name> | <chapter nn> | <focus>
LINK | <id> | depends_on|explains|contradicts|example_of|part_of | <id>
CONTESTED | <question> | <mainstream (author/work)> | <heterodox (author/work)> | <card ids>
```
Card id = type letter + two digits. Each type's fields:

| Type | Letter | Fields |
|---|---|---|
| PERSON | P | identity, key ideas, contributions, major works, criticisms |
| REFERENCE | R | thesis, evidence/method, findings, reception, access url |
| CONCEPT | C | definition, why it matters, example, misconceptions, disputes |
| MECHANISM | M | actors, inputs, steps, outputs, failure conditions |
| EVENT | E | date, participants, causes, sequence, consequences, interpretations |
| TECHNIQUE | T | purpose, prerequisites, procedure, example, limits |
| STRATEGY | S | objective, approach, conditions, trade-offs, risks |
| INSTITUTION | I | mandate, structure, powers, operations, accountability |

## Fill (Gemini)
```
CARD M01 | MECHANISM | Money creation by bank lending
C01 | steps | <one-sentence claim> | <url> | <5–12 words copied exactly from the page> | <YYYY-MM or YYYY>
SUGGEST | CONCEPT | <name> | <why>
```
Heterodox claims start with `Heterodox view:`, which the merge turns into the [DISSENT] badge.

## Review (ChatGPT)
```
M01.C03 | wrong|missing|disputed|unsupported|outdated | minor|major | <fix> | <evidence url or ->
END REVIEWED M01 M02 C01 I01
```
The `END REVIEWED` line is required. Without it the batch is asked again, and if it's still missing the batch counts as unreviewed. This is a change from the discussion's `C03 | …`: a message holds 4 cards, so refs need the card id.

## Audit (ChatGPT, Gemini) and Grok
```
<term> | <definition> | <source url>                                       (audit)
TERM | <term> | <settled definition> | <disagreement note or ->           (Opus resolve)
M01.C02 | both-credible|claim-stronger|other-stronger|neither | <note> | <url or ->   (Grok)
```

## Extension rounds (`kh extend`, khub/extend.py)
A round is `job.json › rounds[]`: `{n, kind, request, cards, claims, approved, done}`. Its new
material is `01-plan/round-N.md` (plan line format, new ids only), approved with `kh approve`;
its work goes in round folders (`03-fill/round-N/`, `05-review/round-N/`) and is merged into
the job's combined files. Source ids stay stable across merges (merge reuses the previous
merged.json's url → id map), so chapters written earlier still cite the right sources; only
the chapters the round touched are rewritten.

## Quiz (Opus → pack/quiz.json)
```
Q | <chapter nn> | <card.claim> | <question> | <A> | <B> | <C> | <D> | <answer letter> | <why>
```
Only questions whose claim exists and is verified/corrected are kept. The reader appends
`{at, qid, ref, chapter, chosen, right}` lines to `quiz-results.jsonl`.

## JSON output (`--json`)
`kh status/list` give `pipeline.summary(job)`: job, title, state (`planning`, `plan-ready`,
`approved`, `running`, `stopped`, `failed`, `done`), current step + label, steps, stats, pack,
brief, rounds, pending_round, usage. `kh run --json` prints one line per event: `step`
(running/done/failed), `progress` (plain words), `published`, `error`, then `summary`.

## Verify statuses (per claim, `04-verify/verify.tsv`)
| Status | Meaning |
|---|---|
| found | key phrase on the page (match ≥ 0.8: exact 1.0, normalised 0.95, fuzzy ≤ 0.9) |
| weak | plausible passage (0.55–0.8); the reviewer decides |
| not-found | page fine, phrase not on it |
| dead | 404/410, DNS failure, soft 404, redirected to the home page |
| blocked | 401/403/429/5xx: the site refused the script, which says nothing about the claim |
| paywall | paywalled, and the phrase isn't in the free part |
| no-text | almost no readable text (JS-only page, image PDF) |

## Final claim statuses (`07-merge/merged.json`)
| Status | Mark | Rule |
|---|---|---|
| verified | ✓ | passage found or weak, and no unbacked problem (an unbacked minor "missing" leaves it verified, with the fix as a note) |
| corrected | ✎ | the reviewer's fix appears on a real page: the claim's own source, or the evidence URL |
| disputed | ⇄ | credible sources disagree; both positions kept, never "corrected" |
| unverified | ? | no usable passage, not reviewed, or a problem whose fix no page backs |
| rejected | ✗ | major "wrong" and no page backs the fix; left out of the chapters |

An unbacked fix is kept as a **reviewer note (unchecked)** on the card. The writer never sees it.

## Pack folder
`manifest.json` (format 1): title, topic, job, stats, chapters `[{n, title, scope, file, words, citations}]`, cards, terms, contested. `sources.json`: `[{id, url, final_url, badge, title, page_date, claims: [{card, claim, field, text, role, status, reason, passage, heterodox, flags}]}]`. Chapters cite `[S01]`, which the reader shows as badges.
