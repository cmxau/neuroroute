### Results on the `pubdev` split (dataset v1, tolerance 0.05)

| Metric | adaptive | adaptive_x | fixed_full | fixed_small |
|---|---:|---:|---:|---:|
| n | 20 | 20 | 20 | 20 |
| Task success | 0.850 | 0.850 | 0.850 | 0.850 |
| Groundedness (rag+synthesis) | n/a | n/a | n/a | n/a |
| Route accuracy | 1.000 | 1.000 | 1.000 | 1.000 |
| Error rate | 0.000 | 0.000 | 0.000 | 0.000 |
| Mean latency ms | 3371 | 4286 | 8284 | 1790 |
| P50 latency ms | 2952 | 4064 | 7178 | 1491 |
| P95 latency ms | 13122 | 11084 | 16976 | 4409 |
| Mean tokens | 334 | 573 | 781 | 387 |
| Mean cost USD | 0.00034 | 0.00030 | 0.00260 | 0.00008 |
| Unknown-cost requests | 0 | 0 | 0 | 0 |
| Model calls | 1.55 | 2.55 | 2.00 | 1.00 |
| Escalation rate | 0.050 | 0.050 | 0.000 | 0.000 |

Adaptive vs `fixed_full` (improvement %, positive = adaptive better): success 0.0, mean latency 59.3, mean cost 86.8

Adaptive vs `fixed_small` (improvement %, positive = adaptive better): success 0.0, mean latency -88.4, mean cost -352.5
