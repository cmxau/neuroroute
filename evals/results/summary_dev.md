### Results on the `dev` split (dataset v1, tolerance 0.05)

| Metric | adaptive | adaptive_no_escalation | adaptive_no_estimator | cascade_only | fixed_full | fixed_small |
|---|---:|---:|---:|---:|---:|---:|
| n | 40 | 40 | 40 | 40 | 40 | 40 |
| Task success | 0.950 | 0.950 | 0.950 | 0.925 | 0.950 | 0.875 |
| Groundedness (rag+synthesis) | 0.850 | 0.750 | 0.800 | 0.750 | 0.750 | 0.800 |
| Route accuracy | 1.000 | 1.000 | 0.575 | 0.575 | 0.550 | 0.550 |
| Error rate | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| Mean latency ms | 1456 | 2139 | 2292 | 2355 | 4589 | 1344 |
| P50 latency ms | 1150 | 1200 | 1628 | 1785 | 3924 | 1235 |
| P95 latency ms | 4613 | 10682 | 4688 | 4918 | 11528 | 2351 |
| Mean tokens | 256 | 229 | 539 | 523 | 759 | 383 |
| Mean cost USD | 0.00030 | 0.00024 | 0.00047 | 0.00046 | 0.00210 | 0.00006 |
| Unknown-cost requests | 0 | 0 | 0 | 0 | 0 | 0 |
| Model calls | 0.90 | 0.85 | 1.35 | 1.35 | 2.00 | 1.00 |
| Escalation rate | 0.050 | 0.000 | 0.350 | 0.350 | 0.000 | 0.000 |

Adaptive vs `fixed_full` (improvement %, positive = adaptive better): success 0.0, mean latency 68.3, mean cost 85.6

Adaptive vs `fixed_small` (improvement %, positive = adaptive better): success 8.6, mean latency -8.4, mean cost -426.9

Adaptive vs `cascade_only` (improvement %, positive = adaptive better): success 2.7, mean latency 38.2, mean cost 33.7
