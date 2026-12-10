### Results on the `test2` split (dataset v1, tolerance 0.05)

| Metric | adaptive | adaptive_no_escalation | adaptive_no_estimator | adaptive_untuned | adaptive_x | cascade_only | fixed_full | fixed_small |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| n | 80 | 80 | 80 | 80 | 80 | 80 | 80 | 80 |
| Task success | 0.938 | 0.912 | 0.950 | 0.938 | 0.938 | 0.938 | 0.975 | 0.875 |
| Groundedness (rag+synthesis) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Route accuracy | 0.975 | 0.975 | 0.900 | 0.963 | 0.975 | 0.850 | 0.925 | 0.925 |
| Error rate | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| Mean latency ms | 1887 | 1631 | 1706 | 1913 | 2707 | 2140 | 4644 | 1900 |
| P50 latency ms | 1397 | 1239 | 1271 | 1331 | 2065 | 1502 | 4282 | 1913 |
| P95 latency ms | 5346 | 5787 | 4287 | 5323 | 7694 | 4223 | 8041 | 2826 |
| Mean tokens | 353 | 308 | 541 | 383 | 413 | 579 | 819 | 414 |
| Mean cost USD | 0.00028 | 0.00019 | 0.00039 | 0.00037 | 0.00024 | 0.00053 | 0.00238 | 0.00007 |
| Unknown-cost requests | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Model calls | 1.18 | 1.07 | 1.24 | 1.27 | 1.34 | 1.40 | 2.00 | 1.00 |
| Escalation rate | 0.100 | 0.000 | 0.237 | 0.200 | 0.100 | 0.400 | 0.000 | 0.000 |

Adaptive vs `fixed_full` (improvement %, positive = adaptive better): success -3.8, mean latency 59.4, mean cost 88.3

Adaptive vs `fixed_small` (improvement %, positive = adaptive better): success 7.1, mean latency 0.7, mean cost -319.6

Adaptive vs `cascade_only` (improvement %, positive = adaptive better): success 0.0, mean latency 11.8, mean cost 47.2
