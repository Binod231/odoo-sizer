import argparse
import asyncio
import json
import multiprocessing
import os
import sys
import time

from . import __version__, costs, profiles, report, safety, sizing


def _add_load_args(p):
    p.add_argument("--site", action="append", required=True,
                   help="https://domain[,/path/access.log]  (repeat per site)")
    p.add_argument("--profile", default="odoo", help="odoo (default) or generic")
    p.add_argument("--ssh", default="", help="user@server to read CPU/RAM remotely (else this machine)")
    p.add_argument("--target-cpu", type=int, default=None, help="centre of the CPU band +/-5 (safe default 60)")
    p.add_argument("--duration", type=int, default=1800)
    p.add_argument("--interval", type=int, default=10)
    p.add_argument("--max-users", type=int, default=None, help="safe default 200")
    p.add_argument("--max-rps", type=int, default=None, help="safe default 100; 0 = no limit")
    p.add_argument("--think", type=float, default=1.0, help="pause scale between pages (lower = harder)")
    p.add_argument("--max-error-pct", type=float, default=None, help="back off above this (safe default 1)")
    p.add_argument("--max-p95", type=float, default=None, help="back off above this p95 seconds (safe default 4)")
    p.add_argument("--no-safe", action="store_true", help="use the high default limits (10000 visitors, 75%% CPU)")
    p.add_argument("--yes", action="store_true", help="skip the typed confirmation (test copies and CI only)")
    p.add_argument("--force", action="store_true", help="skip the check that the server is idle before starting")
    p.add_argument("--insecure", action="store_true", help="skip SSL certificate check")
    p.add_argument("--out", default=f"odoo-sizer-{time.strftime('%F_%H-%M-%S')}", help="results folder")


def _add_plan_args(p):
    p.add_argument("--users", type=int, default=0, help="peak concurrent users to support")
    p.add_argument("--rps", type=float, default=0, help="peak page requests/s (overrides --users)")
    p.add_argument("--rps-per-user", type=float, default=0.1, help="pages/s per concurrent user (default 0.1)")
    p.add_argument("--data-gb", type=float, default=50, help="database + files size today")
    p.add_argument("--price-vcpu", type=float, help="cloud price per vCPU per month")
    p.add_argument("--price-ram-gb", type=float, help="cloud price per GB RAM per month")
    p.add_argument("--price-disk-gb", type=float, help="cloud price per GB disk per month")
    p.add_argument("--onprem-capex", type=float, default=0.0)
    p.add_argument("--onprem-monthly", type=float, default=0.0)
    p.add_argument("--months", type=int, default=36)


def _make_plan(results, args):
    rps = args.rps or sizing.rps_from_users(args.users, args.rps_per_user) or results.get("old_peak_rps", 0)
    if not rps:
        sys.exit("Say what to size for: --users N, --rps R, or give an access log in the load test.")
    prof = profiles.get(results.get("profile", "odoo"))
    server = dict(results["server"], min_free_ram_pct=results["min_free_ram_pct"])
    plan = sizing.size(results["summary"], server, sizing.Target(rps=rps, users=args.users, data_gb=args.data_gb), prof)
    c = None
    if args.price_vcpu is not None and args.price_ram_gb is not None and args.price_disk_gb is not None:
        c = costs.compare(plan, args.price_vcpu, args.price_ram_gb, args.price_disk_gb,
                          args.onprem_capex, args.onprem_monthly, args.months)
    return plan, c, prof


def _write_report(results, args, out_dir):
    try:
        plan, c, prof = _make_plan(results, args)
    except ValueError as e:
        sys.exit(f"Cannot size: {e}")
    text = report.render(results, plan, prof.name, c)
    path = os.path.join(out_dir, "report.md")
    with open(path, "w") as f:
        f.write(text)
    print(f"\nRecommendation: {plan.vcpu} vCPU, {plan.ram_gb} GB RAM, {plan.disk_gb} GB disk "
          f"({plan.workers} workers, confidence {plan.confidence})")
    for w in plan.warnings:
        print(f"  warning: {w}")
    print(f"Report: {path}")


def _load(args):
    from .loadtest import LoadConfig, raise_open_file_limit, run_load
    lim = safety.resolve_limits(args)
    if not safety.confirm(args.site, lim, args.duration, args.ssh, yes=args.yes):
        sys.exit("Aborted. Nothing was sent.")
    nofile = raise_open_file_limit()
    if nofile is not None and nofile < lim["max_users"] + 500:
        print(f"WARNING: open-file limit is {nofile}; run 'ulimit -n 65535' for {lim['max_users']} visitors.")
    prof = profiles.get(args.profile)
    cfg = LoadConfig(sites=args.site, target_cpu=lim["target_cpu"], duration=args.duration, interval=args.interval,
                     max_users=lim["max_users"], max_rps=lim["max_rps"], think=args.think, ssh=args.ssh,
                     max_error_pct=lim["max_error_pct"], max_p95=lim["max_p95"], insecure=args.insecure,
                     out=args.out, force=args.force)
    try:
        results = asyncio.run(run_load(cfg, prof))
    except KeyboardInterrupt:
        sys.exit(1)
    results["profile"] = prof.name
    os.makedirs(args.out, exist_ok=True)
    return results


def _save(results, out_dir):
    with open(os.path.join(out_dir, "results.json"), "w") as f:
        json.dump(results, f, indent=2)


def cmd_bench(args):
    from .bench import run_benchmark
    b = run_benchmark(args.seconds)
    print(json.dumps(b, indent=2))


def cmd_load(args):
    results = _load(args)
    _save(results, args.out)
    print(f"\nSaved {os.path.join(args.out, 'results.json')}. Next: odoo-sizer plan {args.out}/results.json --users N")


def cmd_plan(args):
    with open(args.results) as f:
        results = json.load(f)
    out_dir = os.path.dirname(os.path.abspath(args.results))
    _write_report(results, args, out_dir)


def cmd_run(args):
    from .bench import run_benchmark
    results = {}
    if not args.skip_bench:
        print("Benchmarking this machine...")
        results["bench"] = run_benchmark(args.bench_seconds)
    results.update(_load(args))
    _save(results, args.out)
    _write_report(results, args, args.out)


def cmd_logplan(args):
    """Passive sizing from an access log. No traffic is sent, so it is safe on production logs."""
    from .loadtest import log_stats
    prof = profiles.get(args.profile)
    st = log_stats(args.log, prof.skip_prefixes)
    if not st["requests"]:
        sys.exit("No usable page requests found (expects nginx/Apache combined log format).")
    print(f"Page requests: {st['requests']} over {st['minutes']} active minutes")
    print(f"Average {st['avg_rps']} req/s, 95th-percentile minute {st['p95_minute_rps']} req/s, "
          f"peak {st['peak_rps']} req/s (minute {st['peak_minute']})")
    if not args.rps_per_core:
        print("\nTo turn this into vCPU/RAM, add --rps-per-core N (page req/s one core handles, "
              "from a test on a copy), or run a load test on a test copy.")
        return
    summary = {"basis": "assumed", "avg_cpu": 100.0, "avg_rps": args.rps_per_core, "p95": 0}
    target = sizing.Target(rps=st["peak_rps"] * args.peak_factor, users=args.users, data_gb=args.data_gb)
    try:
        plan = sizing.size(summary, {"cores": 1, "ram_gb": 0, "min_free_ram_pct": 100}, target, prof)
    except ValueError as e:
        sys.exit(f"Cannot size: {e}")
    print(f"\nEstimate for {plan.target_rps} req/s: {plan.vcpu} vCPU, {plan.ram_gb} GB RAM, {plan.disk_gb} GB disk "
          f"(confidence {plan.confidence})")
    for w in plan.warnings:
        print(f"  warning: {w}")


def cmd_profiles(_):
    for name, cls in sorted(profiles.available().items()):
        print(f"{name:10} {cls.description}")


def main(argv=None):
    multiprocessing.freeze_support()
    ap = argparse.ArgumentParser(prog="odoo-sizer", description="Benchmark, load test, size and report.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("bench", help="CPU benchmark of this machine")
    p.add_argument("--seconds", type=float, default=5)
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("load", help="adaptive load test; writes results.json")
    _add_load_args(p)
    p.set_defaults(fn=cmd_load)

    p = sub.add_parser("plan", help="size from a results.json and write report.md next to it")
    p.add_argument("results")
    _add_plan_args(p)
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("run", help="bench + load test + sizing + report in one command")
    _add_load_args(p)
    _add_plan_args(p)
    p.add_argument("--skip-bench", action="store_true")
    p.add_argument("--bench-seconds", type=float, default=5)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("logplan", help="passive sizing from an access log (sends no traffic; production-safe)")
    p.add_argument("log")
    p.add_argument("--profile", default="odoo")
    p.add_argument("--rps-per-core", type=float, default=0, help="assumed page req/s one core handles")
    p.add_argument("--peak-factor", type=float, default=1.2, help="growth margin on the logged peak (default 1.2)")
    p.add_argument("--users", type=int, default=0)
    p.add_argument("--data-gb", type=float, default=50)
    p.set_defaults(fn=cmd_logplan)

    p = sub.add_parser("profiles", help="list application profiles")
    p.set_defaults(fn=cmd_profiles)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
