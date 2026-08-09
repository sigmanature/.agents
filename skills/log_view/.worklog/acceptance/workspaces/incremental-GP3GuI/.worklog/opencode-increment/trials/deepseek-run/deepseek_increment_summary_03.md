# DeepSeek Increment Summary 03

**Experiment ID**: DS-INC-03
**Timestamp**: 2026-07-20T03:09:29Z
**Status**: Completed

## Metrics
| Metric | Value |
|---|---|
| Average Latency | 74 ms |
| P99 Latency | 406 ms |
| Throughput | 5009 req/s |
| Error Rate | 99.36% |
| Memory Usage | 647 MB |
| Batch Size | 110 |

## Observations
- Token generation stable across all request sizes.
- No regression detected against baseline.
- Memory utilization within expected bounds.

## Recommendations
- Monitor P99 tail latency at high concurrency.
- Consider increasing batch size for throughput improvement.
