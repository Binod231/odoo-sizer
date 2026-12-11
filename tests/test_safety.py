from types import SimpleNamespace

from odoo_sizer import profiles, safety, sizing
from odoo_sizer.loadtest import log_stats


def ns(**kw):
    base = dict(max_users=None, max_rps=None, target_cpu=None, max_error_pct=None, max_p95=None, no_safe=False)
    base.update(kw)
    return SimpleNamespace(**base)


def test_private_hosts():
    for h in ("localhost", "127.0.0.1", "10.1.2.3", "192.168.1.5", "172.16.0.9", "odoo.lan", "x.test"):
        assert safety.is_private_host(h), h
    for h in ("shop.example.com", "8.8.8.8"):
        assert not safety.is_private_host(h), h


def test_safe_defaults_and_overrides():
    assert safety.resolve_limits(ns()) == safety.SAFE
    assert safety.resolve_limits(ns(no_safe=True)) == safety.FULL
    assert safety.resolve_limits(ns(max_users=50))["max_users"] == 50


def test_confirm_requires_typed_host():
    lim = safety.SAFE
    out = []
    assert safety.confirm(["https://a.example.com"], lim, 60, "r@h", input_fn=lambda _: "a.example.com", out=out.append)
    assert not safety.confirm(["https://a.example.com"], lim, 60, "r@h", input_fn=lambda _: "no", out=out.append)
    assert any("public address" in line for line in out)
    assert safety.confirm(["https://a.example.com"], lim, 60, "r@h", yes=True, out=out.append)


def test_log_stats_and_assumed_sizing(tmp_path):
    lines = []
    for sec in range(120):  # minute 10:00 busy (120 req), minute 10:01 quiet (60 req)
        lines.append(f'1.1.1.1 - - [10/Dec/2026:10:00:{sec % 60:02d} +0000] "GET /shop HTTP/1.1" 200 5 "-" "x"')
    for sec in range(60):
        lines.append(f'1.1.1.1 - - [10/Dec/2026:10:01:{sec:02d} +0000] "GET /shop HTTP/1.1" 200 5 "-" "x"')
    lines.append('1.1.1.1 - - [10/Dec/2026:10:01:01 +0000] "GET /web/static/a.js HTTP/1.1" 200 5 "-" "x"')
    log = tmp_path / "access.log"
    log.write_text("\n".join(lines))
    st = log_stats(str(log), profiles.get("odoo").skip_prefixes)
    assert st["requests"] == 180 and st["peak_rps"] == 2.0 and st["minutes"] == 2

    plan = sizing.size({"basis": "assumed", "avg_cpu": 100.0, "avg_rps": 10, "p95": 0},
                       {"cores": 1, "ram_gb": 0, "min_free_ram_pct": 100},
                       sizing.Target(rps=100), profiles.get("odoo"))
    assert plan.confidence == "low" and plan.vcpu == 15  # 100 / 10 / 0.7 = 14.3 -> 15


def test_log_stats_reads_gzip_and_stdin(tmp_path, monkeypatch):
    import gzip, io, sys
    line = '1.1.1.1 - - [10/Dec/2026:10:00:%02d +0000] "GET /shop HTTP/1.1" 200 5 "-" "x"\n'
    text = "".join(line % (i % 60) for i in range(120))
    gz = tmp_path / "a.log.gz"
    with gzip.open(gz, "wt") as f:
        f.write(text)
    assert log_stats(str(gz))["peak_rps"] == 2.0
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    assert log_stats("-")["requests"] == 120
