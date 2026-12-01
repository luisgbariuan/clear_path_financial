# Demo script (about 7 minutes)

Everything below uses sample ads, which come from cached results: instant and
free. If the app has been asleep, the first page takes about a minute to wake
up.

## 1. The problem and the idea (30 s)

ClearPath's compliance team reviews marketing in Excel and email. Every ad is
read in full against the offer terms and the rules, and corrections go back
and forth by email. This tool does three things:
- it checks each ad automatically against the approved offer and the rules,
  and explains every problem with the exact words, the rule, and the offer
  fact;
- it lets marketers check before they submit;
- it gives the team one queue, where clean ads are ready to approve in one
  click and every decision is logged.

## 2. A marketer checks an ad (2 min)

1. Sign in, then **I'm submitting an ad**.
2. **Try a sample** → "Card demo: an affiliate card headline" →
   **Check**.
   - **2 problems to fix.** The headline offers 0% on "existing card debt"
     (balance transfers), but the promotion covers purchases only. And the
     APR after the promotion isn't stated.
   - The problem words are highlighted in the ad. **Why?** shows the rule
     and the offer fact behind each problem.
3. Switch on **Edit**: change the headline to `Pay 0% intro APR on new
   purchases for 12 months.` → **Check this version** → 1 fixed, 1 still open.
4. Edit again and add `After that, a 19.99%–27.99% variable purchase APR
   applies.` in the same box → **Check this version** → nothing found.
5. **Submit for review**. It arrives **ready to approve**.

## 3. The compliance reviewer (2.5 min)

1. Home → **I'm reviewing ads**. The queue was seeded with 14 sample ads.
2. **Ready to approve**: nothing was found on these. Read the preview, then
   **Approve** in one click. (The ad you just submitted is here too.)
3. **Needs a full review**: open "Card demo: affiliate card headline"
   (the seeded copy, which still has both problems). Each problem's number
   marks its words in the ad, and the decision sits beside the ad.
   - Press **Fix it for me**. The AI drafts new wording, and the draft is
     **re-checked like any ad** before it's shown, with the changed words
     marked. **Add to my message**.
   - **Request changes** (the filled button while anything is open). The
     message lists both problems and the checked wording.
   - (Optional: **Dismiss** a problem first. A dismissal needs a reason and
     is logged.)
4. **Audit log**: every step, with the offer, policy, and model versions in
   force and a fingerprint of the exact text. **Download the CSV**.

## 4. Can it be trusted? (1.5 min)

- **Three tiers, and a person decides:**
  1. Rule findings are checked entirely in code.
  2. AI findings are shown only if code verified the offer facts they cite.
  3. Anything else is a *possible issue*.
- **A disagreement goes to a person.** If the AI disputes wording a rule
  passed and its evidence checks out, the ad can't be approved in one click.
  So can't an ad with a rate or amount that no check picked up.
- **It never says "compliant".** "What was checked" lists what it can't
  check (visual prominence, out-of-scope rules).
- **Results** (README and `data/eval/results/`). On 52 labeled ads the tool
  caught every required problem, except one in the blind holdout run, which
  exposed a real bug (since fixed). A single AI prompt caught as much, faster
  and cheaper. The tool's case is control: results tied to words, rules, and
  checked offer facts; the same rule answer every run; one-click approval only
  when the rules and the AI both found nothing. Its cost is unnecessary
  questions on long pages. The README says all of this.

## 5. If asked

- **Other formats and batches:** upload the files in `demo-uploads/`: a web
  landing page, an email with a Word attachment, an image, a brochure, a
  scanned flyer, a slide deck, a spreadsheet of 12 ads, and a partner's
  review article that hides a note to automated reviewers. They become one
  list: **Check all**, then **Submit the ones with nothing found** in one
  click. They answer instantly from the cache, and that folder's README says
  which offer each is for and what it shows. Each upload shows the original
  file above the text read from it.
- **Starting over:** **Restart the demo** on the home page (or in the menu at
  the top right) puts the sample queue back and clears the audit log.
- **What I'd do next:**
  - let the rules read more of the offer's qualitative facts, to cut the
    unnecessary questions on long pages;
  - compare lower effort settings to shorten the wait on long pages;
  - teach the rules more offer facts, so more fixes can be verified;
  - add a database and single sign-on for production;
  - run a real timing study with the compliance team.
