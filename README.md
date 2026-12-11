# odoo-sizer

Stop guessing how big your Odoo server should be. `odoo-sizer` benchmarks a server, replays realistic
website traffic against it, and tells you how many vCPU, how much RAM and disk you need for your target load.
It also suggests `odoo.conf` and PostgreSQL settings and writes a Markdown report.

```
odoo-sizer run --site https://staging.example.com --users 300 --ssh root@staging-server
```

![odoo-sizer logplan demo](docs/demo.gif)

*Real output of `odoo-sizer logplan` on a small synthetic log. Regenerate with `scripts/make-demo-gif.py`.*

What happens, with no manual steps:

1. **Benchmark**: single-core and multi-core CPU score of the machine you run it on.
2. **Load test**: virtual visitors (own cookies, 5-25 pages each) are added or removed automatically
   until server CPU holds at about 75%. Only GET requests are sent, so no orders or records are created.
3. **Sizing**: vCPU = target req/s / (req/s per core used) / 0.70. RAM is the larger of a rule of thumb
   (Odoo workers = 2 x vCPU + 1, about 0.32 GB per worker) and the measured usage scaled to the new size, plus 30% headroom.
4. **Report**: `report.md` with the recommendation, warnings, measured numbers, config suggestions and optional cost comparison.

## Install

```
pip install odoo-sizer        # once published; until then:
pip install -e .
```

Python 3.10+. The load test reads CPU and RAM from `/proc`, so the server under test must be Linux
(use `--ssh user@server` when you run the tool from another machine; key-based login required).

## Usage

```
odoo-sizer bench                                   # CPU benchmark of this machine
odoo-sizer load --site https://host --ssh root@host   # adaptive load test -> results.json
odoo-sizer plan odoo-sizer-.../results.json --users 500 --data-gb 80
odoo-sizer run  --site https://host --users 500       # all of the above
odoo-sizer profiles                                # list application profiles
```

**Use real traffic.** Pass an nginx/Apache access log from a busy day and the tool replays those real pages
and learns your peak requests per second:

```
odoo-sizer run --site https://host,/path/to/access.log --ssh root@host
```

With a log, `--users` is optional: the sale or peak day rate in the log becomes the sizing target.

**Cost comparison** (prices are yours, nothing is built in):

```
odoo-sizer plan results.json --users 500 \
  --price-vcpu 9 --price-ram-gb 3 --price-disk-gb 0.1 --onprem-capex 6000 --onprem-monthly 80
```

## Example: sizing input from a real access log

`logplan` on one day's log from a busy Odoo e-commerce site (8 vCPU server). It read the rotated, compressed log
in 20 seconds at lowest CPU and disk priority and sent no traffic to the site:

```
$ nice -n 19 ionice -c3 odoo-sizer logplan /var/log/nginx/odoo.access.log.14.gz
Page requests: 8530984 over 1440 active minutes
Average 98.74 req/s, 95th-percentile minute 176.07 req/s, peak 222.42 req/s (minute 27/Nov/2026:07:26)
```

Logs can be plain files, `.gz` files, or `-` for stdin (`zcat a.gz b.gz | odoo-sizer logplan -`).
See [docs/sample-report.md](docs/sample-report.md) for what a full report looks like (format demo, not real data).

With Docker (no Python install needed):

```
docker build -t odoo-sizer .
docker run --rm -v /var/log/nginx:/data:ro odoo-sizer logplan /data/odoo.access.log.14.gz
```

The count includes every non-static GET that returned 2xx/3xx, so crawlers and AJAX calls inflate it. Treat the
peak as an upper bound on page views.

## Safety

**Do not load-test production.** The load test sends real traffic and can slow or break a live site. Use a
restored copy of your data, with outgoing mail, payment providers and scheduled actions disabled. Only GET
requests are sent, but a few GET URLs in any app can have side effects.

Built-in guard rails:

- **Safe limits by default:** 200 visitors, 100 req/s, 60% CPU target, back off at 1% errors or p95 above 4 s.
  Pass `--no-safe` for the high limits, or set any limit yourself.
- **Typed confirmation:** before any traffic, you must type the target host name. Public-looking hosts get an
  extra warning. `--yes` skips this for test copies and CI.
- **Idle check:** the tool refuses to start if the server is already above 40% CPU with no load from us, which
  usually means real users are on it. `--force` skips this check.
- **Automatic back-off:** load drops when errors or latency pass your limits, and when free RAM falls below 8%.

**Production-safe mode:** `odoo-sizer logplan access.log` reads an access log and reports your average and peak
requests per second without sending any traffic. Add `--rps-per-core N` (measured earlier on a test copy)
to get a vCPU/RAM estimate. That estimate is labelled low confidence because the throughput is assumed.

## Limits

- It sizes for website and read traffic. Heavy back-office work (reports, imports, accounting runs) is not simulated.
- The result is an estimate from a rule-based model. Validate it with a final run on the sized server.
- The CPU benchmark is a relative score. Do not compare it with other tools.

## Add an application profile

A profile defines how to crawl the app, how much RAM it needs and which config to suggest. See
`src/odoo_sizer/profiles.py` (`OdooProfile` is a 40-line example) and register yours under the
`odoo_sizer.profiles` entry point. Profiles for ERPNext, Django, WordPress and others are welcome.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Real-world results (hardware, Odoo version, measured vs. predicted)
are the most useful contribution, because they let us tune the model.

## Releasing (maintainers)

Pushing a tag such as `v0.1.0` runs `.github/workflows/release.yml`: it tests, builds, publishes to PyPI and
creates a GitHub release with notes.

One-time setup:

1. Create the GitHub repo and run `scripts/init-repo.sh git@github.com:YOU/odoo-sizer.git`.
2. On pypi.org, add a *trusted publisher* for the project: owner = your GitHub user, repository = `odoo-sizer`,
   workflow = `release.yml`, environment = `pypi`. No API token is stored anywhere.
3. In GitHub, create an environment named `pypi`.
4. Bump `version` in `pyproject.toml` and `src/odoo_sizer/__init__.py`, commit, then `git tag v0.1.0 && git push origin v0.1.0`.

## License

MIT
