# Stability: the development ads, run again

24 ads · 12 required problems · 3 required questions · 11 ads with nothing to find · config `18984d875099353c`

Measured live on 2026-11-30 with `python -m clearpath.evaluate --stability 3`. Live answers are not recorded, so rerunning it costs money and gives different numbers.

| Run | Tool: problems | questions | wrong severity | false alarms on true claims | other unlabeled | clean ads ready to approve | Single prompt: problems | questions | false alarms | other unlabeled |
|---|---|---|---|---|---|---|---|---|---|---|
| Recorded | 12 | 2 | 1 | 1 | 1 | 9 | 12 | 3 | 0 | 1 |
| Live 1 | 12 | 3 | 0 | 0 | 1 | 10 | 12 | 2 | 0 | 1 |
| Live 2 | 12 | 3 | 0 | 1 | 1 | 8 | 12 | 2 | 0 | 1 |
| Live 3 | 12 | 3 | 0 | 1 | 1 | 9 | 12 | 2 | 0 | 3 |

- Ads routed differently in at least one run (ready to approve vs. full review): **2 of 24** (f06-b, f08-b).
- Ads whose scored result changed in at least one run: tool **4 of 24** (f06-a, f06-b, f08-b, f09-a); single prompt **3 of 24** (f01-a, f02-c, f06-b).
