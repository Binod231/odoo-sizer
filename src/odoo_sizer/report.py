"""Markdown report. Convert to PDF/DOCX with pandoc if you need them."""
import time


def render(results, plan, profile_name, costs=None):
    s, srv = results["summary"], results["server"]
    L = [f"# Capacity report ({profile_name})", "",
         f"Generated {time.strftime('%Y-%m-%d %H:%M')} by odoo-sizer.", "",
         "## Recommendation", "",
         "| Resource | Recommended |", "|---|---|",
         f"| vCPU | **{plan.vcpu}** |",
         f"| RAM | **{plan.ram_gb} GB** |",
         f"| Disk | **{plan.disk_gb} GB** |",
         f"| App workers | {plan.workers} |",
         f"| Confidence | {plan.confidence} |", "",
         f"Sized to serve **{plan.target_rps} requests/s** at about 70% CPU.", ""]
    if plan.warnings:
        L += ["## Warnings", ""] + [f"- {w}" for w in plan.warnings] + [""]
    L += ["## What was measured", "",
          f"- Server under test: {srv['cores']} cores, {srv['ram_gb']} GB RAM",
          f"- Sites: {', '.join(results['sites'])}",
          f"- Basis: {s['basis']} ({s['windows']} measurement windows)",
          f"- Average CPU: {s['avg_cpu']}%   Concurrent visitors: ~{s['avg_users']}   Throughput: {s['avg_rps']} req/s",
          f"- Latency: p50 {s['p50']}s, p95 {s['p95']}s, p99 {s['p99']}s   Errors: {s['err_pct']}%",
          f"- Peak CPU {results['peak_cpu']}%, lowest free RAM {results['min_free_ram_pct']}%",
          f"- Throughput per core used: {plan.rps_per_core} req/s", ""]
    if results.get("old_peak_rps"):
        ok = s["avg_rps"] >= results["old_peak_rps"] * 0.9
        L += [f"- Peak from your access logs: {results['old_peak_rps']} req/s. "
              + ("The tested server reached it." if ok else "The tested server delivered less than that."), ""]
    if results.get("bench"):
        b = results["bench"]
        L += ["## Host benchmark", "",
              f"- {b['cpu_model']} ({b['logical_cpus']} logical CPUs)",
              f"- Single-core {b['single_mb_s']} MB/s, multi-core {b['multi_mb_s']} MB/s", ""]
    if costs:
        L += ["## Cost", "", f"- Cloud: {costs['cloud_monthly']} per month",
              f"- On-prem: {costs['onprem_monthly']} per month (over {costs['months']} months)"]
        if costs.get("breakeven_months"):
            L.append(f"- Break-even: {costs['breakeven_months']} months")
        L.append("")
    if plan.tuning:
        L += ["## Suggested configuration", ""]
        for name, body in plan.tuning.items():
            L += [f"`{name}`", "", "```ini", body, "```", ""]
    L += ["## Method", "",
          "GET-only traffic was replayed while the visitor count was adjusted to hold server CPU in a target band. "
          "vCPU = target req/s / (req/s per core used) / 0.70. RAM is the larger of a profile rule of thumb and the "
          "measured usage scaled to the new size, with 30% headroom. This is an estimate: validate it with a final "
          "test on the sized server.", ""]
    return "\n".join(L)
