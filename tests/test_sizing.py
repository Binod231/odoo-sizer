import pytest

from odoo_sizer import profiles, sizing
from odoo_sizer.loadtest import summarize

SERVER = {"cores": 8, "ram_gb": 32, "min_free_ram_pct": 60}


def good_summary(cpu=75, rps=100):
    return {"basis": "in-band", "windows": 10, "avg_cpu": cpu, "avg_users": 300, "avg_rps": rps,
            "p50": 0.2, "p95": 1.0, "p99": 2.0, "err_pct": 0.1}


def test_vcpu_scales_with_target():
    prof = profiles.get("odoo")
    a = sizing.size(good_summary(), SERVER, sizing.Target(rps=50), prof)
    b = sizing.size(good_summary(), SERVER, sizing.Target(rps=200), prof)
    assert b.vcpu > a.vcpu >= 2
    assert b.workers == 2 * b.vcpu + 1


def test_known_value():
    # 8 cores at 75% = 6 cores used for 100 req/s -> 16.67 req/s per core.
    # 100 req/s target at 70% util -> 100 / 16.67 / 0.7 = 8.57 -> 9 vCPU
    plan = sizing.size(good_summary(), SERVER, sizing.Target(rps=100), profiles.get("odoo"))
    assert plan.vcpu == 9
    assert plan.confidence == "high"


def test_no_measurement_raises():
    with pytest.raises(ValueError):
        sizing.size({"basis": "none"}, SERVER, sizing.Target(rps=10), profiles.get("generic"))


def test_low_cpu_warns():
    plan = sizing.size(good_summary(cpu=20), SERVER, sizing.Target(rps=10), profiles.get("generic"))
    assert plan.confidence == "low" and plan.warnings


def test_summarize_prefers_band_then_falls_back():
    w = lambda cpu: dict(cpu=cpu, users=10, rps=5, p50=.1, p95=.5, p99=.9, err_pct=0, reqs=50, errs=0)
    assert summarize([w(72), w(78), w(30)], 70, 80)["basis"] == "in-band"
    assert summarize([w(30), w(40)], 70, 80)["basis"] == "stable"
    assert summarize([w(2)], 70, 80)["basis"] == "none"
