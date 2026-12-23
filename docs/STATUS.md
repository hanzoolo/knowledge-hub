# Knowledge Hub — status

**Resume here.** Last updated 2026-12-08 (first build session).

## Where we are
The prototype is built and has run once for real. All milestones from the build plan are done:

| | Milestone | State |
|---|---|---|
| M0 | Bridge client lock (`uyanixus/bridge/ask` + `protocol.take_client_lock`) | ✅ callers take turns; 3 tests in `bridge/tests/test_client_lock.py` |
| M1 | CLI, job folders, model adapter, plan step + approve gate | ✅ |
| M2 | Fill (Gemini, 4 cards/message, re-ask missing cards) | ✅ |
| M3 | Verify (fetch HTML/PDF, passage matching, page checks, badges) | ✅ |
| M4 | Review (ChatGPT, `END REVIEWED`) + merge | ✅ |
| M5 | Write (Opus per chapter, citation check) + publish | ✅ |
| M6 | First real run | ✅ see below |
| M7 | GTK4 reader | ✅ standalone app: SUPER+K / launcher, single instance, `--toggle`. Xvfb-tested, ~50 MiB PSS on its own; **not yet opened on the real desktop** |
| M8 | Definition audit + Grok on disputed claims | ✅ audit tested live on a copy; Grok failed live (see open issues) |

Tests: 22 offline + 5 reader (Xvfb), see `CLAUDE.md`. Reader memory trap: a test must import `khreader`
**before** `gi.repository.Gtk`. PyGObject initialises GTK on import, and `GDK_DISABLE` set after that is
ignored, so GL loads and PSS goes from ~50 to ~230 MiB.

## First real run: "how money works in a modern economy" (1 chapter, 4 cards)
- **Time:** about 2.5 min end to end. Opus plan 13 s, Gemini 35 s, fetching 14 pages 4 s, ChatGPT 32 s, Opus chapter ~65 s.
- **Claude cost:** plan ~2.7k tokens, chapter ~11k tokens (34 claims are only ~4k input). About $0.04 + $0.15 per chapter at list price.
- **Gemini does use live web search.** All 34 claims came with real, specific URLs (BoE Quarterly Bulletin PDFs, Brookings, Yale), and 25 of 34 key phrases matched the page exactly. That answers the discussion's open question 1.
- **Result:** 24 verified, 1 corrected, 2 disputed, 7 unverified, 0 rejected. 2,953-word chapter, 76 citations, all of them resolving.
- **The review step catches real problems.** M01.C06's phrase was on the page, but ChatGPT judged that the passage doesn't support the claim, so it's unverified. That's the "real quote, wrong claim" case from the discussion.
- **Fixed during the run:**
  - ChatGPT flagged 21/34 claims as "missing" and rewrote them, and the first merge rule accepted the rewrites as "corrected". Now a fix replaces a claim only when a real page shows it. Otherwise it's kept as an unchecked note.
  - The review prompt now says that most claims should get no line. That cut the patches from 23 to 19, which is still chatty, but the merge handles it.

## Inside UYANIXUS (2026-12-08, second session)
Built at the user's ask ("the processes must be in UYANIXUS"):
- **kh:** `--brief`/`--origin`, `replan`, `plan`, `plan-edit`, `--json` everywhere (with progress
  events and a pid so `status` knows running vs stopped), `extend` rounds (question, chapter,
  suggestions, retry-unverified; stable source ids; only touched chapters rewritten), `quiz`.
- **Reader:** `--open DIR [--file REL] [--quiz]`, the Quiz view (results in the pack).
- **UYANIXUS:** a Research conversation kind, the Research page and the Knowledge page (see its
  docs/ARCHITECTURE.md › Research). Tests: 27 kh offline + 6 reader (Xvfb) here; 5 Research
  window tests + all existing suites there.
- **Review fixes (same day):** failed extension rounds report "failed" (not "approved"); a
  deliberate stop (SIGINT, UYANIXUS's Stop) reports "stopped" and resumes; `status` gives the pid;
  the reader no longer jumps to the top or restarts a quiz when brought forward, and its quiz
  score updates as you answer. Tests: 29 offline + 7 reader.
- **Not yet run for real from UYANIXUS** (needs the user's go-ahead: it messages their accounts).

## Open issues / next steps
1. **Blocked pages (6/34).** `elischolar.library.yale.edu` and `parliament.uk` return 403 to scripts. Add a headless-browser fallback (Playwright with its own temp profile, not the bridge's Chrome) for `blocked` and `no-text`. Likely +15–20% verified.
2. **Grok "did not start a reply (no new message after 90s)"** on the live run. Look at the bridge's Grok tab (SUPER+SHIFT+A) for a dialog the bridge doesn't recognise. The step now skips instead of failing.
3. **Contested pairs:** the format says mainstream/heterodox, but some debates are really "current view vs. textbook view" (the money-multiplier question had to be hand-fixed in the plan). Consider "position A / position B", with [DISSENT] only for a named heterodox school.
4. **Compare against one Deep Research report** on the same chapter (open question 3), and try "Deep Research + verifier" by feeding its citations through `verify`.
5. **Reader:** open it on the real desktop (SUPER+K) and check the theme colours from `~/.config/controlpanel/design.py`. Still to come: a cards view, search.
6. **First real run from UYANIXUS:** a Research conversation end to end, then Quiz, one Ask, one Extend.
7. Commit + private GitHub repo (`gh repo create hanzoolo/knowledge-hub --private --source=. --remote=origin --push`) when the user asks.
