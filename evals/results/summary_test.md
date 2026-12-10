### Results on the `test` split (dataset v1, tolerance 0.05)

| Metric | adaptive | adaptive_no_escalation | adaptive_no_estimator | adaptive_untuned | adaptive_x | cascade_only | fixed_full | fixed_small |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| n | 40 | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| Task success | 0.975 | 0.950 | 0.975 | 0.975 | 0.975 | 0.975 | 0.975 | 0.925 |
| Groundedness (rag+synthesis) | 0.900 | 0.750 | 0.900 | 0.900 | 0.800 | 0.850 | 0.850 | 0.800 |
| Route accuracy | 1.000 | 1.000 | 0.525 | 1.000 | 1.000 | 0.525 | 0.525 | 0.525 |
| Error rate | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| Mean latency ms | 1565 | 1495 | 1617 | 1665 | 2552 | 2135 | 4333 | 2329 |
| P50 latency ms | 1116 | 1134 | 1255 | 1138 | 1887 | 1913 | 4007 | 1971 |
| P95 latency ms | 9791 | 8251 | 3650 | 8806 | 10911 | 4132 | 6317 | 4791 |
| Mean tokens | 252 | 227 | 475 | 280 | 377 | 565 | 792 | 399 |
| Mean cost USD | 0.00038 | 0.00033 | 0.00022 | 0.00046 | 0.00033 | 0.00046 | 0.00226 | 0.00006 |
| Unknown-cost requests | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Model calls | 0.90 | 0.85 | 1.15 | 0.97 | 1.23 | 1.43 | 2.00 | 1.00 |
| Escalation rate | 0.050 | 0.000 | 0.150 | 0.125 | 0.075 | 0.425 | 0.000 | 0.000 |

Adaptive vs `fixed_full` (improvement %, positive = adaptive better): success 0.0, mean latency 63.9, mean cost 83.2

Adaptive vs `fixed_small` (improvement %, positive = adaptive better): success 5.4, mean latency 32.8, mean cost -510.3

Adaptive vs `cascade_only` (improvement %, positive = adaptive better): success 0.0, mean latency 26.7, mean cost 18.1
