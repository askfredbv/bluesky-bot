# Backlog archive

Closed items, findings and history moved verbatim from [`BACKLOG.md`](BACKLOG.md) on
2026-10-29 and, at the end of this file, the rest of it on 2026-11-16 (the 2027 plan, move 3). Nothing here is open. Section headings name where each block used to sit.

## Priority order — closed items and findings

Updated 2026-10-22. Items 1-3 and 5 are closed. **Correctives 1 and 2 of the 2026-10-19
finding shipped the same day; corrective 3 is tracked as #203.** Item 4 remains gated
on `keyword_substring_only_matches` data; it is not blocked.

**FINDING 2026-10-20 — a third of the content design was never reachable, and the
afternoon could not produce an AI post.**

Frederik noticed the same "senior reviews your code" theme recurring and asked whether it
was him. It was not. Measured over 2026-09-01..10-20: of 50 afternoon posts, 13 were
Pioneer and the other **37 came from a pool of 12 topics** — migrations and internal
documentation five times each, code-review dynamics three, four more themes four times.
The repeats are near-verbatim, not merely same-theme: 09-12 and 10-05 both open "Starting
from a blank page forces you to...".

Two causes, and the interesting one is not pool size.

**`Mode.STRATEGIST` was unreachable on a schedule.** `mode_selection_stage` read
`Mode.CURATOR if current_hour < 11 else Mode.MENTOR`, so Strategist fired only as a
*morning degradation* when news volume was too low. Its 19 topics had effectively never
reached a reader. A whole mode, written and tested, was dead in production — and nothing
reported that, because a mode that never runs logs nothing.

**Not one of the 12 Mentor topics touched AI**, on an account whose subject is AI
mentorship. Every AI post it has ever made was the morning Curator; the afternoon was
structurally incapable of one.

Fixed together: the afternoon now alternates Mentor/Strategist on day parity (stateless —
no Gist field, and a missed or re-run day cannot desynchronise it), MENTOR_TOPICS gains six
AI *practice* territories (deliberately not news — the Curator owns that), and
SECONDARY_TOPICS gains five horizon ones. The afternoon pool goes 12 → 42, so a topic
returns on the order of two months rather than two weeks.

**FINDING 2026-10-19 — our review effort is aimed at `.py`, and that is not where the
bugs were.**

A security scan on 2026-10-14 (#189-#195, four P1s closed) did not prevent a run of
defects five days later. Most of that is not the scan's fault and the distinction is the
useful part:

- The workflow-injection P1, the committed `seen_articles.json.bak` P1 and the eight
  reservation P2s were all in code written **that same day**. A scan certifies a commit,
  not a repository; its half-life here is days. The review loop caught all of them.
- **The exception is the one that counts.** `git log -S` dates the image-prompt bug to
  **2026-04-18 (v4.11.0)**. Six months, through the scan, through every release since,
  through a green test suite and a clean mypy. `No text, no people, no hands` was in the
  instruction to the prompt-*writing* model; the prompt it produced reached the image
  model carrying nothing. Live posts on 10-17 and 10-18 rendered captions, one reading
  `USER: ADNIN > LDAD`. No scanner looks for "this instruction went to the wrong model".
  What found it was opening three images.

**This is the third occurrence of the same meta-lesson.** `RETRO_2026-05-08` (six weeks
on top of a placeholder fallback; corrective: *open the live feed first*) and the
2026-10-12 cold read (2 of 20) say the same thing. It has been written down twice and
automated zero times, so it only fires when somebody happens to look.

**The structural read:** every finding that day outside the reservation work was in
something that is **not source code** — a `.yml`, a `.bak`, a `.png`. The scan, Codex,
pytest and mypy are all aimed at `.py`. The highest-severity item was found by reading a
*file list*. The three correctives below close that gap in the three places it opened.
They are deliberately unnumbered: the numbered list under them is the standing
priority order and renumbering it to insert these would break every reference to it.

**[DONE 2026-10-19] Corrective 1 — lint the workflows.** `workflow-lint.yml` runs
`zizmor --offline --min-confidence high` on every PR. Verified against a repro of the
real bug before shipping, not assumed: zizmor flags it `error[template-injection]` at
High confidence, and the gate passes on the workflows as they stand. The confidence
threshold is the deliberate part — all 19 current findings are Low confidence (14
`artipacked`, now tracked as #204) while the P1 was High, so gating on confidence
separates them exactly without switching any audit off. Original note: The self-inflicted P1 that day was `${{ inputs.topics }}` interpolated
into a `run:` block, which GitHub substitutes into the script text before bash parses
it: a dispatcher supplying `$(...)` would have executed it in a step holding
`GEMINI_API_KEY` and both Cloudflare secrets. That is a textbook class a linter
catches permanently for one CI step. **Cheapest item here and the only one that closes
a class rather than an instance.**

**[DONE 2026-10-19] Corrective 2 — fail CI on a tracked state artifact.**
`tests/test_repo_hygiene.py` asserts no state file or sibling is tracked, and that
`.gitignore` still carries the patterns — the second test catches the edit that would
let the next one through, which is the failure that actually happened. Proved by
force-adding a `.bak` and watching it fail, then pass again once removed. Original note: A test run wrote `seen_articles.json.bak`, `.gitignore` covered only the bare name, and
it was committed. A committed `.bak` defeats the 2026-09-11 stray-`.bak` guard
specifically: `_load_json_with_repair_strict` returns `from_file=True` for a restored
backup, so an empty-but-**trusted** state would overwrite the real Gist and erase every
seen link, topic and Pioneer cooldown. The patterns are fixed (#200), but the class is
not: roughly ten lines asserting `git ls-files` returns nothing state-shaped turns a
human noticing into a gate. A human noticing is what we got, and only by luck.

**[DONE 2026-10-19 → #203] Corrective 3 — look at the output on a schedule.** The only
possible detector for the item that actually shipped damage for six months.
`voice-audit.yml` already did this for the text; the gap was visual.
`image-audit.yml` now runs on the 1st of each month and opens an issue whose body **is**
the pictures — GitHub renders the Bluesky CDN URLs inline, so the human step is scrolling
images, not reading a report about images. Both halves of the visual surface are in it:
the generated illustrations (an unambiguous `app.bsky.embed.images`) and the Curator link
cards, whose thumb may be the article's own or one the bot generated — the public feed
cannot tell them apart, so the report says so instead of guessing. The images also ride
along as an artifact, for full resolution and for after a post is deleted.

Deliberately **no score, no dashboard, no pass/fail**, and
`test_report_renders_one_image_per_item` fails if the output ever becomes a summary
instead of pictures. A number would have read green for all six months; what found the
bug was opening three images. Two minutes a month, which is what the operating goal
allows.

1. **[DONE 2026-10-08] Live-verify the 2026-10-06 scoring changes.** Read on the 07:00 UTC
runs of 10-07 and 10-08. Both beat the baselines (a primary source in the shortlist in
2 of 21 runs before; 13 of 21 runs offering one publisher; 79 of 105 slots arXiv):
10-07 offered four distinct publishers including two tier-1, 10-08 three including two
tier-1, and `tier1_source_promoted` fired on 10-08. `recent_topics` now records
`General`, so the cooldown washes through as designed.
`keyword_substring_only_matches` put a number on the loose matching across the whole
pool, not just titles: 311 of 1165 items on 10-07 and 338 of 1328 on 10-08, almost all
of it the three-letter `app`. That is the data item 4 is gated on.
2. **[DONE 2026-10-08] Cut the release.** v4.28.0, seventeen commits since v4.27.1.

**[KEPT 2026-10-26] TRIAL: Sonnet as primary. Opened 2026-10-12, decided 2026-10-26.**
`ANTHROPIC_CHAIN_POSITION = "primary"`, so `claude-sonnet-5-5` writes the posts and
the Gemini chain is the fallback. **Revert is one word**: set that constant to
`"fallback"` and the 2026-10-11 behaviour returns exactly, no other change needed.

*Basis is craft, not metrics, and that is the honest version:* Frederik prefers how
Claude writes. The supporting evidence is weak and recorded as weak — `gemini-3.7-flash`
drew **zero of ten** blind picks across two sessions and four articles, but ten picks
cannot carry a conclusion and the 2026-10-10 result did not replicate. Sonnet over Haiku
because the 2026-10-12 picks split 1-1, which at n=2 is no information rather than a
tie; what was informative is *which* article each won — Haiku took the one with an
obvious angle, Sonnet the dry tabular-ML benchmark. The Curator's diet is mostly dry
(arXiv held 79 of 105 candidate slots historically), so an edge on hard material is an
edge on most real runs. Cost is not the deciding factor: ~$3/month against ~$0.16.

*Decide by reading the live feed*, which is this project's established method
(2026-06-12, 2026-08-19) and costs no extra time. **A blind read is not the method
here:** on 2026-10-12 only 2 of 18 trial entries cleared Frederik's "would I post this"
bar, across all three models, which says the side-by-side bar is not the production bar
and may say the prompt matters more than the model. That 11% is itself worth chasing
separately — see the note under item 5.

**Decision, 2026-10-26: KEEP.** Frederik's call, on the craft basis the trial opened
with. `ANTHROPIC_CHAIN_POSITION` stays `"primary"`; the revert switch above still works
if that ever changes. No count of "would I post this" yeses was taken for the trial
window, so there is no number to set against the 2-of-20 Gemini baseline below.

*What the two weeks showed, read from the live output on the day, not from the repo:*
- **28 of 28 daily runs green, none missed.** The `model_used` log line names
  `claude-sonnet-5-5` on 27 and `claude-haiku-5-5` on one (10-21 07:00), where Sonnet
  overshot 300 characters twice, `validate_summary` rejected both and the chain fell
  through as designed. Nothing unvalidated was posted.
- **Length overshoot is Sonnet's one measurable habit:** 4 of 28 runs, against 2 of 29
  for `gemini-3.7-flash` in the window before. Every one was caught. Not worth a change
  on its own; worth knowing if the Curator prompt is edited.
- **Mastodon carried the same 28.** The untagged ones are the #194 outage (four) and
  one `mastodon_tags_empty` on 10-21, which is the reviewer working.

**Unblocked by this decision:** the Mentor-prompt work under item 5, held since
2026-10-12 so that two changes would not confound each other on the same output.
3. **[DONE 2026-10-10] Wiki debt.** Wiki `bc7e2e6..f83dc21`, verified on the rendered
pages rather than the raw files: `Home.md` (tests 980 → 998, the model chain now
ending in `claude-haiku-5-5`), `Configuration.md` (the optional `ANTHROPIC_API_KEY`
secret and `ANTHROPIC_FALLBACK_MODELS`), `Troubleshooting.md`
(`fallback_provider_armed`), `Architecture.md` (`src/llm.py`, `fallback-probe.yml`,
the dispatch rule and the append-after-`filter_available_models` ordering).

**Most of this list was already written and the item was stale.** The scoring
constants (`TOPIC_REPEAT_*`, `TIME_DECAY_*`, `TIER1_SOURCE_SCORE`,
`MIN`/`MAX_GEM_CANDIDATES`, `MIN_TIER1_CANDIDATES`), the monthly `MOMENTUM_PRODUCTS`
note, the four v4.28.0 log events, source-mixed `select_candidates` and the host
matching were all present before today — only the fallback entries and the test
count were genuinely missing. The v4.28.0 release recorded itself as having updated
Home only, so the ledger over-reported the debt for two releases.
**Lesson for `RELEASING.md` §3: check each page before carrying a debt list forward.**
An item that overstates what is outstanding gets deferred as if it were large, which
is how this one survived three releases.
5. **[DONE 2026-10-20 — RAN IT, then re-ran it after review. Item 1 worked; the claim about the model did not survive. → #210, closed 2026-10-22 with no change made]**
**Re-run the Curator judgement test.** Position entropy cannot tell a wise choice from
an arbitrary one; tier capture when candidate quality *varies within a batch* can
(framing from an outside review, 2026-10-06). The baseline was unanswerable: only
**5 of 21** batches posed a real test at all, and the model captured the top-tier item
in 1 of those 5 — n too small to mean anything. Item 1's fix is what makes the metric
meaningful, and it did.

**Ran it, got it wrong, and re-ran it.** The first pass reported "16 of 20 batches test,
tier capture 1 of 13" and concluded the model was the source of the arXiv skew. Codex took
that apart on #211 and was right on all four counts: the window mixed pre- and post-fix
runs, the tier lookup reimplemented a substring bug `source_tier()` had removed in #169,
three runs were excluded on a criterion correlated with the outcome, and the choice counts
had no exposure denominator. What follows is the corrected run. The method section below
exists so the next person does not repeat the same four mistakes.

**Item 1 worked, and by more than the first pass credited.**

| | pre-fix (to 10-06) | post-fix (10-07 on) |
| --- | --- | --- |
| batches posing a real test | 2 / 6 | **14 / 14** |
| floor-tier slots offered | **67%** (20 / 30) | 29% (20 / 70) |

Four of the six pre-fix mornings had an all-floor shortlist — five arXiv items out of five,
so the model had nothing to choose between. After the fix every batch varies. The scorer is
doing its job on the supply side, which is the precondition this metric was waiting on.

*That 67% is itself a correction Codex caught on #211.* The first version of this table said
pre-fix exposure was **0%**, which contradicted the sentence above it. The cause was in the
script, not the prose: exposure was averaged over the batches that *vary*, and the four
all-floor batches do not vary, so the batches that are the entire pre-fix story were excluded
from their own denominator. Same class of error as the three runs dropped on the first pass.
**Exposure is counted over every batch in the window, including the ones that pose no test.**

**Tier capture, post-fix: 1 of 14.** The top-tier item won once, on 10-20
(engineering.fb.com). On 10-08 the shortlist was `[10, 10, 9, 3, 3]` and a 3 won; on 10-09
`[10, 10, 8, 3, 3]` → 3; on 10-15 and 10-16 the same shape, same outcome.

**But the exposure denominator does not support "the model reaches for arXiv".** Floor-tier
items are **29% of offered candidate slots and 43% of choices** — over-selected by roughly
1.5×, not grabbed indiscriminately. At n=14 that margin is **not statistically meaningful**,
and the honest statement is the weaker one: the scorer now offers variety, the top tier
rarely wins, and whether that is a model preference or noise is **not established by 14
runs**. The first pass claimed it was. It should not have.

**What does survive.** Tier capture of 1 in 14 is low however the floor picks are read, and
seven of the thirteen misses went to tier 7–8 (the-decoder, simonwillison) rather than to
the floor. Those are plausibly the *better* read — Simon carries a contestable claim and a
corporate blog usually does not — which means tier capture is measuring the wrong thing as
much as it is measuring a problem. A metric that separates "chose a lower tier that reads
better" from "chose the floor" is a precondition for acting on any of this.

**And the 14 runs are two selectors, not one** (Codex, #211). `claude-sonnet-5-5` became
primary after the 10-12 morning run, so the window is 6 Gemini mornings and 8 Sonnet ones.
Taken from each run's `model_used` log line rather than from the trial's opening date:

| post-fix arm | runs | floor offered | floor chosen | top tier captured |
| --- | --- | --- | --- | --- |
| `gemini-3.7-flash` (10-07 → 10-12) | 6 | 30% | 50% | 0 / 6 |
| `claude-sonnet-5-5` (10-13 → 10-20) | 8 | 28% | 38% | 1 / 8 |

Pooling was not hiding a reversal — both arms over-select the floor, Gemini by 1.7× and
Sonnet by 1.4×. What the split actually shows is how little is behind the pooled number:
**six runs and eight runs**. Neither arm can carry a claim about either model, and the one
top-tier capture in the whole window is Sonnet's, on 10-20.

Tracked as **#210** — **closed 2026-10-22 with no change made.** The issue set its own
precondition, to read the floor picks as posts before touching anything. That was done:
all six pulled from the public feed, and they are good posts. Five of the six open with a
finding rather than a summary, each carries concrete specifics, and the closing lines land
("Tokenization was a compute crutch", "Slow and correct can still be wrong"). So tier
capture measures provenance, not quality — a tier-10 corporate announcement usually
carries no contestable claim, and a contestable claim is what this voice needs. Acting on
1-of-14 would have optimised away exactly those posts. The metric this item asked for was
never built, deliberately: it was a precondition for deciding whether a problem existed,
and reading the output answered that more cheaply than building it would have.

*Left on the table rather than built, because nothing shows it is needed:*
`select_candidates` already mixes the shortlist and `calculate_relevance_score` already
penalises a repeated **topic**, but nothing penalises the same **host** winning
repeatedly — six arXiv papers can be six distinct topics and pay nothing. A host-repetition
cooldown beside the topic one would be about ten lines with no prompt edit and no voice
risk. Whether 43% of mornings from one host reads as monotonous is a question about
variety rather than quality, and it is a reader's call, not a measurement.

*Method, so it can be re-run — and so the first pass's four errors are not repeated:*
score the window from **2026-10-07 only** (the scoring fix's first live run; earlier runs
answer a different question); tier every link with **`src.news.source_tier`**, never a
dict lookup over `SOURCE_TIERS`, because production matches on hostname with exact-or-suffix
and most-specific-wins and a substring test was removed in #169 as a spoofing hole; take the
chosen link from the **public Bluesky feed's link-card URI**, not from `chosen_link` in the
log, because `main.py` only logs that inside `curator_link_realigned` when the choice
*differs* from the top item, so absence correlates with the outcome; and report **offered
versus selected** per tier, since a choice count alone cannot distinguish preference from
availability, counting exposure over **every** batch in the window and not only the ones that
vary, or the all-floor batches vanish from the denominator they define; and read `model_used`
off each run, because the window spans a change of primary model and the date the trial opened
is not the date the model changed.

**Data point, 2026-10-10 (n=1, human):** during the fallback model trial, `ttok 1.0`
scored **12.1**, second-highest of that day's pool, and Frederik — reading five models'
posts about it blind — reported he "didn't quite catch the second article as being
interesting" and could not judge voice on it. So a near-top score bought an item the
author found unpostable. That is the gap this item is about, observed from the human
side rather than from tier capture: the scorer ranks *provenance and keywords*, and
nothing in it ranks whether there is a "so what". One observation on one article
proves nothing on its own; it is recorded so the 10-20 re-run has something concrete
to look for, and because the same pool's top item (`Python 3.15`, 8.8) read fine.

**Measured 2026-10-12, and it is bigger than this item.** See the cold-read finding
immediately below: the thing that predicts a postable Curator post is whether the
item carries a *contestable claim*, and no scoring signal rewards that. Tuning
keyword magnitudes (item 4) optimises a different axis.

**FINDING 2026-10-12 — the prompt is the binding constraint, not the model. Mentor is 0/10.**

Frederik read the last 20 live posts (2026-10-02 → 10-12) cold, stripped of dates,
engagement and model labels, answering one question: *would I post this?* **He said yes
to 2.** That 10% **replicates the 11%** (2 of 18) from the same day's blind model trial,
which settles a confound: the side-by-side bar and the production bar are the same bar,
so the trial figure was not an artefact of reading variants back to back. All 20 posts
were Gemini-written; the Sonnet trial began at 14:30 that day.

**Split: Curator 2/10, Mentor 0/10.** Mentor is half the output and produced nothing
publishable in ten attempts.

**The yeses contest; the misses relay.** Both picks name a specific party's specific
claim and undercut it ("Sixteen million downloads … *sounds like adoption until you
check what was tuned*"; "Odyssey-3 *claims* top physics scores … *Demos show capability.
Production needs rigor.*"). That is the shape of Frederik's own canon line, *"Your
sell-in numbers tell you what left your warehouse."* The 18 misses are competent and
readable. They inform and take no position. **Useful negative result:** the two Pioneer
posts in the window (Dartmouth 1955, Dijkstra's 1,318 manuscripts) are concrete, dated
and specific, and were both rejected — so concreteness is *not* sufficient. Taking a
position is the variable.

**Why Mentor fails structurally.** The Curator receives an artefact: a named party, a
number, a URL. The Mentor receives a category from `MENTOR_TOPICS`. There is nothing to
push against, so it must invent both subject and opinion, and generality is the only
available output. Three things in `SYSTEM_INSTRUCTIONS_MENTOR` then push it further that
way: the line *"Observational is often stronger than prescriptive"* explicitly asks for
an unattributed general pattern; the task line asks it to *"find the angle on this topic
that most people don't articulate"*; and **its one worked example is itself an aphorism**
("The first 10 minutes of a retro set the tone for the next six weeks"), which matters
because models anchor hard on examples.

**Candidate fixes, by expected effect:** replace "observational over prescriptive" with a
requirement to name a belief and undercut it; swap the exemplar for two of Frederik's
real lines; require a concrete anchor (a number, a named tool, a specific situation),
which `STYLE_GUIDELINES` demands and the Mentor prompt never asks for; deepest and
largest, feed Mentor an artefact rather than a topic.

**Deliberately not acted on before 2026-10-26.** The Sonnet trial is running. Changing
the Mentor prompt now moves two variables at once and neither result would mean
anything — the failure mode `RETRO_2026-05-08.md` exists to warn about.

**2026-10-26: the subject was the binding constraint, not the prompt.** Frederik re-read
the 28 live Sonnet-trial posts and marked voice and subject separately. Voice passed 27 of
28. Subject passed 21 of 28 overall, but only 2 of 7 Mentor posts. All five rejected Mentor
subjects came from the developer-flavoured seeds: drafts versus blank pages, writing for
someone who has decided, technical-looking decisions, senior code review, advice versus
outcomes. His reason: *"I'm not a developer nor do I document features ... People who know
me would not understand I posted this."*

So the prompt fix was tested and not shipped. All three rewrites of
`SYSTEM_INSTRUCTIONS_MENTOR`, sampled through the real `generate_content`, turned their own
wording into the post's opener: "The belief:" on 4 of 5 posts, then "Everyone says", then
"Early in your career you assume" on 5 of 5. With Sonnet writing, the unchanged prompt
already takes positions.

**What shipped instead: `MENTOR_TOPICS` rebuilt from his own articles.** Read live
2026-10-26. Frederik kept 21 of 25 drafted seeds. Sources:

| Seeds | Source article |
| --- | --- |
| right things vs things right; listening first; validating your read | fvh.com "Juiste dingen doen, dingen juist doen en dingen gedaan krijgen" (2021-12-28) |
| a tool as a way to avoid the work | fvh.com "Dingen gedaan krijgen versus dingen doen" (2019-11-06) |
| leaving when the board stops listening to numbers | fvh.com "Opstarten als zelfstandige…" (2017-12-29) |
| a network in your phone; "thank you", "well done", "no" | fvh.com "Duizend dagen zelfstandig" (2019-09-22) |
| change not forced by running out of the old way | fvh.com "Het stenen tijdperk is niet gestopt…" (2019-06-10) |
| maintenance mistaken for progress | fvh.com "Over mobiliteit en tijd" (2019-04-28) |
| a project against a dated plan, milestone by milestone | fvh.com "Verbouwen in de hoogste versnelling" (2010-07-12) |
| supplier negotiation prep | askfred.be "Preparing a Negotiation Box for Supplier Deals" (2023-12-07) |
| a sales team that stopped trusting its CRM data | askfred.be "CRM Data Quality: What Goes Wrong and How to Fix It" (2024-10-23) |
| a shared library nobody uses | askfred.be ResourceSpace DAM post (2016-11-10) |
| change management in the last two weeks | askfred.be "The tool rarely fails. Adoption fails." (2026-04-29) |
| the unofficial spreadsheet | askfred.be "Digital Transformation in SMEs…" (2026-06-13) |
| sell-in vs sell-through | askfred.be "Knowing Your End User When You Never Meet Them" (2026-03-10) |
| an AI vendor that survives five years | askfred.be "Don't buy the best AI. Buy the one that survives." (2026-05-30) |
| four AI-practice seeds | kept from #208 |

Cut by Frederik from the draft: independent's insurance, who helps you start out, the
post-migration cleanup, measuring after every change. The 2026 askfred.be posts are partly
AI-rewritten, so they lend a subject only. **Lesson for the next pool edit: judge a seed by
"would people who know me recognise this as mine", not by whether the post reads well.**
Sonnet writes a wrong subject well, which is exactly why the earlier reads missed it.

**Engagement cannot adjudicate this, and was checked.** Across the same 20 posts: 10
likes, 1 repost, **0 real replies**. The six `replyCount` hits were the bot replying to
itself, the second part of two-part threads — verify with `getPostThread` before ever
reporting replies as engagement. The whole range is 0–2 interactions per post and the
newest pick was 2 hours old against 235 for the oldest, so there is no variance to
explain and no age-fair comparison to make. One mildly encouraging number: 12 of 20 drew
at least one interaction, against the historic 41-of-42-zero baseline in `AGENTS.md`.

7. **Remaining open issues** — fix when convenient (see §2)

**CLOSED 2026-10-06 — voice: the em-dash rule works, no follow-up needed.** The 2026-09-12
rule said to add reject-and-regenerate only if `em_dash_detected` did not fall to ~0. Across
44 production runs from 2026-09-13 to 10-06: **`em_dash_detected` 0, `hype_words_detected`
0.** Both detectors stay as measurement; neither needs escalating to a hard reject.

Post-length hard enforcement **shipped in v4.15.3** (2026-04-22) — see §2 for the retro.

## §1 — Option 1 history (2026-05-08 to 2026-10-06)

**2026-05-08:** explicit commitment to Option 1 over Options 2 (representation) or 3 (craft). See `RETRO_2026-05-08.md` for the framing decision and `PLAN_engagement.md`'s GOAL CHANGE block for the phase re-ordering.

### Shipped 2026-05-08 → v4.19.0

Nine commits (`8c99378` … `27a1b1f`) landed Option 1 work and were validated in production over the following days: `gemini-2.5-pro` as primary model, `growth.json` follower-count snapshots, Curator "lead with the finding" prompt rewrite, Mentor topic pool 4 → 12, ruff CI integration. See the 2026-05-11 release notes for the substantiating live-feed read.

**Reading discipline (binding per retro):** pull the live feed via `app.bsky.feed.getAuthorFeed` and read the posts. Metrics are not a substitute for reading.

### Next after validation

1. **Phase 4b — proactive replies** [**code-complete, dormant**]. The only audience-acquisition lever in the plan. Watchlist exists from Phase 4a (two seeded handles, kept in the gitignored `scripts/watchlist_candidates.py` / loaded at runtime from the `PROACTIVE_REPLY_WATCHLIST` env var — named targets are out of the public repo as of 2026-06-15). **Shipped:** commit 1 `0d04426` (state schema + I/O); commit 2 `639fa05` (`generate_proactive_reply` + SKIP contract); commit 3 `f0484b6` (scan/filter/pick/stage); commit 4 `1f3585e` (scan workflow + entry point); commit 5 `6e1e838` (approve/reject + posting workflow — first commit where a reply can actually go live on Bluesky, via explicit `workflow_dispatch action=approve`). Daily run is unchanged; kill-switch verified intact across all five commits. **Both workflows ship dormant.** Production activation requires manual steps: enable both workflows in the Actions UI; add a cron-job.org trigger for `proactive_scan.yml` at ~10:00 UTC; manually fire `approve_pending_reply.yml` when you want to approve or reject a staged draft. Phase 4b is complete as code and dormant — the README notes the pipeline (`src/proactive.py`, "dormant; human-gated"), and the real-handle scrub since then also covered the few-shot examples and test fixtures (Type B/C, #63/#64). The 2-week production validators per `PLAN_engagement.md §4b` begin from the day the workflows are activated. See `PLAN_engagement.md §4b` for the full map.
2. **Custom-feed outreach** (user action, async, ~1h). Identify 3–5 relevant AI/tech Bluesky custom feeds; ask curators to include `@askfred.be`.

~~Bluesky session cache fix~~ shipped 2026-05-15 in v4.20.1 (`76f1287`) — cache actually works now, was decorative before due to missed REFRESH events.
~~Reach data spike~~ shipped 2026-05-12 in v4.19 (`48333a9`) — Bluesky exposes `quoteCount` and `bookmarkCount`, not impressions; both now captured in `post_metrics.json`.

**Phase 2 (weekly digest) and Phase 3 (scoring multipliers)** remain data-gated and lower priority under Option 1. Building them before 4b ships is the trap the retro documented.

## §2 — Closed issues

Nothing here is open. Every item this section tracked was resolved, and the detail
lives where it belongs: the commit that fixed it, its PR, and the release notes.

The two lessons that were worth keeping are promoted into `AGENTS.md` review
priorities §3 (capture the error message, not just its type) and §4 (state-persistence
failures log at ERROR, not WARN) — binding rules rather than stories.

Resolved here, newest first: the 2026-09-09 freeze-audit leftovers (#133–#139); phantom
writes to post-dependent state (v4.25.1); the duplicate-source-posts follow-ups
(`2be1148`, `76f1287`); the whole-codebase mypy gate; `ruff` in CI; post-length hard
enforcement (v4.15.3); broken-promise teasers; the `post_metrics.json` formatting-feature
schema; the Bluesky session cache; the model-priority chain; and the Imagen 3 image path.
Full evidence for the freeze audit is in its ledger at
`C:/claude/bluesky-bot/scratch/AUDIT_2026-09-09_ledger.md` (local, not in the repo).

## §3 — closed observational items

- **~~Lockfile-check vs Dependabot `--strip-extras` friction~~ — CLOSED 2026-10-27 by #234.** Dependabot kept proposing `google-auth[requests]` where CI strips the extra, so every Dependabot PR failed `lockfile` until someone hand-edited it (#46, #47, #49→#50), and from #98 the bumps were switched off altogether. The fix went the other way from the one parked here: CI keeps `--strip-extras`, and `.github/workflows/dependabot-lockfile.yml` regenerates both lockfiles with the same `pip-compile` commands on every Dependabot PR and pushes the result back. Weekly minor/patch bumps are on again, as one grouped PR; #235 was the first and passed without a hand-edit.

## §4 — `PLAN_engagement.md` phase table (parked 2026-10-06)

**`docs/PLAN_engagement.md`** is the plan covering everything that needs sequencing:

| Phase | What | Effort | Trigger |
|---|---|---|---|
| 1 | Capture: metrics + feed health + per-post idempotency | ~5h | **Now** (this is §1 above) |
| 2 | Surface: weekly digest (posts + feeds + strategist-fallback freq + partial-delivery counts) | ~1h | After Phase 1 has run 2+ weeks |
| 3 | Act: scoring multiplier, Mentor topic weighting, pioneer pruning | ~3h | After 4+ weeks of Phase 1 data |
| 4a | Recon: virtual-follow watchlist script | ~1.5h | Anytime after Phase 1 ships |
| 4b | MVP replies: 2–3 handles, human approval gate | ~4h | After 4a produces ranked watchlist |
| 4c | Expansion: 8–10 handles, gate maybe lifted on trusted handles | ongoing | After 2+ weeks of 4b approved-reply data |

Total path-to-finish: ~14.5h spread over 2–3 months of calendar time, gated by data accumulation. Each phase has explicit success criteria that gate the next.

## Changelog before v4.31.0

- 2026-04-22: Pioneer-dimension telemetry item removed from §5 — subsumed by engagement plan (post metrics already capture `pioneer_id` context, so pioneer-category performance falls out of the digest for free).
- 2026-04-22: Consolidated §5 future ideas into §4 plans. Promoted per-post idempotency and feed health into their own plan docs. Strategist-fallback frequency folded into the engagement plan's digest (free rider — `mode` is in the post_metrics schema).
- 2026-04-22: **Collapsed five plan files into one.** `PLAN_engagement.md` is now THE plan, with four phases covering metrics + feed health + per-post idempotency (Phase 1), weekly digest (Phase 2), scoring feedback (Phase 3), and proactive replies (Phase 4 a/b/c). Deleted: `PLAN_engagement_feedback.md`, `PLAN_per_post_idempotency.md`, `PLAN_feed_health.md`, `PLAN_proactive_replies.md`, `PLAN_v4.16_slim.md`. The v4.16 slim refactor moved to BACKLOG §3 as a one-liner with the layout inline (no plan doc needed for a mechanical file split). §5 removed entirely — the unified plan structure makes a "future ideas" bucket redundant; new ideas either fit into a phase or live in §3 until a trigger.
- 2026-08-29: **mypy foothold → whole-codebase gate.** All 32 known mypy errors across the 8 remaining modules cleared incrementally (#88–#92); CI now type-checks `src/ main.py` wholesale. Two real fixes surfaced (`main.py` gather `BaseException` guard; `agents.py` Gemini `.text` Optional contract); the rest were over-narrow annotations. Closed as a §2 resolved entry; the §3 `pyproject.toml` migration trigger is now fired (mypy + pytest-cov both landed).
- 2026-08-29: **`pyproject.toml` migration.** `requirements.in` → `pyproject.toml` (runtime deps + `dev` optional-dependency group). Pinned lockfiles kept: `requirements.txt` (runtime, production) + `requirements-dev.txt` (runtime + dev, CI), both generated from `pyproject.toml` by `lockfile-check.yml`. Dev tooling (ruff/pytest/mypy/pytest-cov) no longer installs into production runs. §3 trigger closed.
- 2026-08-31: **Request-level SDK timeout on every google-genai call (shutdown-hang fix).** Deferred from PR #101, where Codex noted the `asyncio.wait_for` around `generate_post_image` cancels only the awaiting coroutine, not the `asyncio.to_thread` worker — so a truly-hung synchronous call keeps its thread alive and `asyncio.run()` blocks in `shutdown_default_executor()` at exit, starving `daily_post.yml`'s post-run Gist snapshot. Fix: centralised client creation in `agents._get_client`, which sets `HttpOptions(timeout=IMAGE_GENERATION_TIMEOUT_SECONDS * 1000)` (ms) so the call itself raises and the thread finishes; covers text posts, image generation, and model discovery uniformly. `wait_for` kept as belt-and-suspenders (POST still ships without the image). Verified on the runner first (image-probe extended: generous per-request/client timeout still returns image bytes for the live `IMAGE_MODEL`; a 1 ms budget fails fast — proving the ms unit).
- 2026-08-31: **De-staled the image-probe "model is dead" notes (#103, doc-only).** The #102 probe run showed `gemini-3.1-flash-image` returning image bytes again (608 KB), contradicting the docstring in `scripts/probe_image_models.py` and the comment in `image-probe.yml`, which still said it "went unreachable ~2026-08-26". Both reframed as history (brief outage → reachable again by 2026-08-31) plus a standing diagnostic that also verifies the request-level `HttpOptions` timeout; the `# (now-dead) model` candidate comment corrected to `# the bot's live IMAGE_MODEL`. Comments/docstrings only — no behaviour change.
- 2026-08-31: **Release v4.24.0.** Cut from `main` after #98–#104. Bumps the version (README title, `main.py` startup banner, `pyproject.toml` `[project]`, BACKLOG header) v4.23.0 → v4.24.0. A visuals-and-resilience release: 100% image rate + Curator fallback image (#101), image telemetry + FORCE_MODE/FORCE_IMAGE hooks (#100), the request-level SDK timeout shutdown-hang fix (#102), the image-probe diagnostic workflow (#99), doc de-staling (#103/#104), and dependabot narrowed to security-updates-only (#98). No voice/content-shaping change beyond the version string; #101's 100%-image behaviour is the one runtime change and it landed earlier.
- 2026-09-03/04: **News coverage: primary-source feeds + feed-health alert + image rate 0.85.** Prompted by missing an obvious Google model launch. Root cause had two halves. **Half one, fixed here — coverage:** removed the dead `www.anthropic.com/news.rss` (404 since the claude.com rebrand, no usable replacement exists — it had been silently failing every run) and added verified-live primary vendor blogs (`blog.google/technology/ai`, `blog.google/products/gemini`, `mistral.ai`, `developers.openai.com`, `blogs.nvidia.com`) with matching `SOURCE_TIERS`, so a flagship launch enters the pool first-hand at tier 10 instead of arriving hours later via a lower-tier aggregator. **Feed-health alert:** `check_feed_health_alerts` warns on a *configured* feed that has died quietly, as **two distinct time-based signals**: **broken** (no successful fetch in `FEED_HEALTH_BROKEN_AFTER_DAYS`) and **stale** (fetches fine but no usable entry in `FEED_HEALTH_STALE_AFTER_DAYS`, catching a 404-served-as-HTML or a format change while tolerating a genuinely quiet publisher). Deliberately not merged into one metric: a single-metric version oscillated between false-positiving on quiet feeds and missing feeds whose entries never parse — different failure modes, different thresholds. Time-based rather than counted over recent attempts, so it does not depend on runs-per-day. Scoped to `RSS_FEEDS` so a removed feed's row cannot alert forever, and skips feeds with no successful fetch on record (no baseline). **Image:** `IMAGE_GENERATION_PROBABILITY` 1.0 → 0.85 for cadence variety. Gates images the bot *generates* — the Mentor/Strategist post image and the Curator fallback card image — on both paths (Curator is the morning mode; gating only the afternoon halved the intended rate). It deliberately does not strip an article's own OG thumbnail: that is the publisher's image and part of a normal link card. **Half two, deferred:** the magnitude-blind −12 topic-diversity penalty that buries a flagship story when we posted on its topic recently. A "landmark" gate to waive it went through ten Codex review rounds without converging — first as launch-language parsing (leaked on word order, punctuation, decimal versions, mid-word stems, field boundaries), then as publisher-consensus counting (blind to headline wording, then inflated by loose name matching, then split by aliases, then by same-org domains). Split out to its own PR rather than hold this release: see the `landmark-consensus-gate` branch. The feed work above already addresses the original miss from the coverage side.
- 2026-09-04: **v4.25.1 — phantom writes to post-dependent state.** `persistence_stage` wrote three cooldowns unconditionally (`recent_topics`, `recent_mode_topics`, `pioneer_recent`) because `main()` calls it regardless of outcome and `AutomationPayload` dropped the `sent_uris` `BroadcastPayload` already carried. A run that delivered nothing therefore suppressed content that never ran — a false −12 topic penalty, a skipped Mentor topic, and a Pioneer entry burning its multi-week cooldown unposted (from a block commented *"only when a pioneer post actually fired"*). Separately the Curator recorded `news_items[0]`'s category even when the model wrote about a different item via the `chosen_link` contract (#51) — the link card was realigned, the topic memory was not. Both fixed in #110: `delivered = bool(bsky_sent_uris or mastodon_sent_ids)` gates every post-dependent write, and the posted category is resolved once in `broadcasting_stage` alongside the link-card realignment so the two consumers of the choice cannot drift again. No migration needed (both stores self-heal). **Process note:** the approach was reviewed by Codex *before* implementation (#110 began as a plan-only draft) — it passed review first time, against eleven rounds for the abandoned landmark gate built the other way round.
- 2026-09-09: **v4.26.0 — Mastodon-only discovery tags.** Hashtags help posts spread on Mastodon and do nothing on Bluesky, because only one of those platforms uses followed tags as a discovery mechanism. So 1–2 tags are appended to the Mastodon root post only, at broadcast time, and the Bluesky copy is untouched. Root post only: it is what gets boosted, and tagging every post in a thread spams the tag timeline with one item.

  **Rejected first: a fixed per-category tag map.** It was built, then thrown away — it would stamp the same two tags on every Mentor post forever (a bot tell in the profile view) and put posts in tag timelines they do not belong in. The repo already held that position: `_extract_style_fingerprints` tracks `repeated_hashtags` and tells the model to vary its selection. Tags are instead named per-post by a model that reads the finished text.

  **Four gates stand between a suggestion and the feed.** A lexical gate rejecting `BANNED_HYPE_WORDS` / `BANNED_TEASER_PATTERNS` (normalised to bare alphanumerics and matched by containment, so `#GameChanging` and `#RevolutionaryAI` are caught) plus the mood tags in `MASTODON_TAGS_EXCLUDED`; a semantic review by a **different** model (`gemini-3.7-flash` proposes, `gemini-3.5-flash` reviews, and **no distinct reviewer means no tags**); a strict verdict parser requiring a complete decision set (real ints, in range, no duplicates, full coverage) or the whole response is discarded; and the shared `MAX_HASHTAGS_PER_POST` ceiling applied to the post *total* rather than per source, so a Mastodon post can never carry more hashtags than the same post on Bluesky is allowed.

  **Cannot fail or delay a run.** Tagging happens inside the Mastodon coroutine, so both broadcasts start together and only Mastodon pays for its own tags; one attempt per call inside a shared 20s budget; every failure path — model error, unparseable verdict, nothing surviving either gate, the deadline expiring, no Mastodon token — ships the post untagged. `BroadcastResult.delivered_texts` carries what actually went on the wire, so a metrics row cannot describe a post that was never sent.

  **The process is the story.** The feature was enabled, reverted fifteen minutes later, and re-enabled two hours after that. Both holes that forced the revert were found by Codex review that landed ~90 seconds *after* each merge and was not read in time. What changed the outcome was not more care in the abstract but a specific discipline: measure **rejection**, not agreement. Ten posts the model tagged sensibly said nothing about what it does with a bad tag. See §3 for what the probe still cannot prove.

- 2026-09-09: **Freeze audit, #121–#131.** A whole-system audit against the freeze tag `audit-freeze-2026-09-09` (v4.26.0). Two reviewers, Claude and then Codex, got the same fixed scope, and every finding was cross-examined with a trace before any code was written. Ten fixes merged: the Curator no longer marks every candidate as seen (#121); a failed state read no longer erases the seen state (#124) or `replied_to` (#130), and skips the mention pass so nobody gets answered twice; a 3xx is no longer reported as a stored write (#122); a bad og:image no longer discards the headline (#123); an idempotency key stops a Mastodon timeout retry from double-posting (#125); each mention reply is recorded as it lands (#126); state is persisted before the best-effort stages (#128); settings knobs nothing read were removed (#127); and four small rows were batched, including the mypy config moving into `pyproject.toml` (#129). Six confirmed findings were left for later and filed in §2 (#131). Five were refuted under cross-examination and are recorded in the audit ledger so they are not re-filed.
- 2026-09-10: **Audit leftovers, #132–#140.** Mastodon thread parts are numbered "1/2", "2/2", because Mastodon lists a self-thread newest-first (#132). Curator posts carry their source link in the Mastodon text (#133): the audit had rated this medium, and the live feed showed 4 of the last 5 Curator posts reaching Mastodon with no source. The proactive scan and the approval share one concurrency group, closing a write race before Phase 4b is activated (#134). Cleanups: an unused `handle_interactions` parameter (#135), `scripts/` in the mypy gate (#136), one image compressor for every path (#137), the publisher thumbnail validated so the Curator's fallback image can run (#138), the `src.utils` re-export shim retired (#139), and three dead items removed, including the `retry_with_backoff` decorator that #85 had kept (#140). Verified in production the same day, from the state Gist's revision history: a Curator run now adds one seen link instead of five (#121), and state is written six seconds after the post, before the metrics stages (#128). #132 and #133 wait on the next Curator run for their live check.
- 2026-09-11: **v4.27.0 — Mastodon parity and the freeze-audit fixes.** Release of #121–#148, the first cut with `docs/RELEASING.md` (#149). Since the two entries above came the repo-quality pass (#142–#147): required CI on `main`, `check_untyped_defs`, mention replies fitted to a whole sentence, feeds 33 → 28 with Hacker News on its own feed, and a mutation run whose gaps in the posting, retry and state code are now pinned. Then #148 stopped a stray local `.bak` from making an empty state look trusted. Live-verified on the 2026-09-11 09:00 CEST run: the Mastodon source link and thread numbering, the official HN feed, and a clean run on the real entry point. Test-covered only: the reply fitting (no mentions yet), the `.bak` path (never reached on Actions), the Mastodon idempotency key, and the Phase 4b concurrency group.
- 2026-09-12: **v4.27.1 — Feed-health issues and a second mutation run.** Release of #151–#157. A dead feed opens a `feed-health` GitHub issue after the run that notices it, and closes it once every feed is healthy (#153): its first two runs logged `0 flagged, action=nothing`. `pip-audit` replaces the Snyk check (#151). A second mutation run covered `net_safety.py`, `news.py` and `agents.py`: 213 survivors, 156 killed by new tests, the rest equivalent and listed in each test file (#155, #156). Small fixes: whole-link source-link match and the dead `hnrss.org` tier (#154), a 75-second test sleep (#152), the Mastodon bio copy (#157). 728 → 861 tests, coverage 92% → 95%. Nothing in the feed changed.
- 2026-10-08: **v4.28.0 — The Curator picks better news.** Release of #159–#178. The topic-diversity signal had inverted: `recent_topics` only ever recorded a non-"General" topic, and "General" is the label for an item matching no topic keyword — by far the commonest one — so the window almost never advanced and whatever landed in it stayed for months, permanently penalising four of the five on-brand AI categories at a flat -12.0, more than the entire source-tier spread. The penalty is now a cooldown that decays with recency, and "General" is recorded like any other topic (#168), which also unstuck the monthly `MOMENTUM_PRODUCTS` refresh: it had failed on both of its runs with exit 127, because it installed `requirements.txt` and then validated with `ruff` and `pytest`, which live in `requirements-dev.txt`, so the +4.0 flagship-launch bonus never fired on "Gemini 4 Argon". The shortlist is now mixed by source rather than top-5-by-score, with a floor and a cap for research sources and a best-effort floor of primary ones (#173) — floors never fabricate a candidate and never promote a negative-scoring one. Time decay was 0.5/hour over 48 hours, 24 points on age alone against a tier spread of 7; it is now 0.25/hour and bounded, and age is clamped at zero (#173). Keywords match as whole words instead of substrings (#172): "app", worth +5.0, had been firing on "mapping", "approach" and "apparently", and the loose rule took ten times more points off arXiv than off everything else. Voice: no em-dashes in posts (#159, #161), and the flat corporate-LLM register is banned alongside carnival hype (#171). Mastodon's later thread parts open with their position marker, since Mastodon lists a self-thread newest-first (#160). Feed health exempts Microsoft Research, FB AI research and Raschka from the stale signal and drops Stability (#165, #167). `urllib3` to 2.8.0 for PYSEC-2026-4175/4176/4177 (#170). Every Curator run now logs the five items it offered the model (#162) and what the old keyword rule would have matched (#172) — that second line is what phase 2 is gated on. 861 → 980 tests. Live-verified on the 07:00 UTC runs of 10-07 and 10-08: both beat all three baselines from the 21 runs of 2026-09-13 to 10-04. **`RELEASING.md` §4 closed 2026-10-10**, all three boxes checked against the live evidence rather than from memory: `main`'s CI is green on the release commit `48ea597`, `gh release list` shows v4.28.0 as Latest, and the 2026-10-10 07:00 UTC run (`38032875037`) logs `--- AskFred Engine v4.28.0 ---` in its `run_started` line, which is the proof that production runs the release. It had stayed open for two days because nobody read a post-release run.
- 2026-10-11: **v4.29.0 — A rung that is not Gemini.** Release of #180–#184. `GEMINI_MODEL_PRIORITY` was four models deep, but all four sat on one key and one account, so a revoked key, a quota decision or a surprise deprecation took the whole chain down at once and the run was simply missed. One Anthropic model, `claude-haiku-5-5`, now sits below those four (#180), armed only when the optional `ANTHROPIC_API_KEY` secret is set: unset, the chain behaves exactly as before and a missing key never becomes a failed run. The model was measured, not assumed. Five candidates ran against the real Curator prompt on 2026-10-10, 8 samples each, scored by the repo's own validators: Haiku produced valid in-bounds output 7 of 8 and was the fastest at 1.6s mean, while `gpt-6-luna` ignored the JSON output contract in 3 of 8 and was rejected on that alone. It sits **last** deliberately: two rounds of blind voice picks the same day did not show a stable preference between Haiku and the Gemini line (round 1 favoured Haiku 3/4, round 2 reversed), so this is insurance, not a second opinion. The fallback is appended *after* `filter_available_models`, never passed into it, because that call asks Gemini which models it serves, so a `claude-*` entry would be pruned at startup and gone on the day it was needed. No validator bypass (AGENTS.md §2): fallback output goes through the same JSON parse, `_validate_thread_shape`, `validate_summary` and `_apply_voice_trim`, and a test asserts that prose instead of JSON yields no post. Text only, since Anthropic generates no images, so a fallback run posts without a generated visual, which is already a supported outcome. Because this path never runs in normal operation, `scripts/probe_fallback.py` and `fallback-probe.yml` simulate a total Gemini outage and apply the production validators to the result. Docs: the wiki debt closed, with the lesson that a carried-forward debt list was two releases stale (#181), `RELEASING.md` §4 closed for v4.28.0 and the section re-armed so the post-release check is scheduled before the laptop closes (#182, #183), and the provider-agnostic BHAG written down as `PLAN_provider_agnostic.md` (#184). 998 tests, ruff and mypy clean. Nothing in the feed changed. **Live-verified** on the 2026-10-11 07:00 UTC run (`38119884058`), which ran this release's code under the previous version string: `fallback_provider_armed` logged `fallback_models=['claude-haiku-5-5']` and `chain_length=5`, `gemini-3.7-flash` wrote the post as expected, the run had no WARNING or ERROR line, and the post is live on both platforms (Bluesky 07:01:37Z, Mastodon 07:01:40Z). **Probe-verified only, not live:** the Claude rung itself. No daily run has needed it, which is the point. Its proof is the probe workflow, run `38064483957`, 3 of 3 publishable posts after walking all four Gemini models. **Superseded 2026-10-12:** the Anthropic rung was promoted to primary for a trial, so the "sits last deliberately" reasoning above describes v4.29.0 and is no longer the live configuration. See the open trial in the priority order. **`RELEASING.md` §4 closed 2026-10-12:** the banner box is satisfied by the 2026-10-11 **14:30 UTC** run (`38147420984`), which logs `--- AskFred Engine v4.29.0 ---`. That was the same day's Mentor run rather than the next morning's, because the release merged at ~09:40 UTC; CI-green on `8efe49b` and "Latest" were both checked at cut time. Confirmed still holding on the 2026-10-12 07:00 UTC run (`38215347619`): v4.29.0 banner, `fallback_provider_armed` with `chain_length: 5`, `gemini-3.7-flash` wrote the post, and not one WARNING or ERROR line in the run.
- 2026-10-14: **v4.30.0 — A guard that never fired.** Release of #186-#194. An external security scan was run against `c00cc02` on 2026-10-13 and returned ten findings on current code; five PRs closed the four that mattered and reported honestly on the rest. The headline was not in the scan's wording: it reported an IDNA edge case in the DNS-rebinding pin, and the real defect was that **the pin had never fired at all**. `_resolver_pinned_to_ips` compared `str(host).lower()` against the parsed hostname, but httpcore hands `socket.getaddrinfo` a BYTES host, so `str(b"example.com")` rendered as `"b'example.com'"`, never matched, and the guard took its passthrough branch on every request since the day it was written. Measured against the locked httpx 0.28.1 / httpcore 1.0.9 with a resolver rebinding to `169.254.169.254`: blocked for the str form, allowed for the bytes form (#192). It is now matched on a normalised key set, and the test drives a live httpx request through a spy rather than a hand-written fixture, because a fixture is what would drift again. The other three: any Bluesky user could type `>>>` in a mention and close the untrusted region of the reply prompt themselves, since `_sanitize_mention` left the reserved markers alone; the region now carries a per-call random tag the author cannot guess, and `>>>` is deliberately NOT stripped because this account talks to a Python-literate audience where it is a REPL prompt (#189). `scripts/refresh_momentum.py` ran its own httpx client with `follow_redirects=True` and none of the repo's public-address, DNS-pin, per-hop or body-size controls, which is the one job that reached the open network unguarded (#190). A feed link carrying an embedded newline reached a published Mastodon status intact, appending a mention and a hashtag the prose never made, after `validate_summary` had already passed it (#191). That last one took two passes: the first check was the ASCII class and Codex caught that U+2028, U+2029, U+0085 and U+00A0 all render as a break while sitting outside it, so the injection stayed open through any of them for as long as the fix claimed to be closed (#193). Smaller: CGNAT shared space and deprecated IPv6 site-local passed as public addresses, fixed with `is_global` AND the existing denies rather than `is_global` alone, which would have newly ALLOWED the NAT64 prefix; safe fetches gained a working-time deadline, corrected in #193 so a task queued behind the resolver lock is not charged for the wait; and four state loaders turned a transient Gist read failure into writable empty state, presenting the repo's committed copy as current and saving it back over real history (#192, #193). Deliberately not closed and said so in the PRs: the Curator prompt still has no untrusted-data boundary around RSS title and summary, and `workflow_dispatch` still lets a repository writer pick the branch. Separately, the scan's one `informational` row turned out to be the only finding a reader of the feed could see: #187 promoted `claude-sonnet-5-5` to primary, the Mastodon tag pass is handed that same active chain but was only ever given the Gemini key, so `_sync_generate` dispatched to `generate_anthropic(None, ...)`, which raises, and `generate_mastodon_tags` swallowed it by design and shipped untagged. Every Mastodon post from 2026-10-12 14:33 UTC onward carried no discovery tags; the last tagged post was 07:04 that morning, two hours before #187 merged. The key now reaches both tag calls, and tagging selects from a declared economy list instead of the head of the chain, because the chain is ordered by who should write a post and that is not the question "who should name two hashtags" (#194). A run without the `ANTHROPIC_API_KEY` selects exactly as before. 998 → 1130 tests, ruff and mypy clean. **Live-verified** on the 2026-10-14 14:30 UTC run (`38581053907`), the first scheduled run to execute this code: it ran under the previous version string, as v4.29.0's did. The tag regression is closed on the live feed, which is the only item here a reader could see: the Mastodon post at 14:35 UTC carries `writing, persuasion` after five consecutive untagged posts, and `mastodon_tags_generated` names `model: claude-haiku-5-5`, `reviewer: gemini-3.7-flash` — both halves of #194 at once, the economy rung doing the proposing rather than Sonnet, and a cross-provider pair rather than two models of one family. `model_used` shows `claude-sonnet-5-5` wrote the post, so the trial is still running. The run logged no WARNING and no ERROR line at all: `fetch_deadline_exceeded`, `url_rejected_unsafe_chars`, `mastodon_source_link_rejected`, `mastodon_tags_failed` and every `*_read_untrusted` and `*_gist_malformed` event were absent, which is what a healthy run of this release looks like — the new guards are silent by design and only speak when they refuse something. Both platforms delivered at 14:35 UTC. **Test-covered only, not live-verified:** everything a daily run cannot exercise, which is most of the security work. Nothing in that run resolved an IDNA hostname, met a slow-drip server, hit a CGNAT address, received a hostile mention or read a corrupt Gist payload, and a green run does not imply any of it. The DNS-pin fix in particular is proven only by the test that drives a live httpx request through a spy. **`RELEASING.md` §4 CLOSED retroactively 2026-10-21:** the 2026-10-14 14:30 UTC run still logged v4.29.0, correctly, and the next scheduled run (`38695846275`, 2026-10-15 07:00 UTC) logged `AskFred Engine v4.30.0`. The proof existed six days before anyone wrote it down — the run passed, nobody re-read this line, and the entry went on claiming the release was unproven. A §4 line is there to be closed, so leaving it open is indistinguishable from a release that never landed.

---

# Retired from AGENTS.md on 2026-11-16

The goal consequences and the eight review priorities `AGENTS.md` carried until the 2027 plan
replaced them with its six guardrails, verbatim. `.gemini/styleguide.md` mirrored them. The
lessons behind priorities 3, 4 and 8 live on in tests (`tests/test_logger.py`,
`tests/test_utils_state_io.py`) and in the build/test section of `AGENTS.md`.

- **Growth work is in scope only on those terms.** It may never loosen voice, source
  fidelity or the validators, and engagement never feeds back into generation.
- **No automatic replies to people.** The account's replies are Frederik's own (#273);
  any reply drafting stays behind a human approval.
- **A growth change is a declared experiment**, with its decision rule fixed before it
  starts, as #230 did. Engagement data is still too thin to decide on by itself.
- **Prefer changes with no recurring human cost.** An experiment nobody reads is worse than
  no experiment. Voice and correctness still matter in full.

## Review priorities — the things a generic reviewer misses

This section is mirrored, for the one reviewer that cannot read this file, in
`.gemini/styleguide.md` (Gemini Code Assist reads only its own `.gemini/` directory).
**This file is canonical; change the two in the same commit** — a divergent copy of a
review rule is worse than no copy, because each one then looks authoritative.
`tests/test_review_rule_mirror.py` fails if the two stop listing the same priorities in
the same order. It compares titles only: it cannot see a rule sharpened here while the
mirror keeps the old wording, so the discipline above is still yours to keep.

1. **Voice is a brand decision, not a metric decision.** Content/prompt changes must
   preserve the voice rules: no hype words, no reader-bait questions, no broken-promise
   teasers ("more soon", "stay tuned", 🧵), no source-summary openers ("A new paper…",
   "Researchers found…", "Sobering read."), first-person presence by default, and the two
   registers (strategic-advisory vs casual-narrative) defined in `STYLE_GUIDELINES`
   (`src/config.py`). Flag any change that loosens these, even if it "reads fine".

2. **No hardcoded fallback content that bypasses voice/validation.** The catastrophic
   v4.18 bug shipped a hardcoded `"Notes on {topic} — more soon."` placeholder to
   production for weeks. Rule: **missing a run beats shipping garbage.** On generation
   failure the right behaviour is to return empty and skip the broadcast — never emit
   content that bypasses `_apply_voice_trim` / `validate_summary`. Flag any new fallback
   that produces postable text without passing the validators.

3. **Diagnostic discipline: capture the message, not just the type.** Every `except` that
   logs must include `error_msg=str(e)[:200]` (or equivalent), not `error_type` alone.
   Several multi-day debugging delays (Step 2 KeyError, Imagen 3 deprecation, the
   bluesky_session revocation loop, the gemini-2.5-pro AttributeError) were caused by
   logging the type without the message. Flag any new catch that logs the type alone.

4. **Fail loud on critical state, fail safe on the rest.** State-persistence failures
   (Gist writes) must log at ERROR, not WARN — silent degradation is worse than noise.
   But best-effort work (proactive scan, metrics refresh, a single feed fetch) should
   catch, log, and continue rather than crash the run. Flag the wrong choice in either
   direction.

5. **Phase 4b kill-switch separation is load-bearing.** The proactive-reply pipeline
   (`src/proactive.py`, `proactive_scan.yml`, `approve_pending_reply.yml`,
   `pending_replies.json`) must stay isolated from the daily Curator/Mentor path: **no
   imports from `main.py` into `src/proactive.py`**, no shared state file, no code path
   where disabling Phase 4b breaks the daily post. Flag any wiring that tangles them — the
   fix is to move the shared piece into a shared module under `src/` (state I/O lives in
   `src/state_store.py`), not to cross the boundary.

6. **Outward actions stay human-gated.** Proactive replies never post unattended — the
   scan only *stages* drafts; a human approves via manual `workflow_dispatch`. The reply
   generator must be able to return `None`/SKIP and must validate voice + ground claims
   (no fabricated CVE numbers, versions, stats). Flag any change that would auto-post a
   reply or accept an unverifiable specific.

7. **Two-platform symmetry, no per-platform divergence of intent.** Same content to
   Bluesky and Mastodon. A platform's *mechanics* may differ — a length trim, embed
   shape (the Curator's source rides as a link card on Bluesky and as a URL in the
   Mastodon text, `ensure_mastodon_source_link`), Mastodon-only discovery hashtags
   (`apply_mastodon_tags`, added because
   Mastodon has no algorithmic feed and a followed tag is its discovery mechanism),
   or Mastodon-only thread-position markers (`number_mastodon_thread`, "1/2", "2/2",
   because Mastodon lists a self-thread newest-first; placement and reasoning in its
   docstring).
   Its *intent* may not: no different take, link, framing, or one-platform voice rule,
   and generation stays platform-neutral — divergence lives in the broadcaster, never
   in the prompt. Partial delivery must be handled cleanly (`*_partial_delivery`),
   never re-send already-posted thread parts.

   **"Mechanics" is not an exemption from editorial scrutiny.** Anything appended
   after `validate_summary` bypasses the voice validators by construction, so the
   bar it must clear is stated here instead: a discovery tag describes the subject
   the post already has. It may not introduce a claim, an endorsement, a product
   affiliation, or a framing the prose does not carry, and it spends the shared
   `MAX_HASHTAGS_PER_POST` ceiling rather than adding a second allowance on top of
   it — a Mastodon post must never carry more hashtags than the same post on
   Bluesky is allowed to. A thread-position marker carries no content at all: it
   states a part's place in a thread that is already complete when it is posted,
   which is why it is not the teaser §1 bans (🧵 and "thread incoming" promise
   parts that do not exist yet). Flag any appended-after-validation content that cannot
   meet that bar, and any new per-platform mechanic that widens what the reader
   sees rather than adapting how they find it.
8. **Tests and lint are the floor.** `ruff` clean and `pytest` green are required. New
   behaviour — especially defensive and failure paths — needs tests. The strongest
   reviews here have caught missing-edge-case handling (e.g. a required field that wasn't
   validated, letting a bad path silently fall through). That's the bar.

---

# Moved from BACKLOG.md on 2026-11-16

Everything `BACKLOG.md` held on 2026-11-16 except the current operating goal, verbatim.
History, not current intent: [`PLAN_2027.md`](PLAN_2027.md) is the direction now.
Release changelog entries are appended at the end of this file.

# Backlog

Living list of pending work and parked ideas. Bot is shipping at **v4.32.0** (2026-10-29). Release notes for every version live on the [GitHub releases page](https://github.com/askfredbv/bluesky-bot/releases) — this file does not duplicate them.

> **Before working on this project, read [`RETRO_2026-05-08.md`](RETRO_2026-05-08.md).** Six weeks of infrastructure landed on top of a hardcoded fallback that was shipping placeholder posts to production the whole time. The retro names the pattern (metrics-as-substitute-for-reading) and the corrective (open the live feed first). Don't repeat it.
>
> **It has been repeated twice since.** The 2026-10-12 cold read (2 of 20 posts clearing the bar) and the 2026-10-19 image-prompt finding (six months of captioned images, found by opening three files) are the same pattern. Both were found by looking at output and could not have been found any other way. The corrective has been written down three times and automated zero times — see corrective 3 in the 2026-10-19 finding, which is the attempt to fix that.

---

## Priority order

Updated 2026-10-29. Open: items 4 and 6, plus the §3 observational items. Closed
items, findings and older changelog entries moved verbatim to [`BACKLOG_ARCHIVE.md`](BACKLOG_ARCHIVE.md).

*Anything recorded here that is meant to be built gets a GitHub issue, not a bullet.
A bullet has no state and nothing closes it — which is how the corrective in
`RETRO_2026-05-08` sat unautomated through three occurrences of the same bug.*

4. **De-bias phase 2 — bound the keyword magnitudes.** `PRODUCT` (+5) and `GROUNDBREAKING`
(+7) can total +12 against a tier spread of 7 (3.0 → 10.0), so text signals outvote
provenance. **Deliberately gated on a week of item 1's
`keyword_substring_only_matches` data** — phase 2 is re-tuning magic numbers by hand,
which is what the abandoned landmark gate (§3) teaches against doing without data. Tracked in #264.

<!-- original numbering kept: closed items 1-3, 5 and 7 are in BACKLOG_ARCHIVE.md -->

6. **Explicit `--mode`.** `main.py` picks the mode from `current_hour < 11`, so a dispatch
delayed past 11:00 UTC would silently turn a Curator run into a Mentor run. Never
observed (44 of 44 runs mapped correctly, 22× 07:00→curator, 22× 14:30→mentor) and it
needs a four-hour delay, so this is cheap insurance, not a live defect. The workflow
already has a `force_mode` input; the cron dispatches just do not pass it. Tracked in #265.

<!-- original numbering kept: closed items 1-3, 5 and 7 are in BACKLOG_ARCHIVE.md -->

8. **Observational items** — wait for more runs, then decide (see §3)
9. **The plan** — `PLAN_engagement.md` covers everything else (see §4). Phase 2 and 3 stay
data-gated. Phase 4b is code-complete and **parked by decision**, not merely dormant
(see §1).

---

### Previous goal (2026-10-06 to 2026-11-16)

> **SUPERSEDED 2026-11-16.** The goal was: run reliably, cost no recurring human time,
> never embarrass its author. Growth was deprioritised. The record below is history, not
> current intent.
>
> **Why.** Growth here needs replies, and replies need Phase 4b (§2.1), which is
> human-gated by design. Frederik declined to staff that approval queue, so the bot stays a
> pure broadcaster. Measured that day: Bluesky 26 → 78 followers over five months and 392
> posts; Phase 4b has run once ever (2026-05-21), one draft, rejected; 68 posts in 30 days
> drew 42 interactions, 41 of them zero — too little signal to steer by.
>
> **To reopen:** staff the Phase 4b queue and start at §2.1. Nothing is deleted.
>
> **One exception, 2026-10-26 to 2026-11-24, Frederik's decision.** The afternoon post
> moved from 16:30 to 19:00 Brussels for four weeks (#229) to test whether a US-daytime
> slot raises follower inflow. It was prompted by Shreyas's BluBot: its follower rate
> doubled after its 2026-10-05 schedule change, while at the same weekly volume (14 posts)
> ours stayed flat. The test is allowed under the goal above because it costs nothing
> recurring: same two posts a day, no new runs, no model spend, no code path, and one
> readout command. Pass/fail rule, fixed before the test started: 30 or more new followers
> in 28 days, otherwise revert (#230). This was one test, not a change to that goal.

The Option 1 history (2026-05-08 to 2026-10-06) is in [`BACKLOG_ARCHIVE.md`](BACKLOG_ARCHIVE.md).

---

## §2 — Closed issues

Nothing here is open. The summary of what was resolved is in [`BACKLOG_ARCHIVE.md`](BACKLOG_ARCHIVE.md).

---

## §3 — Observational (wait for data)

- **Cheap-LLM scoring pass — the half of this that is still open.** Most of what this entry described shipped on 2026-10-06: the magnitude-blind −12 topic penalty is now a recency-decayed cooldown below the tier spread, the Curator records the topic it actually posted, time decay is bounded, keyword matching is word-anchored, and the shortlist is source-mixed rather than `ranked[:limit]`. The trigger ("launches still being missed after v4.25.0's feeds have had a few weeks") fired on Gemini 4 Argon, 2026-09-30, and that is what prompted the work.

  **What is left is the instrument question**, and it is parked pending data. A hand-weighted linear sum on an uncalibrated scale is arguably the wrong tool for "which story matters most today": keyword density tracks genre, not importance, so a terse tier-10 launch ("Argon is live.") still loses to a mediocre preprint that happens to say "benchmark". Measured 2026-10-06: 6.50 against 14.75.

  **Do not rebuild an exemption gate.** Two attempts, ~11 review rounds, neither converged: (1) detect "this is a launch" from the headline with a regex — leaked on word order, punctuation, decimal versions, mid-word stems, title/description bleed, short names ("o3" inside "o365"); (2) count distinct publishers covering the same flagship — leaked on headline variance, alias splitting ("GPT-5" vs "GPT 5"), and same-org domains. Both infer importance from text, which is unbounded. A second opinion (Gemini, 2026-09-04) agreed independently, and also shot down moving diversity to a selection-time score margin.

  **The direction, when it is worth doing:** a cheap-LLM pass over the top 15–20 candidates — classify topic, detect genuine launches, assign a 1–10 impact score. Fractions of a cent per run, and it deletes the regex surface rather than patching it. **Validate it in shadow mode first:** log its top 3 beside the heuristic's top 3 for two weeks and compare, wiring nothing to the posting path. Parked 2026-10-06 because the shadow run ends in a decision someone has to read, and that is a recurring human cost (`AGENTS.md`, operating goal).

  **Before any of that, read the data already being collected:** `keyword_substring_only_matches` (how much the old loose matching was paying out) and the de-bias phase 2 question in the priority list.

- **Mastodon discovery tags — three things the probe cannot prove (live 2026-09-09).** Tags ship on every Mastodon post. `Mastodon Tag Probe (diagnostic)` is the standing check; re-run it after any prompt or model change and read BOTH numbers, because retention alone cannot validate a reviewer.

  **1. The voice gate has never fired on real output.** `raw` and `sanitized` have been identical in every probe run — the model has never once proposed a hype word or mood tag — so `#Revolutionary` has only ever been rejected in a unit test. The gate is proven by test, not by traffic. Watch the logs for `mastodon_tags_rejected`: the first one is the gate earning its place.

  **2. Two model passes can still both be wrong.** Cross-model review removes the self-approval path; it does not make semantic errors impossible, and nothing available does. This is accepted residual risk, not an unfinished fix. The blast radius is one wrong tag on one Mastodon post, deletable, and the rollback is `MASTODON_TAGS_ENABLED = False`.

  **3. Tag quality is a brand judgement, and the output is not deterministic.** The same post produced `#OOP` on one run and `#ObjectOrientedProgramming` on another, `#AIObservability` then `#Observability`. Read a week of the live Mastodon feed rather than the probe. If tags read off-topic more than occasionally the fix is the prompt (`agents._MASTODON_TAG_PROMPT`), never a bigger keyword map — that is the same text-inference dead end the landmark gate died on twice.

  **Watch the logs too:** `mastodon_tags_invalid_verdict` means the reviewer stopped returning usable decision sets (a model regression, distinct from a genuine all-DROP), and `mastodon_tags_no_reviewer` means discovery pruned the chain to one model and tagging correctly switched itself off.
- **~~The Register main feed drift~~ — DECIDED 2026-10-06: BOTH FEEDS STAY. Do not re-propose removing them.** The v4.13 removal condition (drop `headlines.atom` if it surfaces content outside the AI/tech sweet spot) did fire — a live pool on 2026-10-06 carried "Only the finest Swedish Bork will do for Stockholm station", "Scientists find planet made on new matter recipe" and "BepiColombo sheds its ride" into the top 12. Frederik overrode it: The Register is on-topic, fast, and the writing is good, and a feed list without it would not be his. **The condition was wrong, not the feed.** Off-topic items reaching the shortlist is a *selection* problem, to be handled by scoring and `select_candidates`, not by cutting a source whose hit rate is high. If the noise ever becomes worth acting on, tune selection.
- **`CONSENSUS_SYNERGY_BONUS` retune.** Currently `1.5` per additional feed. Across 27 feeds, a viral story covered by 5+ sources gets `+6.0` on top of its base score — could start dominating every Curator run. Drop to `1.2` if the Curator starts repeatedly picking the same wire-story everyone covers over genuinely distinctive items.
- **`google-genai` 2.x migration.** Currently pinned at `1.75.0` and shipping fine — `gemini-3.5-flash` is producing sharp content. Latest is `2.2.0`, but 1.x is still receiving releases (`1.75.0` exists alongside `2.2.0`), no Dependabot alerts open against the package, and no 2.x capability is on the immediate roadmap. Migrating now is the exact "infrastructure-over-output" trap the 2026-05-08 retro named. Triggers to revisit: (a) a run fails with a 1.x-specific SDK bug (diagnostic surface will catch it), (b) Dependabot files a CVE, (c) Phase 4b or another planned feature needs a 2.x-only capability. Until one fires, the pin stays.
- **`config.py` split — trigger long since passed.** The `utils.py` half of this item is **done**: #81–#84 split it into `state_store` / `net_safety` / `retry` / `news`, and it is 196 lines now, not the 923 this item was written against. `config.py` went the other way — 525 lines then, **1007 now**. The remaining plan: constants stay, prompt text moves to `prompts.py`, curated data to `src/data/`. Mechanical, ~3h with tests. Not urgent, but stop citing a trigger that already fired.
- **Mentor estimation-topic over-saturation — revisit if it recurs.** A snapshot on 2026-05-21 showed 4 estimation-variant posts in 25, suggesting the seed "estimating your own time vs estimating someone else's" was over-firing. On re-check 2026-05-24, post-rewrite data showed 1 estimation post in 2 Mentor runs — within expected range for a 12-seed pool with 5-slot dedup (`main.py:553`). The earlier saturation likely came from the pre-2026-05-15 pool where broad anchors like "Career" pulled toward estimation under multiple seeds. **Revisit if Mentor shows >25% estimation rate over a 2-week window.** Fix options when triggered: widen dedup window from 5 to 8, or split the estimation seed into two narrower seeds, or drop it temporarily. Don't act prophylactically — let the validators run.
- **Audit script Mastodon path.** `scripts/audit_watchlist.py` returns opaque HTML errors when the Mastodon side fails. **2026-05-05**: added a `account_verify_credentials` preflight that runs once before iterating candidates and surfaces a clear message ("token belongs to @user" on success; "MASTODON_API_BASE_URL is wrong / token under-scoped" on failure with the curl command to verify). Root-cause fix is still in `.env` — the user has `MASTODON_API_BASE_URL=https://mastodon.social/@askfred` (a profile URL) where `https://mastodon.social` (the API base) is needed. Bot's posting still works in Actions because the GitHub secret has the right value; only local audit runs are affected. Revisit when adding new Mastodon-only candidates would benefit from automated scoring.
- **Voice formatting A/B — Track C is moot under the current goal.** Observation 2026-04-27: the feed feels flat, so maybe occasional emojis or a topical hashtag would lift engagement. Track A (instrumentation) and Track B (image reliability) both shipped. **Track C never will in this form:** it was gated on "4+ weeks of engagement data" plus brand approval, and engagement data at this scale is noise (68 posts, 42 interactions, 41 of them zero), so it cannot decide anything. `AGENTS.md` now says not to tune on it.

  What survives is the brand question, which never needed the data: **voice is a brand decision, not a metric decision.** If emojis or question hooks are ever wanted, it is Frederik's call on how the feed should read, made once and applied consistently — not an experiment. A reader returning to a feed that starts using emojis after 137 dry posts notices the inconsistency either way.

  **Not precedent:** v4.26.0 shipped Mastodon discovery tags outside this gate, on a *mechanism* argument (a followed tag is Mastodon's discovery engine, the tags sit at the broadcaster, generation is unchanged). That says nothing about emojis, question hooks, or hashtags on the Bluesky copy.

- **Two follow-ups from the 2026-10-20 finding (the afternoon pool, #208).** *Left open on purpose, recorded rather than fixed:* six of the original 19 Strategist
  topics are broad territory words of exactly the shape the v4.20 finding says produces soft
  output ("mental health and burnout prevention", "digital minimalism and focus", …). They
  have never run, so there is no evidence either way. Read the first weeks of Strategist
  posts and cut the ones that come out soft. *Also open:* `get_recent_posts` fetches
  `limit=10` — about five days — so when a topic comes round the model cannot see its own
  previous take, which is why the repeats are near-verbatim rather than merely similar.

These are judgement calls, not data questions. Engagement at this scale cannot settle any of them — decide by reading the feed.

---

## §4 — The plans

**`docs/REVIEW_blubot_2026-10-19.md`** (added 2026-10-19) — what to take from Shreyas's
BluBot after his 2026-10-17/18 batch (#184–#195). Splits **could** from **should**.
Short version: the should-list is two items — a two-phase pre-broadcast reservation
(we write the dedup entry only *after* delivery, so a crash mid-broadcast can repost)
and feed backoff with automatic recovery on top of the health data we already collect.
Everything else is could-with-a-trigger or rejected. **None of his twelve PRs touches
the binding constraint** (the 2026-10-12 cold read: 2 of 20, Mentor 0 of 10), so none of
it jumps the priority order above.

**`docs/PLAN_provider_agnostic.md`** (added 2026-10-10) — the BHAG: choose which AI
platform writes the bot, plus a failover, and have it report what that choice costs you.
**Planning only; nothing built, nothing queued**, and deliberately *not* ahead of item 4
in the priority order above. Stage 0 (native structured output for the Curator contract)
is the one piece worth doing on its own merits regardless of the rest. Grew out of the
single Anthropic fallback shipped in #180.

**`docs/PLAN_engagement.md`** stays parked: it predates the 2026-11-16 goal (§1), which does not reopen it. Its phase table is in
[`BACKLOG_ARCHIVE.md`](BACKLOG_ARCHIVE.md).


---

## Rejected

- **Threads (Meta) as a broadcast target.** Rejected multiple times. Don't resurrect.

---

## Changelog

- Entries before v4.31.0 are in [`BACKLOG_ARCHIVE.md`](BACKLOG_ARCHIVE.md).
- 2026-10-20: **v4.31.0 — The images stopped talking.** Release of #197–#206. The headline is a bug that shipped on 2026-04-18 in v4.11.0 and ran **six months**: `build_visual_prompt` handed the no-text/no-people constraint to the model that *writes* the image prompt and never to the model that *draws*, so the constraint was advice to the wrong reader. Post images carried rendered captions the whole time — `UNIT 1` and `COUNTERWEIGHT` on 10-17, `C:\WINDOWS\SYSTEM\VIEW` and `USER: ADNIN > LDAD` on 10-18 — on an account whose images are a brand surface. Nothing in the toolchain was ever going to find it: ruff, mypy, pytest, CodeQL and a paid external security scan were all clean throughout, correctly, because it is neither a security bug nor a type error. **What found it was opening three images.** The constraint now reaches the image model, and the prompt text moved to `FALLBACK_VISUAL_PROMPT` / `VISUAL_PROMPT_CONSTRAINTS` in `src/config.py` so a probe cannot test a drifting copy of it (#199). The rest of the release is the answer to the question that followed — why a scan five days earlier had not prevented this — and the answer is that review effort was aimed at `.py` while the defects were not. Three correctives: `workflow-lint.yml` runs zizmor at `--min-confidence high`, chosen because all 19 current findings are Low and the real P1 (a `${{ inputs.topics }}` template injection this repo wrote itself, in a step holding `GEMINI_API_KEY` and both Cloudflare secrets) is High, so the gate separates signal from noise exactly while leaving every audit switched on; `tests/test_repo_hygiene.py` fails if any state file or sibling is ever tracked, after a test run wrote `seen_articles.json.bak` into a commit and `.gitignore` covered only the bare name — a committed `.bak` is restored on a fresh runner by `_load_json_with_repair_strict`, marked TRUSTED, and overwrites the real Gist (#205); and `image-audit.yml` opens a monthly issue whose body **is** the pictures, with no score and no dashboard, because a number would have read green for all six months (#206). Also in: the broadcast is now reserved in remote state *before* it goes out and settled after, closing a latent repost window where a run that posted and then died would re-select the same story (#198); and the settlement read learned to tell "the claim is absent" from "I could not read the state", which the first version could not and which would have made the guard report the very story it exists to protect (#200). Plus a read of Shreyas's BluBot with a Cloudflare Workers AI image probe, tiered into should/could/rejected rather than a wish list (#197), and the finding itself written down (#202). 1130 → 1326 tests, ruff and mypy clean. **Live-verified**, and unusually all of it within 24 hours of the cut: the image fix on the 2026-10-19 14:30 UTC run at `4d989a3` (a clean balance-scale illustration, no text anywhere) and again on 2026-10-20 14:32 (a scale weighing a rolled document against a boulder, against a post about advisers and owners — no text, no people, no hands); the reservation on the 2026-10-20 07:00 UTC run (`39383701435`), which logged `broadcast_reserved` → `broadcast_settled`, zero ERROR and zero WARNING lines, and none of `broadcast_reservation_not_readable`, `broadcast_claim_release_failed` or `broadcast_release_not_readable`; the image audit by a manual dispatch on 2026-10-19 (`39300876246`) that produced issue #207 with 92 images, where the load-bearing assumption — that GitHub would render `cdn.bsky.app` URLs — was checked rather than assumed, since camo serves them (`200 image/webp 23,788 bytes 1024x1024`, byte-identical to the file opened locally); and `workflow-lint` green on main's own pushes at 17:19 and 18:14 UTC. **Test-covered only:** the two new guards have never fired in anger, which is the point of them — no state file has been committed since `test_repo_hygiene.py` landed, and no High-confidence workflow finding has occurred since the gate went in, so both are proven against reproductions of the original bugs rather than by a live catch. The Cloudflare image probe is a manual workflow the daily path never touches and this release's green runs say nothing about it. The image audit's own defences — the malformed-entry guard, the 60,000-character trim, the string-URL checks — are covered by tests only; the one real dispatch exercised none of them. **Known limit, recorded not closed:** a generated image delivered only to Mastodon (a failed Bluesky blob upload while Mastodon's independent upload succeeds) is outside the audit sheet; it is a sampling gap rather than a blind spot, since the same prompt produces both, and it reopens if a defect is ever found on Mastodon the sheet had missed. **`RELEASING.md` §4 CLOSED 2026-10-21:** the first scheduled run after the merge (`39558964006`, 07:00 UTC) logged `AskFred Engine v4.31.0`. The release is proven end to end. That same run is also the trial's first fallthrough and worth recording here, because a banner check that only reads the banner would have called it clean: `claude-sonnet-5-5` returned 309 then 305 characters against the 300-character limit, failed `validate_summary` on both attempts, and `claude-haiku-5-5` wrote the post that shipped — 17 of the first 18 trial runs were Sonnet, this was the exception, and the failure mode is length compliance rather than availability. Six WARNING lines, no ERROR: the two generation failures, their two `post_length_exceeded` partners, and a `dns_validated_request_blocked` / `feed_fetch_blocked` pair that cost the run the Microsoft Research feed to strict DNS containment (#212). Note for the next release: "no WARNING lines" was asserted about this run before the counts were read, from a grep for a lowercase `level` value that `record.levelname` emits in uppercase — a pattern that cannot match returns zero and reads as health.
- 2026-10-29: **v4.32.0 — The afternoon sounds like Frederik.** Release of #208–#237. The afternoon was hardwired to Mentor, so the Strategist's topics had almost never reached a reader, and 37 of 50 afternoon posts between 2026-09-01 and 10-20 came from a pool of twelve topics. It now alternates Mentor and Strategist by date parity, and the afternoon may now talk about AI, which it never had (#208). The Mentor pool was then rebuilt from Frederik's own articles on frederikvanhecke.com and askfred.be: 21 seeds about working life, change, procurement and adoption, picked by him from a drafted 25, with developer-only topics kept out by a test (#231). The Sonnet trial closed as KEEP on craft grounds (#228), the docs stopped saying Gemini writes (#227), and the afternoon slot moved to 19:00 Brussels for a four-week test that runs to 2026-11-24 (#229, readout in #230). Mention replies now walk the same Sonnet-first chain as the posts, stay in the thread they were made in, and are picked by age (48 hours) instead of by an "unread" flag that flipped whenever the app was opened (#236). Fixes: the DNS pin no longer refuses a resolver's rotated answer, which had been silently dropping The Register and Microsoft Research on some mornings (#212, #216); a corrupt Gist no longer blocks settling a broadcast claim that only the Gist holds (#201, #218); Pillow 13 and certifi 2026.10.19 close nine advisories, one of which needed the Pillow ceiling raised before a fix was even reachable (#214). Internals: `pip-audit` runs daily and a red run opens one self-closing issue (#215, #217), both audit jobs are bounded at ten minutes (#233), weekly grouped Dependabot bumps are back with a lockfile fix-up workflow (#234; #235 was the first and passed untouched), the workflows were swept for the artipacked class (#219), the Gemini reviewer got a repo style guide, with a test that keeps its rules in step with `AGENTS.md` (#220, #222, #224, #225), six small simplifications (#232), and the docs and wiki were caught up with all of the above (#237). 1326 → 1471 tests. **Live-verified** on the three scheduled runs since #236 merged, all on `9f0f998`: `40740977716` (2026-10-28 18:00 UTC, Strategist), `40839037163` (2026-10-29 08:00 UTC, Curator) and `40926629875` (2026-10-29 18:00 UTC, Mentor, a Pioneer post on RFC 1149). All three show `model_used: claude-sonnet-5-5`, Mastodon tags from `claude-haiku-5-5` reviewed by `gemini-3.7-flash`, a generated image, and every line at INFO, with no WARNING or ERROR. The mention pass ran on the new code each time (`interactions_check_started`), so the 48-hour selection is in production. The new Mentor pool (#231) is live too, though so far on one post: the RFC 1149 run went to Pioneer and the other afternoons were Strategist, so the only run to draw from `MENTOR_TOPICS` is `40555820543` (2026-10-27 18:00 UTC, on `2cab2c7`). It posted "Feature comparisons expire in a quarter. What you are really buying is a dependency.", which is the seed "choosing an AI vendor on who will still be there in five years", absent from the list before #231. That is read from the post, not from a log line: a Mentor run logs `topic` only on its image and failure paths. **Test-covered only:** no mention arrived in those windows, so a Sonnet-written reply, the thread-root fix and `mention_reply_chain_exhausted` have not been seen live yet; the DNS-pin and corrupt-Gist fixes are only exercised when a resolver rotates or the Gist is corrupt. **`RELEASING.md` §4 CLOSED 2026-10-30:** the next scheduled run, `41023519962` (2026-10-30 08:00 UTC, Curator, on `5a68e9c`), logged `AskFred Engine v4.32.0`. Sonnet wrote the post and both platforms delivered: `broadcast_settled` says `delivered: true`, which alone only proves one platform did, and the log has no WARNING line at all, so no `bluesky_partial_delivery` or `mastodon_partial_delivery`, one of which a failed platform logs. Haiku proposed the tags with Gemini reviewing. One ERROR line: `metadata_extraction_failed`, a 403 from openai.com on the top candidate's OpenGraph scrape. That cost nothing, because the model wrote about The Register item and the link card was rebuilt for it (`curator_link_realigned`). No mention arrived, so the reply path is still unseen live.
- 2026-11-20: **v4.33.0 — True to the source.** Release of #240–#294. The headline is the first of the six guardrails, now in code: a post written from a news item may claim only what that item says. On 2026-11-05 a Curator post turned Krebs's hedged lede into flat facts, every voice validator passed it, and Frederik removed it by hand. Since #248 a second model, from the other provider when one is configured, checks each such post against the same title and summary the writer saw; a rejected draft is written again, and a run where nothing grounds posts nothing. The readout (#252, closed KEEP on 2026-11-20) covered 16 grounded runs: 17 drafts rejected, all of them rightly, and no run skipped. One rejection kept a false fact out of the feed ("all three are text and JSON only", when the source says Gemini Decision 1 takes images, audio, video and PDFs). The Curator menu now leaves room for ordinary news, with at most one research item (#249). The direction changed on 2026-11-16: the goal is purposeful growth and professionalism (#274), `PLAN_2027.md` is the plan and BACKLOG is one page (#275), the bot no longer answers mentions, because the replies are Frederik's (#273), and the afternoon starts from the day's material (a Pioneer entry, else the news the morning did not use) with the topic lists only as a fallback, under the same grounding check, and with a per-mode topic cooldown instead of a five-slot memory shared by Mentor and Strategist (#276, closing #270). Security, from a Codex Security scan on 2026-11-17: the DNS pin validates the IDNA2008 hostname httpx actually connects to (#277); each feed is capped at 50 entries before consensus clustering, which was quadratic (#278); `pip-audit` runs in a read-only job, away from the issue-write token (#279, #286); a wrong-shape Gist is treated as corrupt and never overwritten from a fallback tier (#280); a proactive reply is approved by draft UUID and digest, not "first", and a posting intent is persisted before send so a retry cannot double-post (#282, #283, #285); feed text reaches the Curator as data, and a post naming a URL or handle outside its chosen source is refused (#284). Every secret-using job now runs in the `production` environment, deployable from `main` only, and the repository secrets were deleted on 2026-11-19 (#287, #292, follow-up #293). Smaller: the topic is logged on every run (#271), a timeout is logged as a timeout (#267), the Momentum refresh is manual-only (#272), the-decoder.com is out of the feeds after a week of runner timeouts (#291, #263), research sources get no groundbreaking-keyword bonus (#294), the Cloudflare provider left the image probe (#290), the fallback probe gets its key (#288), the docs caught up with #273 (#289), `AGENTS.md` says what "live" means (#256), and four Dependabot rounds plus pyasn1 0.6.5 (#243, #247, #251, #257, #259, #260, #262). 1470 → 1535 tests, coverage 94.65%. **Live-verified:** #248 and #249 on every Curator run from 2026-11-05 and 11-10 respectively (#252 readout); #273 and #276 on `43924193951` (2026-11-16 18:00 UTC, `afternoon_source=pioneer`, no `interactions_check_started`), and #276's news path on `44583107788` (2026-11-19 18:00 UTC, `afternoon_source=news`, Strategist on LWN's REPACK article, grounded first time); #271 on `44364828224` (Mentor, no image, `topic` on `model_used`); #267 on `43692426945` (`fetch_timed_out`); #278 on every run from 2026-11-18 (`feed_entries_capped`, e.g. arXiv cs.AI 362 → 50); #291 by the-decoder's absence from every run log after 2026-11-18 09:24 UTC; #287 and #292 on `44699077621` (2026-11-20 08:00 UTC), the first run with no repository secrets, no secret errors and the post on both public APIs. **Test-covered only:** #277, #280, #282, #283, #285 and #284's refusal path (no run has met an IDNA host, a wrong-shape Gist, a proactive approval or an off-source URL); #294 merged after the 2026-11-20 08:00 run, so it is merged, not yet exercised; #272 is merged, not yet exercised: the proof is that no scheduled refresh runs on 2026-12-01, still to be checked (#295). **Known limits:** a run where one platform fails to deliver still ends green (2026-11-18 19:00, #293); Sonnet still overshoots 300 characters on some Curator drafts and the retry catches it; 7 of the 17 grounding rejections came from the model mixing two shortlist items about the same story, which the check catches at the cost of a redraft. **`RELEASING.md` §4 CLOSED 2026-11-20:** the next scheduled run, `44788584355` (2026-11-20 18:00 UTC, 19:00 Brussels, on `ef6164b`), logged `AskFred Engine v4.33.0` and ended `success`. It was a Pioneer afternoon (`afternoon_source=pioneer`, Bram Moolenaar and Vim), written by `claude-sonnet-5-5`, with a generated image and Mastodon tags from `claude-haiku-5-5` reviewed by `gemini-3.7-flash`. Every line was at INFO, with zero WARNING and zero ERROR lines (counted on the uppercase level value), no `*_partial_delivery` and no `run_delivery_incomplete`. The post is on both public APIs (Bluesky 18:02:26Z, Mastodon 18:02:28Z). There was no `broadcast_settled` line, as expected: a Pioneer post reserves no source link, so there is nothing to settle. Not exercised by this run: #294 and #299, because neither fetched news, and the red path of #298, because both platforms delivered.
- 2026-12-06: **v4.34.0 — Pioneer posts checked against their entry.** Release of #298–#345. The headline is guardrail 1 reaching the afternoon's Pioneer posts: a post written from one of our own entries may now claim only what that entry says, and may not be the entry's own sentences. Until now only news-based posts were checked against their source. This release also corrects 51 Pioneer entries against their sources, lets the writer read a feed's full text, and leaves a feed that keeps failing alone. What a reader of the feed sees **A Pioneer post is checked against its entry** (#315). After the voice validators, a model from the other provider checks the draft against the entry's title, detail, date and link. The rules are stricter than for news: the entry is the only evidence, so no firsts, numbers, names or quotes from memory. A rejected draft is written again, and a run where nothing grounds posts nothing. **The post may not be the entry's own sentences** (#319, #337, #345). A copy guard rejects a post that repeats the entry's wording: one long shared run, or a share of the post made of word runs found in the entry. The line is `PIONEER_COPY_POST_SHARE = 0.43`. **51 Pioneer entries corrected against their sources** (#313). Each linked entry now says only what its own link carries, and nothing digs at a person or group. **An undated Pioneer entry never repeats** (#320, #322). Dated entries keep the 60-day cooldown; when the pool is used up the afternoon uses the news. 19 new entries were added (#321, #323), each read on its source page. **The prompt no longer says "The detail IS the post"** (#340). It contradicted "in your own words". **The writer and the checker read a feed's full text** (#338) when the feed carries `content:encoded` that adds 200+ characters. Scoring still reads the summary. This is the fix for posts written from a headline and one line. **Generated images carry a neutral alt text**, "AI-generated illustration" (#312), instead of the post text. **A feed that keeps failing is left alone, then retried** (#344): 3+ failures in a row over at least 2 days means 2 days off, then 4, at most 7. Fixes and internals A retry is told why the last draft was rejected (#303). Each Curator candidate's score parts are logged (#299). A run ends red when a platform misses part of the post (#298). A feed summary keeps its words apart when tags are stripped: block tags become a space, inline tags are deleted (#339). The summary cap for the writer and checker is 2000 characters (#311); #338 supersedes it where a feed has content. The voice audit uses models that still exist and says when it is cut off (#300, #302). The Gemini chain no longer lists `gemini-2.5-pro` and `gemini-2.5-flash` (#336). `atproto` 0.0.75 with the thread-send path typed (#325), actions pins bumped and tested by SHA shape (#324), Dependabot covers GitHub Actions (#307, #308) and keeps `atproto` in its own group (#326). Dependency groups merged: #328, #341, #342. Probe tooling: probe each Gemini id on its own (#329), repeat runs (#331), isolate a thinking-field 400 (#335). Docs: lockfiles regenerate in the CI image (#330), BACKLOG tracks voice drift (#332, #333). 1535 → 1634 tests (1633 passed, 1 skipped on `d9e6246`; a time bomb in #344's own test failed from 5 Dec 05:36 UTC and was fixed in #347), ruff and mypy clean (re-run on the release commit), coverage 95% (`--cov=main --cov=src`, measured before #347; 182 of 3537 statements missed). Live-verified Read from the Actions logs and the public Bluesky and Mastodon APIs. **#315, the Pioneer check:** run 46935286902 (2 Dec 19:00, `rfc-2324-htcpcp`) rejected attempt 2 for adding the acronym "HTCPCP" and a claim that Google "still" treats it as an Easter egg; attempt 3 passed. Run 47392988827 (4 Dec 19:00, `thompson-trusting-trust`) passed first time, `curator_grounding_passed`, post read against its entry. **#337, #340, #345:** the 4 Dec 19:00 post reads as a reword (0.22 copy share against the 0.43 line), every fact matches the entry, nothing added; same text on both platforms, link intact, Mastodon tags `#Security #ComputerHistory`. **#312:** the same post carries one image on both platforms with alt "AI-generated illustration"; both images opened, no rendered text. **#320, #322:** 24 Nov 19:03 Tanenbaum post was a new entry; the Gist held 44 ids after it. **#338:** runs on `b2052da` (1 Dec 09:00 Amplify Gen 3, 19:00 AWS Greenlight) posted from The Register items whose feed content carries details the 99 to 154 character summary does not. Not read: the 08:00Z run log. **#344, the skip half:** run 47625576482 (6 Dec 09:00) logged `feed_backoff_skipped` for arXiv cs.AI and cs.RO (3 failures each, last attempts 3 to 5 Dec), neither has an attempt dated 6 Dec in the Gist's feed health, and 24 other feeds were fetched (24 + 2 skipped = the 26 configured). A feed that failed once (developers.openai.com) was fetched again, not skipped. The 5 Dec 19:00 run drew Pioneer and fetched no news, so it proves nothing. **The retry half is not yet seen:** due 7 Dec 09:00 Brussels. Test-covered only **#339:** the 30 Nov LWN summary had block tags and the post read right, but the stripped text is not logged, so it is circumstantial. Decision (Frederik, 6 Dec): ship it as test-covered. **#325, thread path:** every post since the bump has been a single post. The thread-send path is unexercised, and #318's cleanup waits for the first thread post. **#313's 51 corrections and the 19 new entries:** each is proven only when its entry is drawn. Pioneer posts read since 22 Nov were correct, but not every corrected entry has been drawn. **#319's long-run test:** the copy guard's long-run test needs a run of 60+ characters, so short entries cannot trigger it. Known limits **A long entry can skip.** 15 of the 24 unposted entries are over 300 characters once the link is added. A replay of those through the real chain gave 29 to 30 valid runs of 45, so about 22% of Pioneer draws skip, and about one afternoon in nine posts nothing. It is a replay estimate, not a live rate. A prompt line telling the writer its exact character budget made no difference (28 of 45) and was dropped. The 3 Dec 19:00 run skipped for this reason (`strachey-draughts-love`). **The copy-guard line is narrow.** Rewordings and copies share the 0.43 to 0.49 band: 5 of 12 re-scored drafts read as fair rewordings, 6 as copies or drift, 1 as borderline. Moving the line trades skips for near-copies. **The Pioneer check cannot tell that an entry is false.** That is #313's job. **The grounding check lets a gloss through, twice in two days.** The 5 Dec RAG post opened with "most RAG pipelines quietly rest on", which its article does not say. The 6 Dec Curator post on `datasette-llm 0.2a0` turned the article's one case (a Homebrew or `uv tool` install left `llm` off `$PATH`) into "often breaks CLI path resolution" and "bypasses that `$PATH` isolation". Neither phrase is in the source. It passed. Not changed in this release. **Anthropic credit ran out on 5 Dec** (a 400 "credit balance is too low" at 19:05 and again on 6 Dec 09:00): the Gemini fallback carried both runs, Mastodon posts went out without tags, and the haiku reviewer was unavailable. Credit was added on 6 Dec; not yet seen in a run. **No kill switch** for the Pioneer check or the copy guard; rollback is a revert of #315 or #345.
- 2026-12-10: **v4.35.0 — Sponsored items skipped, a named person's claim checked.** Release of #351–#359. Two changes reach the Curator's input and its check. A paid placement can no longer enter the shortlist (#352), and the grounding check now counts a named person's claim as an attribution (#357). This release also moves the three arXiv feeds to the host that answers, and gives the Gemini fallback room to think. What a reader of the feed sees **Sponsored feed entries are skipped** (#352). On 7 Dec the 19:00 run posted from a Register piece that ends "Sponsored by Fsas Technologies". An entry is now dropped when a segment of its URL path is `sponsored` or starts with `sponsored-`, which is how The Register files them. The match is on the URL, not the text, so "state-sponsored hackers" in an ordinary story is kept. **The grounding check counts a named person as an attribution** (#357, #356). The 9 Dec Curator post stated three claims as plain fact that the Krebs article attributes to Ivanti's Chris Goettl, and the check passed it 3 of 3 times. A hedge word ("appears", "alleged") and a named person or body ("X said", "according to Y", a quote) now both count: the post must keep the hedge or say who is saying it. A fact the source states in its own voice is still not attributed. Replayed on that post, the check now fails it 3 of 3, naming Goettl; the same post with him named passes 3 of 3, and so does an own-voice fact. **The three arXiv feeds read again** (#353, #346). `export.arxiv.org` had gone bad for all three (HTTP 403 for cs.RO from 3 Dec, empty or failing copies for cs.LG and cs.AI). They now come from `rss.arxiv.org`, which the feeds name as canonical. Items still link to `arxiv.org/abs/...`, so scoring and dedupe are unchanged. Fixes and internals **Feed backoff** (#344). A whole-day wait now has an hour of slack (#351): runs start at the same clock time daily, so a 2-day wait landed about 22 seconds short on 7 Dec and the feeds came back half a day late. Backoff skips only feeds still configured (#354): a removed feed no longer logs a skip on every run. **The Gemini 3.x Flash line gets room to think** (#359, #358). `gemini-3.7-flash` accepts `thinking_budget=0` and thinks anyway, and thinking counts against the 1,500-token output cap. A long think left a few tokens of answer: cut mid-sentence, or empty. Reproduced at 64 answer plus 1,432 thinking tokens, `finish_reason=MAX_TOKENS`. The 3.x Flash requests now get 4,000 tokens of headroom (`GEMINI_THINKING_HEADROOM_TOKENS`). `gemini-3.5-flash` honours the budget and is unaffected; the Anthropic path and other models keep 1,500. **Dependencies:** `mastodon-py` 2.4.0, `coverage` 7.18.0 and `packaging` 26.4 (#349); the codeql-action pin (#350). The disabled `codeql.yml` is deleted (#355): CodeQL runs from GitHub's default setup. 1634 → 1643 tests (1642 passed, 1 skipped on `55fd526`), ruff and mypy clean, coverage 95% (`--cov=main --cov=src`, 94.90%; 181 of 3551 statements missed). Live-verified Read from the Actions logs and the public Bluesky and Mastodon APIs. **#352:** Register sponsored items were skipped on the 8 Dec (48015470357), 9 Dec (48256788111) and 10 Dec (48500510813) 09:00 runs, two each. **#353:** the 9 Dec and 10 Dec 09:00 runs fetched all three feeds from `rss.arxiv.org` (10 Dec: 406, 388 and 149 eligible entries, 50 accepted each). No arXiv item reached the 10 Dec shortlist, so this proves the fetch, not a post. **#349:** the 9 Dec 09:00 run, the first on `mastodon-py` 2.4.0, delivered on Mastodon; the 10 Dec post is on the public API with its link card and tags. **#359, partly:** on the 10 Dec 09:00 run the two `gemini-3.7-flash` calls (grounding reviewer and Mastodon tag review) ran with the new headroom on the real API and succeeded. A probe on `main` (48296026903, `models=gemini-3.7-flash`, 10 runs) returned 19 of 20 calls with every one ending in a closed JSON array, none cut off or empty; the 20th was a 504 DEADLINE_EXCEEDED. Not yet exercised **#357:** no run has met a named person's claim since the merge. #356 stays open until one does and the `curator_grounding_failed` counts have been read for two weeks. **#359 on the fallback path:** the Gemini rungs run only when both Anthropic models fail. #358 stays open until a real fallback. **#354:** nothing was in backoff on the 10 Dec run to prove it. The stale `export.arxiv.org/rss/cs.RO` skip line is gone, which is what the fix predicts. **#351:** no run has reached a whole-day boundary since it merged. **#325 (from v4.34.0), thread path:** still every post a single post; #318 closed on 9 Dec and the check moved to #317. v4.34.0's open half: the backoff retry v4.34.0 left #344's retry half "not yet seen". On 7 Dec (47776408622) cs.AI and cs.RO were skipped by about 22 seconds, which is #351. On 8 Dec (48015470357) cs.AI was no longer skipped and cs.RO was still waiting out a 4-day wait. So the retry was reached for cs.AI, whose result in the Gist's feed health that day was empty (#353); it is not proof of a retry that returned entries. Known limits **The Gemini rungs are weak on thin sources.** The probe's pass rate for `gemini-3.7-flash` is 1 in 10: 15 of its 18 failed attempts were grounding rejections and 3 were posts 1 to 8 characters over 300. The probe's two items carry one sentence of description each, so it understates a real outage, which hands the writer up to 2,000 characters. **The sponsored filter reads URLs only.** It catches publishers that mark sponsorship in the path; the one seen so far is The Register, and the other 25 feeds were not surveyed. **The grounding change is one prompt bullet.** It is checked on the Krebs case and five controls, not on a corpus. Any edit to that bullet should be replayed on the 9 Dec post: a looser wording tried during #357 passed it 3 of 3.
- 2026-12-11: **v4.36.0 — No contractions in the Curator's news takes, and a run that posts nothing now shows.** Release of #361–#363. Two changes. The Curator's news takes may no longer contain a contraction, because the rule was in the prompt only and nothing checked it (#361). And a run that posts nothing no longer looks like a normal day: the run says so, and the schedule health check reads it (#363). **What a reader of the feed sees** **A Curator post with a contraction is redrafted** (#361, #332). The Curator writes Register A, strategic advisory, where contractions are avoided. The prompt said so; no validator did. 8 of the 20 mornings since the 20 Sep voice audit had a contraction (13 of 82 since 20 Sep). A draft containing one ("doesn't", "won't", "that's", "I'd", "would've" and their curly-apostrophe forms) is now rejected with a note naming each word, and the model redrafts. A line the post quotes from its source, between double quotes, may keep its own words. Mentor and Pioneer posts are not checked. A Curator run whose drafts never come clean posts nothing, as with every other check. Replayed on Sonnet drafts: 25% had a contraction on the first draft, and about 6% of runs had one in both attempts. **The voice audit prompt no longer asks for em-dashes** (#361). Its fingerprint line said "em-dashes for clarification", the opposite of the canon (colons, no em-dashes), so the audit could have scored the right voice as drift. It now says "colons for clarification (NO em-dashes)", in the script and in its docs mirror, and a test pins both. **Fixes and internals** **A run that posts nothing now says so** (#363, #362). A deliberate skip (no draft passed, the source did not match an offered item, the story could not be reserved) ends the run green, by design, so nothing showed that it had happened. The run now prints a `No post this run` warning on its job, with a fixed reason. `schedule-health.yml` reads it for each green run, warns once per skip, and counts runs that posted rather than runs that were dispatched. It still fails when fewer than 2 runs were dispatched, and now also when no run in the 24 hours posted at all. One skip is a warning; a whole day without a post is red. New permission: `checks: read` on the health job. **Known gap, stated in a test:** the contraction check does not match "Nobody's"-type forms, which cannot be told from possessives. 1643 → 1667 tests (1666 passed, 1 skipped on `672bb68`, the PR head merged unchanged as `9494dae`; Test Suite green on `9494dae`), ruff and mypy clean, coverage 95% (`--cov=main --cov=src`, 94.91%; 182 of 3574 statements missed). **Live-verified** Read from the Actions logs and the public Bluesky API. **#363, normal day:** the health monitor started by hand on `main` (48639931386) found 2 dispatches and 2 green runs that posted, no warnings, no failure. The Checks API read of the job annotations worked with the new permission. **#363, annotation shape:** a throwaway PR (#364, closed unmerged) printed the exact annotation from a job named `post`; the API returned `title: "No post this run"`, the message with the reason, level `warning`. **#361, the check ran:** the 11 Dec 09:00 run (48740934738) was the first Curator run on it. The first draft had no contraction, so the check had nothing to do. **Also seen on 11 Dec (not part of this release):** the 19:00 Pioneer run (48842426691) rejected attempt 1 with "the post repeats the note's own sentences" and passed attempt 2: the #337 copy guard firing on a live run for the first time. **Not yet exercised** **#361, the rejection path:** no live Curator run has had a contraction rejected and redrafted. The replay and the tests cover it; a live run has not. **#363, the skip path:** no real run has skipped since the merge. The first one is read on #317. **#356, #358, #354, #351** and the thread path of #325: unchanged since v4.35.0. **#332 stays open:** two owner decisions are pending (a CRM sample under Register A in `src/config.py` that itself uses contractions, and the Pioneer closing line), and a scheduled run has to show the result on the public APIs. **Known limits** **The check reads Curator drafts only.** The prompt puts Mentor observations in Register A too, but the validator is scoped to the Curator and a test pins that Mentor keeps its contractions. Whether the Mentor should be checked is not decided. **A skip is a warning, not an alert.** Nobody is notified of a single skipped run; they see it only when they read the health run. Only a whole day without a post turns the check red.
- 2026-12-23: **v4.37.0 — A failed Pioneer card gets a second draw, and installs are hash-checked.** Release of #367–#386. Two changes matter most. An afternoon whose Pioneer card produces no post now draws one other card, and a retry is told every reason its earlier drafts were rejected, not only the last. And every workflow that installs the bot's lockfiles now checks each package against a hash. What a reader of the feed sees **A second Pioneer card when the first gives nothing** (#376, #374). One redraw, never a loop. The Curator never redraws. **A retry carries every rejection reason so far** (#381). Told one thing at a time, Pioneer writers swung between copying the card and adding to it: on 21 Dec, 16 drafts over two cards and no post. All modes. **A Pioneer card fits its own post** (#373). 14 cards trimmed by deleting words only, and a test keeps it so. The Befunge card got three facts from its source (#375). **14 new Pioneer entries**, checked against their sources (#371, #372). **One voice sample fewer** (#367, #332): the Register A sample that used contractions is gone. **The link card title is capped at 300 characters** (#386). Fixes and internals **Hashed lockfiles** (#385). `--require-hashes` in every workflow that installs them; no more pip upgrade first. The tool installs for pip-tools, pip-audit and zizmor are unchanged. **From an OpenAI Daybreak scan:** #385, #386 (a non-string Pioneer id is ignored instead of crashing the run; the daily and proactive jobs have timeouts) and #383 (the manual momentum refresh workflow is removed; `MOMENTUM_PRODUCTS` is edited by hand). **Gemini fallback chain:** `gemini-3.8-flash` then `gemini-3.6-flash`, the ids Google was already routing the old ones to (#380). The morning dispatch passes its mode, the afternoon one does not (#368, #265). Dependencies (#370). Docs (#369). 1667 → 1778 tests (1776 passed, 2 skipped on the release tree), ruff and mypy clean, coverage 95% (`--cov=main --cov=src`; 181 of 3597 statements missed). Live-verified Read from the Actions logs. **#385 and the code of this release:** the 23 Dec 09:00 run (51281604583, on `5062689`) installed from the hashed lockfiles and posted on its first draft. **#368:** the same run logged `mode_forced` with `curator`. **#371 and #380:** the 22 Dec 19:00 run (51130086340) drew the new Beatrice Worsley card and, after four rejected drafts, `gemini-3.8-flash` wrote the post that went out. **#376, partly:** on 21 Dec 19:00 (50864082157) `pioneer_redraw` fired, and the second card failed too. No redraw has produced a post yet. Not yet exercised **#381:** no live run has had a rejected draft since the merge. Tests stub the model. **#376:** a redraw that posts. #374 stays open until one is read on both feeds. **#386:** no run has met a malformed id, an over-long title or a timeout. **#375, #372:** neither card has been drawn. Known limits **Five Daybreak findings are accepted as risk:** DNS lookup outside the fetch deadline, publisher text in the link card, and forgery or size limits in the audit, lockfile and voice-audit jobs. **Pillow has an open advisory with no fixed release** (#379). **RELEASING.md §4 CLOSED 2026-12-23:** run `51401066451` (19:00 Brussels) logged `AskFred Engine v4.37.0`, ended `success` and posted on Bluesky (18:05:43Z run time) and Mastodon (18:05:46Z); both read on the public APIs. It was a Strategist run on news: five drafts rejected (two over length, three on grounding), the sixth passed on `gemini-3.8-flash`, so #381's path ran live; one run does not show that it helped. Dependency bump #387 merged after this run and was not in it.
