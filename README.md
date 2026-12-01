# ClearPath Compliance Review

A tool that helps ClearPath Financial's compliance team review marketing faster,
without lowering the bar. ClearPath is a fictional national consumer-finance
lender (cards, personal loans, mortgage prequalification) that markets through
its own channels and affiliates; today its compliance team reviews everything
in Excel and email.

The tool checks every ad against the approved offer terms and the advertising
rules, explains each problem with the exact words, the rule, and the offer
fact, drafts a fix that is itself re-checked, and runs the team's queue, where
clean ads are ready to approve in one click and every decision is logged.
**A person makes every decision.**

## Try it

- **App:** https://clearpathfinancial-b2prxkvvwgowldvqfat69u.streamlit.app/
  (the password is shared separately). If the app has been asleep, the first
  visit takes about a minute to wake it.
- **Demo script:** [`docs/demo.md`](docs/demo.md), 7 minutes on sample ads
  (cached: instant and free).
- **Files to upload:** [`demo-uploads/`](demo-uploads/) has seven
  realistic ads in the formats teams actually send: a landing page, a
  promotional email with a Word attachment, a social banner, a designed
  brochure, a scanned flyer, a partner slide, and a campaign tracker with 8
  ads. The README there says what each one shows. Download them all
  as [`demo-uploads.zip`](demo-uploads/demo-uploads.zip).
- **Repository:** https://github.com/luisgbariuan/clear_path_financial

## How it raises the team's throughput

Throughput is roughly *(how many ads need a full review) × (reviewer time per
round) × (rounds per ad)*. The tool works on all three:

| Lever | How |
|---|---|
| Fewer ads need a full read | Clean ads arrive **ready to approve**: a person approves them in one click. On the evaluation set, 12 of 16 ads with nothing wrong arrived that way. Two more passed every rule but were held for a person, because the AI disputed a point with offer facts that check out. No ad with a problem arrived ready to approve. |
| Less time per round | Every problem comes with the exact words, the rule, the offer fact, and a suggested fix. Material arrives as it already exists: PDF, Word, PowerPoint, email with attachments, images, spreadsheets of variations. |
| Fewer rounds | Marketers **check before submitting** and see exactly what compliance will see. A whole tracker of variations is checked together and its clean ads submitted in one click. Change requests are one clear message, the submitter can reply to it, and **fixes are re-checked** before anyone sees them. |
| Less coordination | One shared queue with statuses replaces the spreadsheet; the **audit log** replaces the email trail, recording who decided what under which offer, rule, and model versions. |

## How a review works

```
uploaded files ─► ingest (code reads the text; images and scanned pages are transcribed by Claude Opus)
pasted text ──► segment (Claude Haiku labels line ranges; code cuts the text)
asset ────────► extract (Claude Opus reads ONLY the ad → claims with exact quotes)
              ──► verify every quote in code (exact → normalized → fuzzy; one repair retry)
                    unverifiable → claim dropped, review marked INCOMPLETE (never "no issue")
              ──► checks (below)                          = tier 1
asset ────────► open review (Claude Opus reads the ad + offer sheet + policies, in parallel)
              ──► verify every citation in code (below)    = tiers 2 and 3
              ──► combine: one review
              ──► guards in code: every rate, amount, and period in the ad must appear in something
                    the review produced; otherwise a person is told which figures to read
```

| Step | Model | Effort |
|---|---|---|
| Transcription (images, scanned pages) | `claude-opus-5-5` | low |
| Segmentation | `claude-haiku-5-5` | low |
| Claim extraction | `claude-opus-5-5` (server-side refusal fallback on) | medium |
| Quote repair | `claude-haiku-5-5` | low |
| Open review | `claude-opus-5-5` (server-side refusal fallback on) | medium |
| Rewrite | `claude-opus-5-5` (server-side refusal fallback on) | medium |

### Checks

```
asset + claims ──► resolve offer version by campaign date ──► for each claim:
                     (or "needs info")                          rules_for(product, claim type)
                                                                  └─ run each rule's checks
                                                                       A value / B scope / C disclosure
                ──► dedupe ──► sort (findings → needs evidence → no issue; regulatory first)
```

Each result is one of the three outcomes: **finding**, **no issue on this
check**, or **needs evidence**. Needs evidence carries a request type:
missing material, substantiation, placement, offer info, or clarification.
Results cite the offer field compared (e.g. `CARD-MAIN v1 · promos[intro-purchases].applies_to`),
the expected fact, and a suggested revision built from offer facts. A claim
that no rule covers still gets a result through the fallback rule.

### File ingestion

Reviewers upload what they already receive. Every format becomes plain text
with a blank line between paragraphs, then follows the same path as pasted
copy.

| Kind | Formats | How the text is read | Label |
|---|---|---|---|
| Exact | .txt, .md, .html, .eml, .docx, .pptx, PDF with a text layer, .csv, .xlsx | Code reads the file's own text | — |
| Transcribed | .png, .jpg, .gif, .webp, and PDF pages with almost no text layer | Claude types out the visible text; quotes are checked against the transcription | "Transcribed", with the original kept for side-by-side display and the model's layout hints (unverified) |

- **Batch intake:** each spreadsheet row is its own ad (a column named `copy`,
  `ad copy`, `text`, `content`, or `body` holds the text; optional `asset_id`,
  `title`, `channel`, `offer_id`, `campaign_date`, `completeness` columns
  override the upload's defaults). An `.eml` is the marketing email itself
  (subject + body), and each attachment is its own ad. Several files give one
  ad each; a PDF or a slide deck is one ad.
- **The reviewer sets the offer, channel, and date** once per upload. The AI
  never guesses which offer an ad is for.
- **What isn't read**, and is flagged: Word footnotes, pictures inside slides.
  Audio and video are refused with a message.
- **Hidden text in a web page is left out and reported.** Text a visitor can't
  see (the `hidden` attribute, or an inline style such as `display:none` or
  1-pixel type) is not checked, so a hidden disclosure can't count as shown.
  The reviewer is shown what was left out, and the ad gets a full review.
  Styles set in a stylesheet aren't detected, and an email keeps its hidden
  preview line, because the inbox shows it.
- **Limits** (public app): 20 files per upload, 10 MB per file (5 MB per
  image), 20 PDF pages, 50 spreadsheet rows, 10 transcriptions per upload,
  20,000 characters per ad, and Office files that unpack past 50 MB are
  refused. Anything over a limit is refused with a message, never silently
  cut; one bad file never stops the rest.

### Judgment tiers

Rules only catch what someone wrote a rule for. The open review is one model
call that reports anything misleading, rule or no rule, and must show its
evidence. Code checks every piece of it:

| Tier | Who judges | What code verifies | Shown as |
|---|---|---|---|
| 1. Rule findings | Code (checks A/B/C) | Everything | Finding / needs evidence |
| 2. Verified AI findings | AI | The quote is in the ad; each cited offer line exists **and holds the cited value**; each cited rule exists and covers the product; at least one offer fact and one rule are cited | Finding, labeled "AI judgment, evidence verified" |
| 3. AI flags | AI | The quote is in the ad only | "Needs your judgment", with the reason it isn't tier 2 |

- **Missing information is not a contradiction.** The offer sheet the model
  sees lists only facts that exist (e.g. `rewards: none`); a loan with no
  funding-time fact has no line to cite, so "funds by tomorrow" stays a
  request for evidence.
- **Tier 1 wins on the same words.** If a rule already found a problem there,
  the AI's issue is a duplicate. If a rule checked those words and found no
  issue (e.g. an understated "as low as" rate), the AI can only raise a tier 3
  flag. If a rule could only ask for evidence, a tier 2 finding answers it.
- **The AI only adds problems.** It never clears a result to "no issue".
- **The model never sees tier 1's results**, so it is an independent second
  opinion. If the open review fails, the review is marked incomplete.
- **When the two disagree, a person reads the ad.** If the AI's evidence checks
  out but a rule passed the same words, the AI's point is shown as a possible
  issue and the ad can't be approved in one click.
- AI-written fixes are kept only if every number in them is on the offer sheet.

## Results

Measured on the labeled dataset in `data/eval/`: 36 synthetic ads, 12
families × 3, in 9 formats. The tool and a **single-prompt baseline** (one
Opus 5.5 call with the same ad, offer facts, and rules, and no checks) are
scored the same way:
- a result counts as a catch if it points at the labeled words with the
  right kind (problem or question);
- a problem raised on a true claim is a false alarm, and anything else
  unlabeled also counts against.

Full reports are in `data/eval/results/`, and
`python -m clearpath.evaluate` reproduces them offline from the recordings.

| | Tool | Single prompt |
|---|---|---|
| **Holdout, blind run** (12 ads, frozen configuration, run once) | 6/7 problems · 1/1 question · 0 false alarms | 7/7 · 1/1 · 0 |
| Holdout, rerun after fixing the bug it found (not an unseen test) | 7/7 · 1/1 · 0 | 7/7 · 1/1 · 0 |
| Development (24 ads) | 12/12 · 3/3 · 0 false alarms on true claims · 2 unlabeled questions (precision 88%) | 12/12 · 3/3 · **1 false alarm on a true claim** (precision 94%) |
| Ads with nothing to find that arrived "ready to approve" (dev + holdout) | 12 of 16 (2 more passed every rule but were held because the AI disputed one) | — |
| Median wait / model cost per ad (dev) | 7.7 s / $0.039 | 3.2 s / $0.010 |
| Suggested fixes that passed re-review (dev) | 8 of 10 (2 fell back to the template) | — |

**What this says, plainly:**
- **On catching problems, a single good prompt is a strong baseline.** With
  the offer facts and rules in its prompt, it caught as much as the tool on
  this small synthetic set.
- **The tool's advantages are about trust and workflow, not raw recall:**
  - every result is tied to the exact words, a rule, and an offer fact that
    code checked;
  - it never called a true claim a problem. The baseline did once ("as low
    as 9.99%"), but that comparison is not clean: see the next point;
  - clean ads are routed to one-click approval;
  - fixes are re-checked before anyone sees them;
  - everything is logged.
- **One policy sentence contradicts the code, and the baseline's one false
  alarm traces to it.** `data/policies.yaml` tells the AI that "as low as"
  must *equal* the offer's lowest rate. The rule in code (and the decision
  behind it) allows any rate at or above the lowest, since understating the
  best rate doesn't mislead anyone. The baseline followed the sentence and
  flagged "as low as 9.99%". So did the tool's own open review, which is why
  the no-override rule below was added. The sentence is kept as it was for
  now, because changing it changes every card and loan prompt and means
  re-recording them; correcting it is the first next step.
- **The blind holdout found a real bug.** "Prequalify with no credit check"
  passed tier 1 because the "no" was ignored when comparing with a
  non-numeric offer fact (`credit_check: soft`). The AI caught it, but its
  catch was demoted because a rule had passed the same words (the
  no-override rule), so the ad went to "ready to approve". The negation is
  fixed and covered by regression tests. The routing is fixed too: an ad
  where the AI disputes a rule's pass with offer facts that check out now
  gets a full review, so this kind of miss can no longer end in a one-click
  approval. The cost is 2 of the 14 clean ads that used to arrive ready to
  approve. Narrowing the no-override rule itself (block only when the rule
  answered the *same* question) is still a next step.
- **Rewrites fall back when the honest fix needs a sentence the rules can't
  verify** (e.g. "the fee is deducted from the amount you receive"). That
  is safe by design, but it limits automation.
- **Limits of the evidence:**
  - 36 synthetic ads written by the same agent that built the tool;
  - the user reviewed the 12 holdout labels; the 24 dev labels were not
    reviewed by a person;
  - model answers vary from run to run, and the reports replay one recorded
    run;
  - the reviewer-time study is ready to run (`docs/timing/`) but needs a
    reviewer's time; its result isn't in yet.

## Assumptions

- **ClearPath is a non-bank consumer-finance company.** So the FTC Act and
  Regulation N (mortgage advertising) apply alongside Regulation Z and UDAAP.
  If it were a bank, the same claims would be flagged under UDAAP with a
  different citation.
- **Everything is synthetic:** the offer terms (`data/offers.yaml`), the two
  internal ClearPath rules, the sample ads, and the evaluation set. The four
  regulatory rules are simplified from real law; `docs/sources.md` gives
  each provision, link, and access date, and lists what is deliberately out
  of scope (the app lists it too, on every review).
- **The reviewer says which offer, channel, and date an ad is for.** The AI
  never guesses; a wrong offer would silently change every check.
- **One shared demo.** Roles are self-declared and the queue, decisions, and
  audit log live in memory, resetting when the app restarts. Production would
  use single sign-on and a database.

## Key design decisions

- **AI reads, code decides what counts as evidence.**
  - AI extracts the ad's claims (quotes are verified in code), and rules
    check them against the offer.
  - A second AI pass looks for anything misleading no rule describes, but its
    finding is shown as verified only if code confirms the offer facts it
    cites. Otherwise it's a *possible issue*.
  - The AI can add problems; it can never clear one.
- **"No fact" is not "wrong".** If the offer sheet says nothing about a claim
  ("funds by tomorrow"), the tool asks for proof instead of calling it false.
- **It never says "compliant".** Each review lists what was checked and what
  wasn't.
- **Failures are loud.** A quote that can't be found, or an AI step that
  fails, marks the review incomplete. It never quietly passes.
- **What the AI left out is checked too.** A quote can be verified; a claim
  the model never returned can't. So code lists every rate, amount, and
  period in the ad and requires each to appear in something the review
  produced. A figure nobody read sends the ad to a person, named. This also
  covers an ad that tells the model to report nothing: ad text comes from
  outside parties, and it can't close the tags that wrap it in a prompt.
- **Reproducible.** Every model answer used by the tests, the samples, and the
  evaluation is recorded. Identical requests replay offline, and the app
  serves them as cached results.

## Limitations and next steps

- **A rule's "no issue" can still demote the AI's correct catch on the same
  words.** This caused the one blind-holdout miss. Such an ad now gets a full
  review with the AI's point shown, but it is shown as a possible issue, not
  a finding. Next: correct the "as low as" policy sentence, then block the AI
  only when the rule answered the same question.
- **The guards read figures, not wording.** "Pre-approved" or "no fees" has
  no number, so the unread-figure check can't notice if the model skips it.
- **The evaluation ads are short** (a median of 112 characters). Accuracy,
  speed, and cost on long landing pages are not measured yet.
- **Rules only verify facts they have a mapping for.** So some honest fixes
  fall back to templates, and a few harmless sentences still get "proof
  needed". Next: teach the rules more qualitative offer facts.
- **The evaluation is small and synthetic** (36 ads, written by the same
  agent that built the tool). Next: a real timing study with the compliance
  team (`docs/timing/`), and real historical ads.
- **Not covered:** visual prominence, triggering-term disclosures, fair
  lending, state rules (see `docs/sources.md`).

## How it was built

In twelve reviewed pull requests, each with a goal, exit criteria, and a
review before the next began:

| PR | Stage |
|---|---|
| #1 | Skeleton, password gate, deployment |
| #2 | Data models, offer catalog, policy list, sources |
| #3 | Deterministic checks (value, scope, disclosure) |
| #4 | AI reading: segmentation, claim extraction, quote verification |
| #5 | Judgment tiers: AI open review with code-verified citations |
| #6 | File ingestion: any common format, batch intake |
| #7 | The review screen |
| #8 | Verified rewrites |
| #9 | Team workflow: queue, fast lane, decisions, audit log |
| #10 | A simpler UI |
| #11 | Evaluation dataset |
| #12 | Single-prompt baseline and evaluation |

## Using the app

Sign in with the shared password. The home page explains the tool in two
sentences and asks which side you're on: **I'm submitting an ad** or **I'm
reviewing ads**. Your name (top right) goes in the audit log, and you can
switch sides from there.

**Submitter** (marketing or an affiliate partner)
1. **Check an ad.** Paste copy, upload files, or pick a sample. Say which
   offer, channel, and campaign date it's for, and press **Check**. You see
   what compliance will see:
   - one status line ("2 problems to fix" or "Nothing found");
   - the ad with the problem words highlighted;
   - each problem in one card: what's wrong, the words, and a fix, with
     **Why?** for the rule and the offer fact.

   Each problem has a number, and the same number marks its words in the ad.
   Questions to answer and possible issues flagged by AI are collapsed
   underneath. Switch on **Edit** or press **Fix it for me**, then check
   again. Nothing is recorded until you **Submit for review**.

   Several files, or a spreadsheet of variations, give a list of ads. **Check
   all** checks them four at a time, each ad shows what was found, and
   **Submit the N with nothing found** sends the clean ones in one click. Open
   any other to fix it.
2. **My submissions.** Follow each ad. When compliance sends one back, their
   message is at the top. Fix it, check it, add a **reply** if they asked a
   question (for example, where the proof for a claim is), and **Resubmit**.

**Reviewer** (the compliance team)
1. **Review queue**, filtered by status. Each row shows what was found, who
   sent it, and how long it has waited:
   - **Ready to approve:** nothing was found. Read the preview and approve
     in one click, or open it.
   - **Needs a full review:** open the ad. The decision sits beside the ad.
     A problem stays in your message unless you **Dismiss** it with a reason.
     A question can be **marked answered** (the submitter's reply is offered
     as the reason). A dismissal carries over to the next version if the same
     words raise the same point. Press **Fix it for me** to add checked
     wording to your message.
   - Then **Request changes** with the message (prefilled from the open
     problems), or **Approve**. Approving with open problems needs a written
     reason. The filled button is the likely choice: Request changes while
     anything is open, Approve when nothing is.
   - **Sent back for changes** and **Approved** show where everything else
     stands.
2. **Audit log.** Every submission, routing, and reviewer action, with the
   offer, policy, and model versions in force, and a fingerprint of the exact
   text that was decided on. The CSV also holds the text itself for every
   submission and approval. Checks made before submitting aren't logged.

**What arrives "ready to approve":** a complete check with no problems and no
questions. An ordinary AI "possible issue" doesn't block it. These always get
a full review instead:
- ads transcribed from images, excerpts, and ads whose paragraphs were split
  automatically;
- an ad where the AI disputes wording a rule passed, and its evidence checks
  out;
- an ad with a rate, amount, or period that no check picked up;
- a web page with hidden text;
- an ad that names another product and never its own (it may be filed under
  the wrong offer).

Either way, a person approves every ad.

The queue starts with the sample ads already submitted (14 ads, 4 ready to
approve), so there's something to review straight away.

**Verified rewrites.** A draft is offered only after it passes the same
review as any ad.

1. The AI rewrites only the paragraphs with open findings (not dismissed),
   plus AI points you added. It uses only offer facts, and it may delete a
   paragraph whose claim can't be made true (e.g. a cash-back line on a card
   with no rewards).
2. Code rejects any number that isn't on the offer sheet or in the original
   paragraph, and any paragraph split into several.
3. The full review runs on the draft. It passes if the review is complete, has
   no findings except ones you dismissed, and no new requests for evidence.
   New AI flags don't block it; they're shown beside the draft.
4. Otherwise there's one retry, told what failed. If that fails too, you get
   the template fixes, labeled as such.

Drafts ("Fix it for me") are on demand and never applied automatically. A
submitter can **Use this version**; a reviewer can **Add to my message**.

**The card demo** (I'm submitting an ad → Try a sample → "Card demo"; switch on Edit):

| Step | Change | Result |
|---|---|---|
| Original | — | Scope finding + missing follow-on APR |
| Version 2 | Headline → "Pay 0% intro APR on new purchases for 12 months." | Scope clears |
| Version 3 | Append "After that, a 19.99%–27.99% variable purchase APR applies." | Both clear |
| Alternative | Keep the copy, set the campaign date to 2027-02-01 | Checked against offer v2: the scope finding clears. The AI then notes that v2 covers only transfers made within 60 days of opening |

**Cache and limits:**
- An identical request reuses a recorded or earlier answer, labeled "cached
  result". The samples and the demo sequence open instantly and cost nothing.
- Any edit makes a live call.
- Live reviews are capped at 25 per browser session and 300 per day. Past a
  cap, cached results still work.
- Everything (the queue, decisions, the audit log, counts) is in memory and
  resets when the app restarts. Anyone with the password sees the same queue.
  Roles are self-declared, and one person can submit and approve the same ad;
  production would use the company's single sign-on, a database, and separate
  submitters from approvers.

## Project layout

| Path | What it holds |
|---|---|
| `streamlit_app.py` | Entry point: password gate, role picker, page navigation |
| `.streamlit/config.toml` | The app's look: colors, type, spacing |
| `app/` | One file per page (`check.py`, `mine.py`, `queue.py`, `audit.py`) plus shared drawing helpers (`common.py`). Pages only draw; the logic is in `clearpath/` |
| `clearpath/workflow.py` | The team workflow: routing (fast lane), submit / request changes / resubmit with a reply / approve, the append-only audit log and its CSV, queue statistics |
| `clearpath/demo.py` | Seeds the shared queue with the sample ads at startup (from cached reviews, no cost) |
| `clearpath/rewrite.py` | Verified rewrites: the AI drafts fixed wording for the paragraphs with findings, code checks its numbers, and the draft is re-reviewed; one retry, then template fixes |
| `clearpath/view.py` | The screen's logic as plain functions: grouping by tier, the decision-aware revision request, changes between revisions, the coverage panel |
| `clearpath/models.py` | Typed data contract: assets, offers, policy rules, extracted claims |
| `clearpath/catalog.py` | Loads the YAML data; picks the offer version in effect on a campaign date |
| `clearpath/checks.py` | `review()` and the three deterministic checks: A value, B scope, C companion disclosure |
| `clearpath/suggestions.py` | Revision templates built from offer facts, and the combined revision request |
| `clearpath/llm.py` | The only place the app calls Claude: per-step model config, structured output, error handling, recordings |
| `clearpath/ingest.py` | Uploaded files → ad text: exact readers (txt, md, html, eml, docx, pptx, PDF, csv, xlsx) and transcription for images and scanned PDF pages; batch intake and size limits |
| `clearpath/segment.py` | Pasted copy → one-paragraph sections with roles (the model labels line ranges; code cuts the original text) |
| `clearpath/extract.py` | Ad → claims (the model sees only the ad), then every quote is verified in code |
| `clearpath/locate.py` | Code quote locator: exact → normalized → fuzzy (numbers must match exactly); finds the rates, amounts, and periods an ad states |
| `clearpath/judge.py` | The AI open review (tiers 2–3): the model's citations are verified in code, then merged with tier 1 |
| `clearpath/pipeline.py` | `review_document()` / `review_text()` / `review_asset()`: segment → (extract → check) ∥ open review → combine, flagging incomplete reviews; the guards that send an ad to a person (unread figures, a likely wrong offer) |
| `data/offers.yaml` | Synthetic ClearPath offer facts, versioned by date |
| `data/policies.yaml` | Policy list: 4 regulatory rules (simplified from real law; one, `REG-DECEPTION`, is cited only by the open review) and 2 internal ClearPath rules (synthetic), with each rule's scope/disclosure spec |
| `data/claim_fields.yaml` | Which offer fact each kind of claim is compared against |
| `demo-uploads/` | Seven demo files to upload, in different formats, with a README of what each shows and a zip (`make_demo_uploads.py` regenerates them) |
| `samples/` | `card-demo.yaml` (the card demo ad, pre-sectioned) and sample uploads: the same card ad in every format, a marketing email with an attachment, and spreadsheets of ad variations (`make_samples.py` regenerates them) |
| `data/eval/` | The evaluation dataset: 36 ads (12 families × 3, in 9 formats), reference labels kept separately, and the frozen holdout (see `data/eval/README.md`) |
| `clearpath/baseline.py` | The single-prompt baseline: one AI call with the same inputs and no checks |
| `clearpath/evaluate.py` | Scores the tool and the baseline against the labels; `python -m clearpath.evaluate` reproduces `data/eval/results/` offline |
| `clearpath/dataset.py` | Loads the dataset and validates every label against its ad and the offer facts; fingerprints the holdout |
| `docs/demo.md` | A 7-minute demo script that runs entirely on cached results |
| `docs/timing/` | The reviewer timing study: protocol, by-hand packet, results sheet (`scripts/timing_study.py` scores it) |
| `scripts/smoke_test.py` | Checks a running app the way a first-time visitor would (needs `pip install playwright`) |
| `docs/sources.md` | For each rule: the provision, link, access date, and what is and isn't encoded |
| `tests/scenarios.yaml` | Acceptance scenarios: asset + hand-written claims + expected results |
| `tests/live_scenarios.yaml` | Unseen wording and pasted copy, reviewed with model extraction |
| `recordings/` | Recorded model responses: replayed by the tests (offline, free, deterministic) and served by the app as cached results for identical requests |
| `tests/` | Pytest suite |

## Local setup

Requires Python 3.12.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then edit values
streamlit run streamlit_app.py
pytest                                   # offline: model calls replay from recordings/
CLEARPATH_RECORD=1 pytest tests/test_live.py   # record new model requests against the live API (needs ANTHROPIC_API_KEY)
python -m clearpath.evaluate                   # replay the evaluation; rewrites data/eval/results/ identically
python scripts/smoke_test.py <app URL>         # check a deployed app (pip install playwright)
```

## Configuration

Secrets are read from `.streamlit/secrets.toml` locally (git-ignored), or from
the app's **Secrets** settings on Streamlit Community Cloud. Credentials never
go in version control.

| Name | Purpose |
|---|---|
| `APP_PASSWORD` | Shared password that gates the whole app. If it's unset, the app stays locked. |
| `ANTHROPIC_API_KEY` | Server-side key for the model steps. Without it, only cached results (the samples) work. |

## Deploy (Streamlit Community Cloud)

1. Go to share.streamlit.io, select **Create app**, and pick this repo, branch
   `main`, with main file `streamlit_app.py`.
2. Under **Advanced settings**, choose Python **3.12** and paste the secrets
   above in TOML format.
3. Deploy, then run `python scripts/smoke_test.py <app URL>`, which signs in
   from a fresh browser and checks the main screens.
