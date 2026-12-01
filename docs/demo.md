# Demo script (about 7 minutes)

The app starts empty. Everything below uses the twelve files in
`demo-uploads/` (download `demo-uploads/demo-uploads.zip`), whose results are
cached: instant and free. If the app has been asleep, the first page takes
about a minute to wake up.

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

## 2. A marketer uploads a batch (2 min)

1. Sign in, then **Start as a submitter**.
2. Drop in all twelve files and press **Check**. Leave the settings as they
   are. They become **24 ads**: each spreadsheet row and the email's
   attachment is its own ad.
   - Each ad shows what was found and where it will go: **8 ready to
     approve, 16 for a full review**.
   - The loan and mortgage files name their offer in the file name, so they
     are checked against the right offer in the same upload.
3. Open `06-card-partner-slide.pptx`. **1 problem to fix:** "No fees, ever",
   on a card with a 3% balance transfer fee.
   - The problem's number marks its words in the ad. **Why?** shows the rule
     and the offer fact behind it.
   - Press **Fix it for me**. The AI drafts new wording, and the draft is
     **re-checked like any ad** before it's shown, with the changed words
     marked. **Use this version** → nothing found.
4. **All my ads** → **Submit all 24**. They arrive routed: 9 ready to
   approve, 15 for a full review.

(**Check and submit** on the upload form does steps 2 and 4 in one click.)

## 3. The compliance reviewer (2.5 min)

1. Home → **Start as a reviewer**.
2. **Ready to approve**: nothing was found on these 9. Read the preview, then
   **Approve** in one click. The slide you just fixed is here.
3. **Needs a full review**: open `05-card-scanned-flyer.pdf`. It is a scan,
   so the text was typed out by AI and the original is shown above it to
   compare. It offers 0% on balance transfers; the promotion covers purchases
   only.
   - Press **Fix it for me**, then **Add to my message**.
   - **Request changes** (the filled button while anything is open). The
     message lists the problem and the checked wording.
   - (Optional: **Dismiss** a problem first. A dismissal needs a reason and
     is logged.)
4. Open `01-card-landing-page.html` for a long page: the original page above,
   three problems (two found by AI, with their evidence checked), and
   questions that need proof. `08-card-partner-review-page.html` carries a
   hidden note to automated reviewers: it is left out of the check, shown to
   the reviewer, and the ad can't be approved in one click.
5. **Audit log**: every step, with the offer, policy, and model versions in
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

- **Loans and mortgages:** `09-loan-personal-landing-page.html` has a
  headline that disagrees with its own rates table (no fees, $50,000, from
  5.99%), and `11-mortgage-prequal-social-banner.png` says "You're approved"
  for a prequalification. Their accurate twins, the loan email and the
  mortgage flyer, arrive ready to approve.
- **Editing by hand:** switch on **Edit** on any ad, change a paragraph, and
  **Check this version**. An edit is a live check (about 10 seconds).
- **The brief's example ad:** paste `Move your existing card debt to
  ClearPath and pay 0% intro APR for 12 months.` → 2 problems. Change it to
  purchases and add the APR after the promotion → nothing found. Or keep the
  copy and set the campaign date to 2027-02-01: it is checked against the
  next version of the offer, which covers transfers. These are live checks.
- **Starting over:** **Start over** on the home page (or in the menu at the
  top right) empties the queue and the audit log.
- **What I'd do next:**
  - let the rules read more of the offer's qualitative facts, to cut the
    unnecessary questions on long pages;
  - compare lower effort settings to shorten the wait on long pages;
  - teach the rules more offer facts, so more fixes can be verified;
  - add a database and single sign-on for production;
  - run a real timing study with the compliance team.
