# Evaluation dataset

36 synthetic ads for measuring the reviewer (Stage 8), with reference labels
kept in a separate file so nothing under test can see them.

| File | What it holds |
|---|---|
| `ads.yaml` | The ads: 12 families × 3 variants, with the offer, channel, campaign date, and delivery format of each |
| `labels.yaml` | The reference labels (see below) |
| `files/` | Each ad rendered in its delivery format (`make_dataset.py` regenerates them) |
| `holdout.lock` | A sha256 fingerprint of the holdout ads and labels |

**Families.** Each family is one theme across three variants: usually one with
a problem, a fixed version, and a harder variant (true wording that looks risky,
or a different kind of problem). Themes cover all three products:
- **cards:** promotion scope, follow-on APR placement, the "intro" label,
  rewards, the 60-day transfer condition;
- **loans:** rate floor, fee claims, full proceeds, funding speed, amounts and
  terms;
- **mortgages:** approval language, credit-check claims.

The wording is new; none of it is copied from the test scenarios.

**Formats.** txt, html, docx, pptx, PDF, scanned PDF, png, email (.eml), and
spreadsheet rows (one sheet per split, with metadata columns).
- Images and the scanned PDF are read by transcription.
- Everything else is read exactly. A test reads each exact file back and checks
  that every labeled phrase survives.

**Labels.** For each ad:
- **expect:** what a careful reviewer must raise, either a *problem* (a
  finding) or a *question* (needs proof or information). Each one names the
  words it points at, and its basis is one of:
  - a rule plus an offer-sheet fact that contradicts the ad;
  - a rule plus a fact the offer sheet *doesn't* have (questions only);
  - a placement or labeling rule.
- **also_ok:** defensible extra catches. They aren't required, and they don't
  count as false alarms.
- **clean:** true claims. Raising one as a problem is a false alarm.

`clearpath.dataset.validate()` checks every label against its ad and the offer
in effect on the campaign date: the quote is in the ad, the rule exists and
covers the product, the cited fact holds the cited value, and a "missing" fact
really is missing. The test suite runs it.

**Split.** It's by family, so no theme is on both sides:
- 8 families (24 ads) for development;
- 4 families (12 ads, all three products) held out.

The holdout is frozen: `test_the_holdout_is_frozen` fails if any holdout ad or
label changes. It's run once, in the final evaluation, after prompts and
settings are fixed.

**Who wrote the labels.** The agent (Claude) wrote all of them. The holdout
labels are to be spot-checked by the project owner, and the main README says
which labels were reviewed by a person.
