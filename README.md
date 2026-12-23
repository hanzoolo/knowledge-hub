# Knowledge Hub

Give it a topic, get a **verified study pack**. Opus plans the pack and writes the chapters, Gemini researches claim by claim, a script checks every claim against its real source, and ChatGPT reviews each claim against that source passage. You read the result in Obsidian or in the GTK4 reader.

![The reader](docs/screenshots/reader.png)

*Part of [uyanArch](https://github.com/hanzoolo/uyanArch). The pack in the screenshot was made by `kh`.*

## Why I made it

I wanted to study a topic from research I could trust. Models agreeing with each other does not make something true, so this works as a verification pipeline: every claim is checked against its real source, disagreements stay visible, and I approve the plan before anything runs.

## Install

```sh
git clone https://github.com/hanzoolo/knowledge-hub
cd knowledge-hub && ./install.sh     # kh + khreader on your PATH, the reader in the app launcher
khreader                              # read packs (uyanArch binds it to SUPER+K)
```

Reading packs needs only `python-gobject gtk4`. *Making* packs also needs [Claude Code](https://docs.claude.com/en/docs/claude-code) and the AI bridge from [UYANIXUS](https://github.com/hanzoolo/uyanixus) (ChatGPT and Gemini through your own accounts), plus `python-beautifulsoup4 poppler` for checking sources.

## Use
**Normally from [UYANIXUS](https://github.com/hanzoolo/uyanixus)**: a **Research** conversation scopes the pack with Claude
and the models, writes a brief, and runs everything below with progress shown in the app. Its
sidebar › **Knowledge** lists every pack, with Open, Ask this pack, Quiz and Extend. The CLI is
what UYANIXUS calls; every command takes `--json`.

```sh
kh new --brief brief.md [--origin ID]   # start from a research brief (docs/FORMATS.md)
kh replan <job> "add a card on X"       # Opus revises the plan from your feedback
kh plan <job>                           # the plan as it stands (+ a waiting extension round)
kh plan-edit <job> --drop M02           # drop cards (or --drop-chapter 03)
kh extend <job> --question "…" | --chapter "title | scope" | --suggestions | --retry-unverified
kh quiz <job>                           # multiple-choice quiz from verified claims → pack/quiz.json
kh new "how money works" [--chapters N] [--cards N] [--audit] [--grok]
#   → Opus writes a plan: ~/.local/share/knowledge-hub/jobs/<job>/01-plan/plan.md
#     edit it if you want (chapters, cards, key terms, contested questions)
kh approve <job>        # checks the plan; nothing is sent to ChatGPT/Gemini before this
kh run <job>            # runs / resumes the rest, then publishes the pack
kh status [<job>]       # steps, counts, Claude usage
kh redo <job> <step>    # redo a step and everything after it (old files → trash/)
```
`<job>` can be any unique part of the job name. Needs `ai-bridge.service` running.

The reader's sidebar has a **Quiz** per pack that has one: one question at a time, then the
claim, its source passage and badge; answers go to `quiz-results.jsonl` in the pack.

Packs land in `$KH_PACKS/<pack>/` (default `~/Obsidian/ObsidianMain/knowledge-hub/packs/`): `pack.md`, `chapters/`, `cards/`, `sources.md`, `glossary.md`, `provenance.md`, plus `manifest.json` and `sources.json` for the reader. Open the reader with **SUPER+K** or **Knowledge Hub** in the app launcher. It's a standalone app and doesn't need UYANIXUS. From a terminal: `reader/khreader` (add `--toggle` to close it when focused). F9 toggles the drawer, F5 reloads the packs, and the reader also reloads them each time it's brought forward.

## The pipeline
| # | Step | Who | What |
|---|---|---|---|
| 1 | plan | Opus | topic → chapters, key terms, item cards, links, contested questions; **you approve** |
| 2 | audit *(--audit)* | ChatGPT + Gemini, then Opus | each defines the key terms separately; Opus settles them |
| 3 | fill | Gemini | 4 cards per message, every claim with URL + exact key phrase + date |
| 4 | verify | the runner | fetch each page/PDF, find the passage, check for dead links, soft 404s, blocks, paywalls, JS-only pages, date mismatches, single-source cards |
| 5 | review | ChatGPT | each claim against its real passage; returns only problems, ending with `END REVIEWED` |
| 6 | grok *(--grok)* | Grok | only disputed claims; skipped if Grok refuses |
| 7 | merge | the runner | final status per claim: verified / corrected / disputed / unverified / rejected |
| 8 | write | Opus | one fresh call per chapter, only that chapter's claims, every fact cited `[Sxx]` |

Claim statuses and source badges (`[CB] [GOV] [PAPER] [BOOK] [TALK] [WEB] [DISSENT]`) are explained in `docs/FORMATS.md`.

## Tests

```sh
python3 -m unittest discover -s tests
```

## License

MIT, see [LICENSE](LICENSE).
