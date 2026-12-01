# Demo uploads

Seven files to try the full pipeline on, made to look like what marketing
teams and affiliate partners actually send: a landing page, a promotional
email with a Word attachment, a social media banner, a designed brochure, a
scanned flyer, a partner slide, and a campaign tracker spreadsheet. Download
them one by one, or all at once as [`demo-uploads.zip`](demo-uploads.zip).

Everything is synthetic. ClearPath Financial is fictional, and
`clearpath.example` can never be a real web address.

## How to use them

1. Open the app, sign in, and press **I'm submitting an ad**.
2. Choose **Upload files** and drop in one file, or several at once.
3. **Leave the settings as they are** (CARD-MAIN, Affiliate, Whole ad,
   2026-12-01). The single files are all card ads. The spreadsheet carries
   loan and mortgage ads, and each row says which offer it's for.
4. Press **Check**. A batch lists its ads; press **Check all**.

These exact files have been reviewed before, so results appear instantly and
cost nothing. Editing an ad makes a live check.

## What to expect

| File | What it is | What the check finds |
|---|---|---|
| `01-landing-page.html` | Card landing page | **4 problems.** "Move your balances…" implies balance transfers get 0%, but the promotion covers purchases only. The APR after the promotion is only in a footnote. Two are caught by the AI and checked against the offer: "Earn 2% cash back" (the card has no rewards), and "Say goodbye to high-interest card debt" (transfers carry a 19.99%–27.99% APR and a 3% fee). Also one question: "Use it anywhere cards are accepted" needs proof. |
| `02-email-with-attachment.eml` | Promotional email with a Word attachment | Becomes **two ads**. The email's subject, "You're pre-approved…", is approval language for a card nobody is pre-approved for. **Fix it for me** rewrites it to "See if you prequalify…". The attached key-terms sheet is accurate and arrives **ready to approve**. |
| `03-social-banner.png` | Social media banner (image) | **Read by AI**, and labeled as transcribed. 3 problems: 15 months instead of 12, no "intro" next to the rate, and no APR for after the promotion. A question: "Apply in minutes" needs proof. **Fix it for me** passes. |
| `04-brochure.pdf` | Designed one-page brochure | Accurate. **Nothing found**, ready to approve. |
| `05-scanned-flyer.pdf` | Printed flyer, scanned (no text layer) | **Read by AI.** A 0% promotion on balance transfers, but the offer's promotion covers purchases only. **Fix it for me** passes. |
| `06-partner-slide.pptx` | Partner briefing slide | "No fees, ever", but balance transfers carry a 3% fee. **Fix it for me** changes it to "No annual fee. 3% balance transfer fee applies." |
| `07-campaign-variations.xlsx` | Campaign tracker, 8 ads | **8 ads at once**, across cards, loans, and mortgages, each row with its own offer: 2 accurate (ready to approve); 1 that passes every rule but goes to a full review, because the AI points out that "No application fee" sits beside an origination fee the ad doesn't mention; an 18-month promotion with no follow-on APR; loan rates "from 5.99%" (the floor is 7.99%); "No fees" on a loan with an origination fee; "money the same day you apply" (proof needed); "you're approved" on a mortgage prequalification. |

**About "Fix it for me":** on the landing page and the mortgage row, it shows
suggested fixes instead of a rewrite. That's deliberate. A rewrite is offered
only if it passes the same check as any ad, and the honest rewrite there would
need a statement the rules can't verify.

Then switch to **I'm reviewing ads** to see them in the queue (after pressing
**Submit for review**). Approve the ready ones in one click, and send the rest
back with the prefilled message.
