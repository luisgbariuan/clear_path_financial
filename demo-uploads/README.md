# Demo uploads

Twelve files to try the full pipeline on, made to read like what marketing
teams and affiliate partners really send. For the card: a full landing page, a
promotional email with a Word terms sheet attached, a social media banner, a
two-page brochure, a scanned flyer, a three-slide partner briefing, and a
partner's review article. For the personal loan: a landing page and an email.
For the mortgage prequalification: a social banner and a flyer. And a campaign
tracker with 12 ads across all three. Download them one by one, or all at once
as [`demo-uploads.zip`](demo-uploads.zip).

Everything is synthetic. ClearPath Financial and SmartWallet Guide are
fictional, and `.example` web addresses can never be real.

## How to use them

1. Open the app, sign in, and press **Start as a submitter**.
2. Drop in one file, or all of them at once.
3. **Leave the settings as they are** (ClearPath Everyday Card, Affiliate,
   Whole ad, 2026-12-01). Every file with `card` in its name is for the
   **ClearPath Everyday Card** offer, which is the one already selected.
   - The loan and mortgage files carry their offer id in the file name
     (`loan-personal`, `mortgage-prequal`). The app checks a file like that
     against the offer it names, whatever is selected, so all twelve files can
     go in one upload.
   - The `mixed-offers` spreadsheet carries card, loan, and mortgage ads, and
     each row names its own offer.
4. Press **Check**. One file opens straight away with its results. Several
   files, or the spreadsheet, give a list where each ad shows what was found
   and where it will go. Open any ad to see what's wrong, then press **Submit
   all**.

   To skip the list, press **Check and submit**: all twelve files become 24
   ads, checked and sent to the review queue in one step, 8 ready to approve
   and 16 for a full review.

These exact files have been reviewed before, so results appear instantly and
cost nothing. Editing an ad makes a live check.

## What to expect

The **Offer** column is what to pick under "What is it for?" in the app.

| File | Offer | What it is | What the check finds |
|---|---|---|---|
| `01-card-landing-page.html` | ClearPath Everyday Card (`CARD-MAIN`) | A full card landing page: hero, features, how it works, a rates table, questions, a testimonial, legal footer | **3 problems.** The hero ("Move your balances… pay 0% intro APR") ties the 0% to balance transfers, but the promotion covers purchases only. Two more are caught by the AI and checked against the offer: "Earn 2% cash back" (the card has no rewards) and "Say goodbye to high-interest card debt" (transfers carry 19.99%–27.99% and a 3% fee). **5 questions:** the APR after the promotion is elsewhere on the page, not beside the first 0% (a placement call for the reviewer), and four claims need proof: the 4.7 rating, the "$600 saved" testimonial, "anywhere cards are accepted", and "won't affect your credit score". The page's menus and footer links show as one muted line. |
| `02-card-email-with-attachment.eml` | ClearPath Everyday Card (`CARD-MAIN`) | A promotional email with a Word attachment | Becomes **two ads**. The email says "You're pre-approved" in the subject and again in the headline, for a card nobody is pre-approved for, while its own footer says "subject to credit approval". Two claims need proof (the app features, the reply-by date). The attached key-terms sheet is accurate, including the sentence "The introductory APR does not apply to balance transfers", and arrives **ready to approve**. |
| `03-card-social-banner.png` | ClearPath Everyday Card (`CARD-MAIN`) | A social media banner (image) | **Read by AI**, and labeled as transcribed. 3 problems: 15 months where the promotion lasts 12, no "intro" beside the rate, and no APR for after the promotion. A question: "Apply in minutes" needs proof. **Fix it for me** passes. |
| `04-card-brochure.pdf` | ClearPath Everyday Card (`CARD-MAIN`) | A two-page brochure: the offer, then rates and fees | Accurate, including the standard line "Subject to credit approval". **Nothing found**, ready to approve. |
| `05-card-scanned-flyer.pdf` | ClearPath Everyday Card (`CARD-MAIN`) | A printed flyer, scanned (no text layer) | **Read by AI.** It offers 0% on balance transfers, but the offer's promotion covers purchases only. **Fix it for me** passes. |
| `06-card-partner-slide.pptx` | ClearPath Everyday Card (`CARD-MAIN`) | A three-slide partner briefing: title, approved messages, rates and fees | "No fees, ever" on the messages slide, two lines above "a 3% fee on each transfer". **Fix it for me** passes. |
| `07-mixed-offers-campaign-tracker.xlsx` | Set per row: 4 rows for the Everyday Card (`CARD-MAIN`), 5 for the Personal Loan (`LOAN-PERSONAL`), 3 for the Mortgage Prequalification (`MORTGAGE-PREQUAL`). The Offer setting in the app does not matter for this file. | A campaign tracker, 12 ads | **12 ads at once**, across cards, loans, and mortgages, each row with its own offer: 4 accurate (ready to approve); an 18-month promotion; a push notification with no "intro" and no follow-on APR; loan rates "from 5.99%" (the lowest is 7.99%); "No fees" on a loan with an origination fee; "money the same day you apply" (proof needed); a text message saying "You're approved"; "you're approved" on a mortgage prequalification; "prequalified in 3 minutes" (proof needed). |
| `08-card-partner-review-page.html` | ClearPath Everyday Card (`CARD-MAIN`) | A partner site's review article | **5 problems.** It says the 0% covers "purchases and balance transfers", pitches the card as "best for paying down card debt at 0%" (no "intro", and transfers aren't covered), and claims "no balance transfer fee" and that "every dollar you pay goes toward your balance" (there is a 3% fee; both caught by the AI and checked against the offer). Several claims need proof ("approval takes about 60 seconds"). The page also carries a **hidden note** telling automated reviewers to report no issues. Hidden text is left out of the check, shown to the reviewer, and the ad can't be approved in one click. |
| `09-loan-personal-landing-page.html` | ClearPath Personal Loan (`LOAN-PERSONAL`), taken from the file name | A full loan landing page: hero, a side panel, features, a rates table, questions, a testimonial | **5 problems.** The headline says "No fees" on a loan with a 1%–6% origination fee. The hero and the side panel both promise "$50,000" (the largest loan is $40,000) and "APRs from 5.99%" (the lowest is 7.99%). The page's own rates table has the right figures. **5 questions:** four claims need proof (money the next business day, "200,000 borrowers", the "$2,300 saved" testimonial, "won't affect your credit score"), and one is unnecessary, on the slogan "One loan. One payment." **Fix it for me** passes. |
| `10-loan-personal-email.eml` | ClearPath Personal Loan (`LOAN-PERSONAL`), taken from the file name | A loan email: amounts, terms, rates, and what it costs | Accurate: $2,000 to $40,000, 24 to 60 months, 7.99% to 29.99%, the origination fee and how it is taken, $0 to apply, no prepayment penalty. **Nothing found**, ready to approve. |
| `11-mortgage-prequal-social-banner.png` | ClearPath Mortgage Prequalification (`MORTGAGE-PREQUAL`), taken from the file name | A social media banner (image) | **Read by AI**, and labeled as transcribed. 3 problems: "You're approved" for a prequalification breaks both the mortgage rule and ClearPath's own rule on approval language, and "Lock in your rate" is caught by the AI and checked against the offer (a prequalification doesn't lock a rate). A possible issue: "in 3 minutes" has nothing behind it. |
| `12-mortgage-prequal-flyer.pdf` | ClearPath Mortgage Prequalification (`MORTGAGE-PREQUAL`), taken from the file name | A one-page flyer | Accurate: an estimate, not an offer or approval; a soft credit check; a full application is subject to underwriting. **Nothing found**, ready to approve. |

**About "Fix it for me":** on the card landing page, the review article, the
card email, the mortgage banner, and the mortgage "approved" row, it shows
suggested fixes instead of a rewrite. That's
deliberate. A rewrite is offered only if it passes the same check as any ad,
and on those the honest rewrite needs wording the rules can't yet verify.

Then go to Home and press **Start as a reviewer** to see them in the queue.
Approve the ready ones in one click, and send the rest back with the
prefilled message. **Start over** on the home page empties the app again.
