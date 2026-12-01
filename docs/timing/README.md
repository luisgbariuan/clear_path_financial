# Timing study: reviewer minutes per correctly reviewed ad

A small, real measurement of the business metric: how long a reviewer takes to
reach a correct decision on an ad, with the tool versus the way the team works
today. Twelve development ads in two matched sets of six (one ad from each of
six families per set).

**Before you start:** don't look at `data/eval/labels.yaml`. Use a timer.

## Set A: with the tool (do this first)

1. Open the deployed app, sign in, and press **I'm submitting an ad**, then
   **Upload files**.
2. For each ad below, upload its file from `data/eval/files/`. Set the offer,
   channel, and campaign date as listed, then press **Check**.

   | Ad | File | Offer | Channel | Campaign date |
   |---|---|---|---|---|
   | f01-a | f01-a.html | CARD-MAIN | Landing page | 2026-12-01 |
   | f02-c | f02-c.eml | CARD-MAIN | Email | 2026-12-01 |
   | f04-c | f04-c.pptx | CARD-MAIN | Affiliate | 2026-12-01 |
   | f06-b | f06-b.html | LOAN-PERSONAL | Landing page | 2026-12-01 |
   | f08-a | f08-a.txt | LOAN-PERSONAL | Landing page | 2026-12-01 |
   | f11-b | f11-b.html | MORTGAGE-PREQUAL | Landing page | 2026-12-01 |

3. Start the timer when the results appear. Stop it when you've decided
   **approve** or **changes** (as you would in the queue). Record the
   minutes and your decision in `results.csv`, plus a few words on the issues
   you'd raise.

## Set B: by hand (do this second)

Use `by-hand-packet.md`: the six ads, the offer facts, and the rules. Review
each ad without the tool, timing from first read to decision. Record the
results the same way.

## Scoring

```bash
python scripts/timing_study.py score docs/timing/results.csv
```

A decision is correct when it matches the labels: any expected problem or
question means **changes**; nothing expected means **approve**. The report
gives the median minutes, decisions correct, and **minutes per correctly
reviewed ad** for each set.

**Caveats to state with the result:**
- n = 6 per set;
- the reviewer is the developer, not a compliance professional;
- the ads are synthetic dev ads;
- the tool set goes first, so learning favors the by-hand set (conservative);
- in production, the tool's check happens before a reviewer ever opens the
  ad, so wait time is excluded here.
