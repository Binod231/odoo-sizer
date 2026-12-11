"""Pure sizing math: measured throughput + target load -> recommended resources."""
import math
from dataclasses import dataclass, field


@dataclass
class Target:
    rps: float                      # peak page requests per second to support
    users: int = 0                  # concurrent users (only for the worker sanity check)
    cpu_util: float = 0.70          # run at this CPU fraction at peak
    ram_headroom: float = 1.3
    data_gb: float = 50.0           # database + file storage today


@dataclass
class Plan:
    vcpu: int
    ram_gb: int
    disk_gb: int
    workers: int
    target_rps: float
    rps_per_core: float
    confidence: str
    warnings: list = field(default_factory=list)
    tuning: dict = field(default_factory=dict)


def rps_from_users(users, rps_per_user=0.1):
    """Default: each concurrent user loads one page every 10 seconds."""
    return users * rps_per_user


def size(summary, server, target, profile):
    """summary/server come from a load test result dict."""
    if summary.get("basis") in (None, "none") or summary.get("avg_rps", 0) <= 0 or summary.get("avg_cpu", 0) <= 0:
        raise ValueError("The load test has no usable measurement (server never ran healthy under load). "
                         "Re-run it, or fix the bottleneck it reported.")
    if target.rps <= 0:
        raise ValueError("Target requests/s must be greater than 0.")
    cores, ram = server["cores"], server["ram_gb"]
    warnings = []

    cores_used = cores * summary["avg_cpu"] / 100
    rps_per_core = summary["avg_rps"] / cores_used
    vcpu = max(2, math.ceil(target.rps / rps_per_core / target.cpu_util))

    measured_ram = ram * (1 - server.get("min_free_ram_pct", 100) / 100)
    scaled = measured_ram * (vcpu / cores) * target.ram_headroom
    ram_gb = max(4, int(math.ceil(max(profile.ram_model_gb(vcpu), scaled) / 2) * 2))

    disk_gb = int(math.ceil((target.data_gb * 1.5 + 20) / 10) * 10)
    workers = profile.workers(vcpu)

    if summary["basis"] == "assumed":
        confidence = "low"
        warnings.append("Throughput per core was ASSUMED, not measured. Run a load test on a test copy to confirm.")
    elif summary["basis"] == "in-band" and summary["avg_cpu"] >= 60:
        confidence = "high"
    elif summary["avg_cpu"] >= 30:
        confidence = "medium"
    else:
        confidence = "low"
    if summary["basis"] == "stable":
        warnings.append("CPU never reached the target band; the result is extrapolated from lighter load.")
    if summary["avg_cpu"] < 30:
        warnings.append("Measured below 30% CPU. Raise --max-users or lower --think for a better estimate.")
    if profile.users_per_worker and target.users and target.users > workers * profile.users_per_worker:
        warnings.append(f"{target.users} concurrent users exceeds the rule of thumb of "
                        f"{profile.users_per_worker} users per worker ({workers * profile.users_per_worker}). "
                        f"Consider more vCPU or a separate database server.")
    if summary.get("p95", 0) > 3:
        warnings.append(f"p95 latency during the test was {summary['p95']:.1f}s (above 3s). "
                        "The measured throughput may be limited by app or database tuning, not CPU.")
    return Plan(vcpu=vcpu, ram_gb=ram_gb, disk_gb=disk_gb, workers=workers, target_rps=round(target.rps, 2),
                rps_per_core=round(rps_per_core, 2), confidence=confidence, warnings=warnings,
                tuning=profile.tuning(vcpu, ram_gb))
