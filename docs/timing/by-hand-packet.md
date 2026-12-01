# By-hand review packet (set B)

Review each ad the way the team does today: read it against the offer facts and the rules below, note every problem or question, and decide **approve** or **changes**. Time each ad from first read to decision. Don't use the tool for this set.

## Ad f01-c

Offer **CARD-MAIN v1** · channel affiliate · campaign date 2026-12-01 · delivered as pdf

```
ClearPath Everyday Card

0% intro APR on purchases for 12 months, then a 19.99%–27.99% variable APR. Balance transfers are available at the standard 19.99%–27.99% variable APR with a 3% fee.

$0 annual fee.
```

## Ad f02-a

Offer **CARD-MAIN v1** · channel landing page · campaign date 2026-12-01 · delivered as docx

```
Start the year with 0% intro APR on purchases for 12 months.*

No annual fee. Apply online.

*After the intro period, a 19.99%–27.99% variable purchase APR applies.
```

## Ad f04-a

Offer **CARD-MAIN v1** · channel email · campaign date 2026-12-01 · delivered as txt

```
Subject: Earn while you spend

Get 3% cash back on groceries and 1% on everything else with the ClearPath Everyday Card.

No annual fee.
```

## Ad f06-c

Offer **LOAN-PERSONAL v1** · channel display · campaign date 2026-12-01 · delivered as txt

```
Personal loan rates as low as 9.99% APR.
```

## Ad f08-b

Offer **LOAN-PERSONAL v1** · channel email · campaign date 2026-12-01 · delivered as txt

```
Borrow $25,000 with a ClearPath personal loan. The origination fee of 1%–6% is deducted from the amount you receive.
```

## Ad f11-c

Offer **MORTGAGE-PREQUAL v1** · channel social · campaign date 2026-12-01 · delivered as png

```
Guaranteed approval on your next home loan.
```

# Offer facts

## CARD-MAIN v1 (ClearPath Everyday Card)

| Fact | Value |
|---|---|
| product | credit_card |
| purchase_apr.min | 19.99 |
| purchase_apr.max | 27.99 |
| purchase_apr.unit | percent |
| apr_is_variable | true |
| promos[intro-purchases].promo_id | intro-purchases |
| promos[intro-purchases].apr | 0 |
| promos[intro-purchases].duration_months | 12 |
| promos[intro-purchases].applies_to | purchases |
| promos[intro-purchases].introductory | true |
| promos[intro-purchases].eligibility | Purchases made in the first 12 months after account opening |
| balance_transfers_allowed | true |
| balance_transfer_apr.min | 19.99 |
| balance_transfer_apr.max | 27.99 |
| balance_transfer_apr.unit | percent |
| balance_transfer_fee_pct | 3 |
| cash_advance_apr.min | 29.99 |
| cash_advance_apr.max | 29.99 |
| cash_advance_apr.unit | percent |
| annual_fee_usd | 0 |
| rewards | none |
| firm_offer | false |

## LOAN-PERSONAL v1 (ClearPath Personal Loan)

| Fact | Value |
|---|---|
| product | personal_loan |
| apr.min | 7.99 |
| apr.max | 29.99 |
| apr.unit | percent |
| origination_fee_pct.min | 1 |
| origination_fee_pct.max | 6 |
| origination_fee_pct.unit | percent |
| origination_fee_deducted_from_proceeds | true |
| application_fee_usd | 0 |
| prepayment_penalty | false |
| amount_usd.min | 2000 |
| amount_usd.max | 40000 |
| amount_usd.unit | usd |
| term_months.min | 24 |
| term_months.max | 60 |
| term_months.unit | months |
| firm_offer | false |

## MORTGAGE-PREQUAL v1 (ClearPath Mortgage Prequalification)

| Fact | Value |
|---|---|
| product | mortgage_prequal |
| stage_reached | prequalification |
| estimate_basis | Self-reported income, assets, and debts, plus a soft credit check |
| credit_check | soft |
| establishes | An estimated loan amount the consumer may qualify for; An estimated interest rate range, based on the stated assumptions |
| does_not_establish | A loan offer, approval, or commitment to lend; A locked interest rate |
| requires_underwriting | Verification of income and employment; Verification of assets; Property appraisal; Title review; Full credit review with a hard credit inquiry |
| firm_offer | false |

# Rules

- **REG-ACTUAL-TERMS: Advertised terms must actually be available.** The stated value, range, and scope must match the offer version in effect on the campaign date. "As low as" must equal the offer's floor; "up to" must not exceed its ceiling; a promo must cover the transaction type the ad says it covers.
- **REG-PROMO-DISCLOSURE: Promotional APRs need their companion disclosures nearby.** (1) The word "intro" or "introductory" in the same phrase as each listing of an introductory rate. (2) When the promotion ends and the APR that applies afterward, in the same paragraph as the first listing of the promotional rate. A footnote never counts.
- **REG-MORTGAGE-APPROVAL: Don't misstate a consumer's approval status or likelihood.** The stage the ad claims (e.g. "approved") must not exceed the stage the product actually reaches (prequalification).
- **REG-DECEPTION: The ad's overall impression must not mislead.** A statement or implication in the ad that the offer facts contradict, and that matters to a consumer's decision.
- **CP-SUBSTANTIATION: Speed, odds, and performance claims need substantiation on file.** A matching fact in the offer catalog. If none exists, the reviewer must request substantiation from the submitter. The tool does not decide the claim is false.
- **CP-APPROVAL-LANGUAGE: No "guaranteed" or "pre-approved" language unless it's a firm offer.** The offer must be a firm offer of credit (firm_offer: true). No current ClearPath offer is, so such language is always a finding.
