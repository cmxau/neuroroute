### Results on the `dev2` split (dataset v1, tolerance 0.05)

| Metric | adaptive_no_escalation | adaptive_untuned | cascade_only | fixed_full | fixed_small |
|---|---:|---:|---:|---:|---:|
| n | 40 | 40 | 40 | 40 | 40 |
| Task success | 0.925 | 0.950 | 0.875 | 0.925 | 0.875 |
| Groundedness (rag+synthesis) | n/a | n/a | n/a | n/a | n/a |
| Route accuracy | 0.975 | 0.950 | 0.850 | 0.925 | 0.925 |
| Error rate | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| Mean latency ms | 1703 | 2577 | 2181 | 4619 | 1597 |
| P50 latency ms | 1284 | 2215 | 1463 | 4234 | 1490 |
| P95 latency ms | 8130 | 8730 | 5955 | 8271 | 3178 |
| Mean tokens | 307 | 405 | 582 | 835 | 431 |
| Mean cost USD | 0.00022 | 0.00046 | 0.00052 | 0.00241 | 0.00007 |
| Unknown-cost requests | 0 | 0 | 0 | 0 | 0 |
| Model calls | 1.05 | 1.25 | 1.35 | 2.00 | 1.00 |
| Escalation rate | 0.000 | 0.200 | 0.350 | 0.000 | 0.000 |
