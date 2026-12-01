# Demo uploads

Seven files to try the full pipeline on, in the formats marketing teams and
affiliates actually send. All the ads are synthetic. Download them one by
one, or all at once as [`demo-uploads.zip`](demo-uploads.zip).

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

| File | Format | What it shows |
|---|---|---|
| `01-landing-page.html` | Web page | **3 problems.** "Move your balances…" implies balance transfers get 0%, but the promotion covers purchases only. The APR that applies afterwards isn't properly stated: it's in a footnote. "Earn 2% cash back" is caught by the AI and checked against the offer, which has no rewards. **Fix it for me** falls back to suggested fixes: the honest rewrite needs a statement the rules can't verify, so it isn't offered. |
| `02-email-with-attachment.eml` | Email + Word attachment | Becomes **two ads**. The email's subject, "You're pre-approved…", is approval language on a card that isn't pre-approved (**Fix it for me** rewrites it to "See if you prequalify…"). The attached terms summary is accurate and arrives **ready to approve**. |
| `03-social-banner.png` | Image | **Read by AI** (labeled as transcribed). 3 problems: 15 months instead of 12, no "intro" next to the rate, no follow-on APR. A question: "Apply in minutes" needs proof. **Fix it for me** passes. |
| `04-brochure.pdf` | PDF | Accurate. **Nothing found**, ready to approve. |
| `05-scanned-flyer.pdf` | Scanned PDF (no text layer) | **Read by AI.** A 0% promotion on balance transfers, but the offer's promotion covers purchases only. |
| `06-partner-slide.pptx` | PowerPoint | "No fees, ever", but balance transfers carry a 3% fee. **Fix it for me** changes it to "No annual fee". |
| `07-campaign-variations.xlsx` | Spreadsheet, 8 rows | **8 ads at once**, across cards, loans, and mortgages, each row with its own offer: 3 accurate (ready to approve); an 18-month promotion with no follow-on APR; loan rates "from 5.99%" (the floor is 7.99%); "No fees" on a loan with an origination fee; "money the same day" (proof needed); "you're approved" on a mortgage prequalification. |

Then switch to **I'm reviewing ads** to see them in the queue (after pressing
**Submit for review**), approve the ready ones in one click, and send the rest
back with the prefilled message.
