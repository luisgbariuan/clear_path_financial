# Sources

This lists every rule in [`data/policies.yaml`](../data/policies.yaml): the
provision it comes from, the link, the access date, and what the reviewer does
and does not encode from it. All sources were accessed **2026-11-30**. Regulatory
text was read on the CFPB's eRegulations pages (which include the official
interpretations) and on eCFR (current as of 2026-11-25).

These are engineering notes for a demo, not legal advice. Each rule is a
simplified, scoped version of the provision, limited to what can be checked from
ad text.

## Regulatory rules

### REG-ACTUAL-TERMS: Advertised terms must actually be available

| | |
|---|---|
| Provisions | 12 CFR 1026.16(a) (open-end credit, e.g. cards); 12 CFR 1026.24(a) (closed-end credit, e.g. personal loans) |
| Links | https://www.consumerfinance.gov/rules-policy/regulations/1026/16/ · https://www.consumerfinance.gov/rules-policy/regulations/1026/24/ |
| Accessed | 2026-11-30 |
| Key text | An ad that states specific credit terms "shall state only those terms that actually are or will be arranged or offered by the creditor." Comment 24(a)-1: a creditor "may not advertise a very low annual percentage rate that will not in fact be available at any time." |
| Encoded | Stated rates, fees, amounts, and terms are compared with the offer version in effect on the campaign date (check A). A promo's stated transaction scope is compared with what the offer covers (check B). |
| Not encoded | Whether a rate is available to a meaningful share of applicants in practice. |

### REG-PROMO-DISCLOSURE: Promotional APRs need their companion disclosures nearby

| | |
|---|---|
| Provisions | 12 CFR 1026.16(g)(3) and (g)(4); official interpretation comments 16(g)-2, 16(g)-3, 16(g)-4, 16(g)-5 |
| Links | https://www.consumerfinance.gov/rules-policy/regulations/1026/16/ · https://www.consumerfinance.gov/rules-policy/regulations/1026/interp-16/ |
| Accessed | 2026-11-30 |
| Key text | (g)(3): "intro" or "introductory" must be "in immediate proximity to each listing" of an introductory rate. Comment 16(g)-2: using it in the same phrase is deemed immediate proximity. (g)(4): when the promotion ends and the rate that applies afterward must appear "in a prominent location closely proximate to the first listing." Comment 16(g)-3: the same paragraph as the first listing is deemed closely proximate, and "Information disclosed in a footnote will not be considered" closely proximate. Comment 16(g)-5: the post-promotional rate may be a range. |
| Encoded | Check C. A promo APR claim must have "intro" in the same phrase, and the promo period plus the post-promo APR in the **same paragraph** as the first listing. Paragraph boundaries are preserved because every asset section is exactly one paragraph; multi-paragraph sections are rejected. Placement outcomes: same paragraph → no issue; only in a footnote → finding; anywhere else in the asset (e.g. the next paragraph of the same block) → reviewer judgment; absent → finding for a complete asset, needs evidence for an excerpt. |
| Not encoded | Visual prominence and type size, which comment 16(g)-4 uses to identify the "first listing" (a reviewer question). The (g)(5) exclusions for envelopes and linked banner ads. Deferred-interest offers under 1026.16(h). Comment 16(h)-1 confirms that a true 0% APR offer is a promotional rate under (g), not deferred interest. |

### REG-MORTGAGE-APPROVAL: Don't misstate approval status or likelihood

| | |
|---|---|
| Provisions | 12 CFR 1014.3(q) (Regulation N, Mortgage Acts and Practices – Advertising). Supporting: CFPB consumer explainer on prequalification vs. preapproval |
| Links | https://www.ecfr.gov/current/title-12/section-1014.3 · https://www.consumerfinance.gov/ask-cfpb/what-is-the-difference-between-pre-qualification-and-pre-approval-en-127/ |
| Accessed | 2026-11-30 |
| Key text | 1014.3(q) prohibits material misrepresentation of "The consumer's ability or likelihood to obtain any mortgage credit product… including… whether the consumer has been preapproved or guaranteed." The CFPB explainer: prequalification and preapproval letters "are not guaranteed loan offers" and are "based on certain assumptions." |
| Encoded | Check B. The process stage an ad claims (e.g. "approved") must not exceed the stage the product reaches (`stage_reached: prequalification`). |
| Not encoded | The underwriting list in `offers.yaml` is ClearPath internal policy. The CFPB page doesn't use the word "underwriting". |
| Assumption | Reg N applies to persons under FTC jurisdiction. ClearPath is assumed to be a non-bank. If it were a bank, the same claim would still be flagged as deceptive under UDAAP, with a different citation. |

### REG-DECEPTION: The ad's overall impression must not mislead

| | |
|---|---|
| Provisions | 12 U.S.C. 5531 and 5536(a)(1)(B) (Consumer Financial Protection Act, UDAAP); 15 U.S.C. 45(a)(1) (FTC Act §5). Interpretive: FTC Policy Statement on Deception (1983) |
| Links | https://www.govinfo.gov/link/uscode/12/5531?link-type=html · https://www.govinfo.gov/link/uscode/12/5536?link-type=html · https://www.govinfo.gov/link/uscode/15/45?link-type=html · https://www.ftc.gov/legal-library/browse/ftc-policy-statement-deception |
| Accessed | 2026-11-30 |
| Key text | 5536(a)(1)(B): it is unlawful for a covered person "to engage in any unfair, deceptive, or abusive act or practice." 45(a)(1): "unfair or deceptive acts or practices in or affecting commerce, are hereby declared unlawful." The FTC Policy Statement treats a practice as deceptive when a representation is likely to mislead a consumer acting reasonably and is material, judged by the net impression, including implied claims. |
| Encoded | No tier 1 check. This is the general standard the AI open review cites for issues no specific rule describes. A tier 2 finding under it must cite an offer fact that contradicts the ad, and code verifies that fact; otherwise the issue stays advisory (tier 3). |
| Not encoded | Unfairness and abusiveness. Materiality and the reasonable-consumer test are the reviewer's call; the tool only verifies the evidence. |

## Internal rules (synthetic ClearPath policy)

### CP-SUBSTANTIATION: Speed, odds, and performance claims need substantiation

| | |
|---|---|
| Source | ClearPath Marketing Policy (synthetic) |
| Inspired by | FTC Policy Statement on Deception (1983), https://www.ftc.gov/legal-library/browse/ftc-policy-statement-deception, accessed 2026-11-30. Real-world contrast: Discover Personal Loans says funds can be sent "as soon as the next business day", with stated conditions (https://www.discover.com/personal-loans/, accessed 2026-11-30). |
| Encoded | A decision-time, funding-time, approval-odds, credit-check, or benefit claim with no matching catalog fact produces a request for evidence, not a finding that the claim is false. This is also the **fallback rule**: any claim no other rule covers, including unrecognized ("other") claims, is routed here, so nothing extracted can bypass review. |

### CP-APPROVAL-LANGUAGE: No "guaranteed" or "pre-approved" unless it's a firm offer

| | |
|---|---|
| Source | ClearPath Marketing Policy (synthetic) |
| Inspired by | FTC v. Credit Karma, LLC: final order Jan 2023, $3M, over "pre-approved" and "90% odds" claims (https://www.ftc.gov/legal-library/browse/cases-proceedings/2023138-credit-karma-llc). FCRA definition of a "firm offer of credit", 15 U.S.C. 1681a(l) (https://www.govinfo.gov/link/uscode/15/1681a?link-type=html). Both accessed 2026-11-30. |
| Encoded | Approval-status language is a finding unless the offer is marked `firm_offer: true`. No current ClearPath offer is. |

## Deliberately out of scope

The same list is in `data/policies.yaml` (`not_checked:`), and the app shows
it on every review's coverage panel. A test keeps the two in step.

- Visual prominence and type size
- Triggering-term disclosures (12 CFR 1026.16(b), 1026.24(d))
- Deferred interest (12 CFR 1026.16(h))
- Fair lending in advertising (12 CFR 1002.4(b)); amended effective 2026-07-21, 91 FR 21620
- FCRA prescreen opt-out notices (15 U.S.C. 1681m(d), 12 CFR 1022.54)
- State licensing disclosures, CAN-SPAM, TCPA, and FTC Endorsement Guides; disclosures on affiliate pages
- Images, video, and audio beyond transcribed text
