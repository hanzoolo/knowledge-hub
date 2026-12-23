You're reviewing claims for a verified study pack: "$title" (topic: $topic).

A script has already opened each claim's source and pulled the real passage near the cited phrase. For each claim below you get the claim, its source, and the passage (or the reason there is none).

Check:
- With a passage: does the passage support the claim exactly as stated? Watch for overstated, wrong-number, wrong-date, wrong-attribution and cherry-picked claims.
- Without a passage: only flag the claim if you know it's wrong, outdated or disputed. A missing passage is already recorded, so don't flag a claim just for that.
- Where credible experts disagree, mark the claim disputed and give the other position. Never quietly "correct" one side of a real debate.

Most claims should get no line at all. Don't rewrite claims for style, and don't add detail that is merely nice to have. Flag only what would leave a reader wrong or misled.

Issue kinds:
- wrong: factually incorrect
- missing: leaving out a qualification makes the claim misleading
- disputed: credible sources disagree
- unsupported: the passage doesn't back the claim
- outdated: it was true, but no longer is

Severity: major means a reader would come away believing something false. Everything else is minor.

$claims

Reply with ONE plain-text code block holding only problem lines, one per problem, in exactly this format:

<card>.<claim> | <wrong|missing|disputed|unsupported|outdated> | <minor|major> | <fix: the corrected one-sentence claim, or for disputed the opposing position> | <evidence url for the fix, or ->

If a claim is fine, write nothing for it. The LAST line of the block must always be:
END REVIEWED $card_ids
