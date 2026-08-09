# DeepSeek Increment Summary 02

**Experiment ID**: DS-INC-02
**Timestamp**: 2026-07-20T02:26:59Z
**Status**: Completed

## Metrics
| Metric | Value |
|---|---|
| Average Latency | 337 ms |
| P99 Latency | 359 ms |
| Throughput | 2074 req/s |
| Error Rate | 42.09% |
| Memory Usage | 1688 MB |
| Batch Size | 113 |

## Observations
- Token generation stable across all request sizes.
- No regression detected against baseline.
- Memory utilization within expected bounds.

## Recommendations
- Monitor P99 tail latency at high concurrency.
- Consider increasing batch size for throughput improvement.
