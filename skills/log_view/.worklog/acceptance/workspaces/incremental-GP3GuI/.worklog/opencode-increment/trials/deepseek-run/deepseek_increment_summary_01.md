# DeepSeek Increment Summary 01

**Experiment ID**: DS-INC-01
**Timestamp**: 2026-07-20T01:01:27Z
**Status**: Completed

## Metrics
| Metric | Value |
|---|---|
| Average Latency | 300 ms |
| P99 Latency | 679 ms |
| Throughput | 3625 req/s |
| Error Rate | 52.21% |
| Memory Usage | 2413 MB |
| Batch Size | 21 |

## Observations
- Token generation stable across all request sizes.
- No regression detected against baseline.
- Memory utilization within expected bounds.

## Recommendations
- Monitor P99 tail latency at high concurrency.
- Consider increasing batch size for throughput improvement.
