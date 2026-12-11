> **Format demo only.** Generated from a short synthetic run against a local test web server, not a real Odoo.
> The numbers show what a report looks like. They are not a sizing for any real system, and the prices are made up.

# Capacity report (odoo)

Generated 2026-12-11 15:01 by odoo-sizer.

## Recommendation

| Resource | Recommended |
|---|---|
| vCPU | **2** |
| RAM | **6 GB** |
| Disk | **140 GB** |
| App workers | 5 |
| Confidence | low |

Sized to serve **30.0 requests/s** at about 70% CPU.

## Warnings

- CPU never reached the target band; the result is extrapolated from lighter load.
- Measured below 30% CPU. Raise --max-users or lower --think for a better estimate.
- 300 concurrent users exceeds the rule of thumb of 6 users per worker (30). Consider more vCPU or a separate database server.

## What was measured

- Server under test: 8 cores, 14.8 GB RAM
- Sites: https://demo.example.com
- Basis: stable (4 measurement windows)
- Average CPU: 21.1%   Concurrent visitors: ~37   Throughput: 161.33 req/s
- Latency: p50 0.002s, p95 0.003s, p99 0.004s   Errors: 0.0%
- Peak CPU 27.6%, lowest free RAM 22.7%
- Throughput per core used: 95.57 req/s

## Host benchmark

- 11th Gen Intel(R) Core(TM) i7-1165G7 @ 2.80GHz (8 logical CPUs)
- Single-core 52.7 MB/s, multi-core 273.2 MB/s

## Cost

- Cloud: 50.0 per month
- On-prem: 246.67 per month (over 36 months)

## Suggested configuration

`odoo.conf`

```ini
workers = 5
max_cron_threads = 1
limit_memory_soft = 2147483648
limit_memory_hard = 2684354560
limit_time_cpu = 600
limit_time_real = 1200
db_maxconn = 64
```

`postgresql.conf`

```ini
shared_buffers = 1GB
effective_cache_size = 3GB
max_connections = 100
```

## Method

GET-only traffic was replayed while the visitor count was adjusted to hold server CPU in a target band. vCPU = target req/s / (req/s per core used) / 0.70. RAM is the larger of a profile rule of thumb and the measured usage scaled to the new size, with 30% headroom. This is an estimate: validate it with a final test on the sized server.
