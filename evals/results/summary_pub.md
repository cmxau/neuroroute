### Results on the `pub` split (dataset v1, tolerance 0.05)

| Metric | adaptive | adaptive_x | fixed_full | fixed_small |
|---|---:|---:|---:|---:|
| n | 100 | 100 | 100 | 100 |
| Task success | 0.860 | 0.920 | 0.910 | 0.910 |
| Groundedness (rag+synthesis) | n/a | n/a | n/a | n/a |
| Route accuracy | 1.000 | 1.000 | 1.000 | 1.000 |
| Error rate | 0.000 | 0.000 | 0.000 | 0.000 |
| Mean latency ms | 3454 | 3664 | 7520 | 2217 |
| P50 latency ms | 3103 | 3582 | 6221 | 2219 |
| P95 latency ms | 6539 | 6049 | 13405 | 3387 |
| Mean tokens | 328 | 412 | 803 | 387 |
| Mean cost USD | 0.00015 | 0.00013 | 0.00261 | 0.00007 |
| Unknown-cost requests | 0 | 0 | 0 | 0 |
| Model calls | 1.52 | 1.87 | 2.00 | 1.00 |
| Escalation rate | 0.020 | 0.020 | 0.000 | 0.000 |

Adaptive vs `fixed_full` (improvement %, positive = adaptive better): success -5.5, mean latency 54.1, mean cost 94.3

Adaptive vs `fixed_small` (improvement %, positive = adaptive better): success -5.5, mean latency -55.8, mean cost -112.3
