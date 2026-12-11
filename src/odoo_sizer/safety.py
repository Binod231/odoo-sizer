"""Guard rails so the load test is hard to point at a live site by accident."""
import ipaddress
import sys
from urllib.parse import urlparse

# Conservative defaults. --no-safe switches to the high limits below.
SAFE = dict(max_users=200, max_rps=100, target_cpu=60, max_error_pct=1.0, max_p95=4.0)
FULL = dict(max_users=10000, max_rps=10000, target_cpu=75, max_error_pct=2.0, max_p95=8.0)

PRIVATE_SUFFIXES = (".local", ".lan", ".test", ".internal", ".localhost", ".home.arpa")


def host_of(site_spec):
    """'https://shop.example.com:8069,/log' -> 'shop.example.com'"""
    url = site_spec.split(",", 1)[0]
    return urlparse(url).hostname or url


def is_private_host(host):
    h = host.lower()
    if h == "localhost" or h.endswith(PRIVATE_SUFFIXES):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def resolve_limits(args):
    """Fill unset limits from SAFE (default) or FULL (--no-safe). Explicit flags always win."""
    base = FULL if getattr(args, "no_safe", False) else SAFE
    return {k: (getattr(args, k) if getattr(args, k) is not None else v) for k, v in base.items()}


def confirm(sites, limits, duration, ssh, yes=False, input_fn=input, out=print):
    """Ask the operator to type the host name before any load is sent. Returns True to proceed."""
    hosts = sorted({host_of(s) for s in sites})
    public = [h for h in hosts if not is_private_host(h)]
    out("\n=== LOAD TEST: READ THIS FIRST ===")
    out(f"Target host(s): {', '.join(hosts)}")
    out(f"Limits: up to {limits['max_users']} visitors, {limits['max_rps']} req/s, "
        f"CPU target {limits['target_cpu']}%, for up to {duration}s.")
    out("This sends real traffic and can slow or break a live site. Use a restored COPY, not production.")
    if public:
        out(f"WARNING: {', '.join(public)} looks like a public address. Is this production?")
    if not ssh:
        out("Note: no --ssh given, so CPU and RAM are read from THIS machine, not the target. "
            "That is only correct if you are running on the target server.")
    if yes:
        out("--yes given: skipping confirmation.")
        return True
    if not sys.stdin.isatty() and input_fn is input:
        out("No terminal for confirmation. Re-run interactively, or pass --yes if this is a test copy.")
        return False
    answer = input_fn(f"Type the host name ({hosts[0]}) to confirm this is a test copy you may load: ").strip()
    return answer.lower() == hosts[0].lower()
