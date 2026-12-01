# ClearPath Compliance Review

A marketing compliance reviewer for ClearPath Financial (fictional). It checks
campaign copy for personal loans, credit cards, and mortgage prequalification
against approved offers and advertising rules. A human reviewer makes the final
decision.

> **Status:** Stage 5b (verified rewrites). Architecture,
> assumptions, and results will be documented here as stages land.

## Links

- Deployed app: https://clearpathfinancial-b2prxkvvwgowldvqfat69u.streamlit.app/ (password-protected)
- Repository: https://github.com/luisgbariuan/clear_path_financial

## Project layout

| Path | What it holds |
|---|---|
| `streamlit_app.py` | The review screen (password-gated). It only draws; the logic is in `clearpath/` |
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
| `clearpath/locate.py` | Code quote locator: exact → normalized → fuzzy (numbers must match exactly) |
| `clearpath/judge.py` | The AI open review (tiers 2–3): the model's citations are verified in code, then merged with tier 1 |
| `clearpath/pipeline.py` | `review_document()` / `review_text()` / `review_asset()`: segment → (extract → check) ∥ open review → combine, flagging incomplete reviews |
| `data/offers.yaml` | Synthetic ClearPath offer facts, versioned by date |
| `data/policies.yaml` | Policy list: 4 regulatory rules (simplified from real law; one, `REG-DECEPTION`, is cited only by the open review) and 2 internal ClearPath rules (synthetic), with each rule's scope/disclosure spec |
| `data/claim_fields.yaml` | Which offer fact each kind of claim is compared against |
| `samples/` | `card-demo.yaml` (the brief's demo ad, pre-sectioned) and sample uploads: the same card ad in every format, a marketing email with an attachment, and spreadsheets of ad variations (`make_samples.py` regenerates them) |
| `docs/sources.md` | For each rule: the provision, link, access date, and what is and isn't encoded |
| `tests/scenarios.yaml` | Acceptance scenarios: asset + hand-written claims + expected results |
| `tests/live_scenarios.yaml` | Unseen wording and pasted copy, reviewed with model extraction |
| `recordings/` | Recorded model responses: replayed by the tests (offline, free, deterministic) and served by the app as cached results for identical requests |
| `tests/` | Pytest suite |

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
- AI-written fixes are kept only if every number in them is on the offer sheet.

## Using the app

1. Sign in with the shared password.
2. **Open a sample**, **upload files**, or **paste copy**. One ad is reviewed
   straight away. A batch (several files, a spreadsheet, an email with
   attachments) lists its ads in the sidebar, with **Review all**.
3. Read the results, grouped by tier:
   - findings: rule findings first, then AI findings with verified evidence;
   - requests for evidence;
   - AI flags for your judgment;
   - "no issue" results, collapsed.

   **Confirm** or **Dismiss** each one; a dismissal needs a reason. If the
   AI raised a point on the same words as a rule finding, it appears under
   that finding as "AI also noted on these words" (never hidden), and you
   can add it to the request.
4. Copy the **revision request**. It includes findings and evidence requests
   you didn't dismiss, plus AI flags and "also noted" points you added.
5. Optionally **Draft a rewrite** (see below), and **Apply** it as the next
   revision if you agree with it.
6. Edit the ad's paragraphs, their roles, or its offer and date, then
   **Re-review as revision N**. The screen shows what cleared, what's still
   open, and what's new.
7. The **coverage panel** lists:
   - which rules ran;
   - which rules had nothing to check;
   - whether the AI open review ran;
   - this ad's limits (transcribed text, excerpt, unread parts);
   - what the tool never checks.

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

Drafts are on demand and never applied automatically. On the recorded
samples, 7 of 7 drafts passed on the first try.

**The brief's demo** ("Brief demo: affiliate card headline"):

| Step | Change | Result |
|---|---|---|
| Original | — | Scope finding + missing follow-on APR |
| Revision 2 | Headline → "Pay 0% intro APR on new purchases for 12 months." | Scope clears |
| Revision 3 | Append "After that, a 19.99%–27.99% variable purchase APR applies." | Both clear |
| Alternative | Keep the copy, set the campaign date to 2027-02-01 | Checked against offer v2: the scope finding clears. The AI then notes that v2 covers only transfers made within 60 days of opening |

**Cache and limits:**
- An identical request reuses a recorded or earlier answer, labeled "cached
  result". The samples and the demo sequence open instantly and cost nothing.
- Any edit makes a live call.
- Live reviews are capped at 25 per browser session and 300 per day. Past a
  cap, cached results still work.
- Everything (ads, decisions, counts) is in memory and resets when the app
  restarts. The audit log arrives in Stage 6.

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
```

## Configuration

Secrets are read from `.streamlit/secrets.toml` locally (git-ignored), or from
the app's **Secrets** settings on Streamlit Community Cloud. Credentials never
go in version control.

| Name | Purpose |
|---|---|
| `APP_PASSWORD` | Shared password that gates the whole app. If it's unset, the app stays locked. |
| `ANTHROPIC_API_KEY` | Server-side key for the model steps: segmentation, extraction, open review (from Stage 3). |

## Deploy (Streamlit Community Cloud)

1. Go to share.streamlit.io, select **Create app**, and pick this repo, branch
   `main`, with main file `streamlit_app.py`.
2. Under **Advanced settings**, choose Python **3.12** and paste the secrets
   above in TOML format.
3. Deploy. Open the URL in a private window, check that the password prompt
   appears, then sign in and confirm the deployment check.
