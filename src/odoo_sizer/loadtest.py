"""Adaptive load test. Virtual visitors browse GET-only pages; the visitor count is raised or
lowered automatically so server CPU sits in a target band, then the throughput is recorded.
"""
import asyncio
import collections
import contextlib
import gzip
import os
import random
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field

try:
    import aiohttp
except ImportError:  # pragma: no cover
    aiohttp = None

STATIC_EXT = re.compile(r"\.(js|css|png|jpe?g|gif|webp|svg|ico|woff2?|ttf|map|mp4|pdf|xml|txt)(\?|$)", re.I)
LOG_RE = re.compile(r'\[(\d+/\w+/\d+:\d+:\d+):\d+ [^\]]+\] "GET (\S+) HTTP/[\d.]+" (\d{3})')
STAT_CMD = ("head -1 /proc/stat; cat /proc/loadavg; grep -E '^(MemTotal|MemAvailable)' /proc/meminfo; "
            "grep -c ^processor /proc/cpuinfo")


@dataclass
class LoadConfig:
    sites: list                      # ["https://host", "https://host,/path/access.log"]
    target_cpu: int = 75             # centre of the CPU band (band = +/-5)
    duration: int = 1800
    interval: int = 10
    max_users: int = 10000
    max_rps: int = 10000             # 0 = no limit
    think: float = 1.0
    ssh: str = ""                    # user@server to read CPU remotely
    max_error_pct: float = 2.0
    max_p95: float = 8.0
    insecure: bool = False
    out: str = "odoo-sizer-run"
    preflight_cpu_max: float = 40.0  # refuse to start if the server is already this busy
    force: bool = False              # skip the pre-flight busy check


# ------------------------------------------------------------------ server stats
class Sampler:
    def __init__(self, ssh):
        self.ssh = ssh
        self.prev = self._read()

    def _read(self):
        cmd = ["ssh", "-o", "BatchMode=yes", self.ssh, STAT_CMD] if self.ssh else ["bash", "-c", STAT_CMD]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.splitlines()
        if len(out) < 5:
            sys.exit("Cannot read server stats (needs Linux; check --ssh access).")
        f = list(map(int, out[0].split()[1:9]))
        idle, total = f[3] + f[4], sum(f)
        mem = {l.split(":")[0]: int(l.split()[1]) for l in out[2:4]}
        self.cores = int(out[4])
        self.ram_gb = mem["MemTotal"] / 1024 / 1024
        return idle, total, float(out[1].split()[0]), mem["MemAvailable"] / mem["MemTotal"] * 100

    def sample(self):
        i1, t1, _, _ = self.prev
        cur = self._read()
        i2, t2, load, mem = cur
        self.prev = cur
        d = t2 - t1
        return (1 - (i2 - i1) / d) * 100 if d > 0 else 0.0, load, mem


# ------------------------------------------------------------------ helpers
def pct(values, p):
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, int(len(v) * p / 100))]


@contextlib.contextmanager
def open_log(path):
    """Open a text log. Supports plain files, .gz files and '-' for stdin."""
    if path == "-":
        yield sys.stdin
    elif path.endswith(".gz"):
        with gzip.open(path, "rt", errors="ignore") as f:
            yield f
    else:
        with open(path, errors="ignore") as f:
            yield f


def parse_log(path, skip_prefixes=(), cap=300000):
    """Return (paths, peak_requests_per_second) from an nginx/apache combined access log."""
    paths, per_min, n = [], collections.Counter(), 0
    with open_log(path) as f:
        for line in f:
            m = LOG_RE.search(line)
            if not m:
                continue
            minute, p, code = m.groups()
            if code[0] not in "23" or p.startswith(tuple(skip_prefixes)) or STATIC_EXT.search(p):
                continue
            per_min[minute] += 1
            n += 1
            if len(paths) < cap:
                paths.append(p)
            else:
                j = random.randrange(n)
                if j < cap:
                    paths[j] = p
    return paths, (max(per_min.values()) / 60.0 if per_min else 0.0)


def log_stats(path, skip_prefixes=()):
    """Passive analysis of an access log. Sends no traffic."""
    per_min, total = collections.Counter(), 0
    with open_log(path) as f:
        for line in f:
            m = LOG_RE.search(line)
            if not m:
                continue
            minute, p, code = m.groups()
            if code[0] not in "23" or p.startswith(tuple(skip_prefixes)) or STATIC_EXT.search(p):
                continue
            per_min[minute] += 1
            total += 1
    if not per_min:
        return {"requests": 0}
    counts = sorted(per_min.values())
    busiest = max(per_min, key=per_min.get)
    return {
        "requests": total,
        "minutes": len(per_min),
        "peak_rps": round(counts[-1] / 60, 2),
        "peak_minute": busiest,
        "p95_minute_rps": round(counts[min(len(counts) - 1, int(len(counts) * 0.95))] / 60, 2),
        "avg_rps": round(total / (len(per_min) * 60), 2),
    }


def summarize(windows, low, high, max_err_pct=2.0, max_p95=8.0):
    """Pick the measurement windows to size from.

    windows: list of dicts with cpu, users, rps, p50, p95, p99, err_pct, reqs, errs.
    Prefers windows inside the CPU band. If none, falls back to healthy windows with
    CPU >= 10% (basis 'stable'); sizing then extrapolates linearly, so confidence is lower.
    """
    band = [w for w in windows if low <= w["cpu"] <= high and w["err_pct"] <= max_err_pct and w["p95"] <= max_p95]
    basis, used = "in-band", band
    if not band:
        used = [w for w in windows if w["cpu"] >= 10 and w["err_pct"] <= max_err_pct and w["p95"] <= max_p95]
        basis = "stable"
    if not used:
        return {"basis": "none", "windows": 0}
    avg = lambda k: sum(w[k] for w in used) / len(used)
    reqs = sum(w["reqs"] for w in used)
    return {
        "basis": basis, "windows": len(used),
        "avg_cpu": round(avg("cpu"), 1), "avg_users": round(avg("users")), "avg_rps": round(avg("rps"), 2),
        "p50": round(avg("p50"), 3), "p95": round(avg("p95"), 3), "p99": round(avg("p99"), 3),
        "err_pct": round(sum(w["errs"] for w in used) / max(1, reqs) * 100, 2),
    }


def raise_open_file_limit():
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        want = hard if hard != resource.RLIM_INFINITY else 1048576
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(want, 1048576), hard))
        return resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    except Exception:
        return None


# ------------------------------------------------------------------ load generator
class _State:
    def __init__(self):
        self.target = 1
        self.win = []
        self.stop = False


class _RateLimiter:
    def __init__(self, rate):
        self.gap = 1.0 / rate if rate > 0 else 0
        self.next = time.monotonic()

    async def wait(self):
        if not self.gap:
            return
        now = time.monotonic()
        self.next = max(self.next, now)
        delay = self.next - now
        self.next += self.gap
        if delay > 0:
            await asyncio.sleep(delay)


async def _visitor(uid, st, sites, connector, think, limiter):
    while not st.stop:
        if uid >= st.target:
            await asyncio.sleep(0.5)
            continue
        base, paths = random.choice(sites)
        async with aiohttp.ClientSession(connector=connector, connector_owner=False,
                                         cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
            for _ in range(random.randint(5, 25)):
                if st.stop or uid >= st.target:
                    break
                await limiter.wait()
                t = time.monotonic()
                try:
                    async with s.get(base + random.choice(paths), timeout=aiohttp.ClientTimeout(total=60)) as r:
                        await r.read()
                        code = r.status
                except Exception:
                    code = 0
                st.win.append((code, time.monotonic() - t))
                await asyncio.sleep(random.uniform(0.3, 1.7) * think)


async def run_load(cfg, profile, log=print):
    """Run the test and return a result dict (also writes timeline.csv in cfg.out)."""
    if aiohttp is None:
        sys.exit("Missing dependency: pip install aiohttp")
    sampler = Sampler(cfg.ssh)
    if not cfg.force:
        log("Pre-flight: checking the server is idle (5 s)...")
        await asyncio.sleep(5)
        base_cpu, _, _ = await asyncio.to_thread(sampler.sample)
        if base_cpu > cfg.preflight_cpu_max:
            sys.exit(f"Refusing to start: the server is already at {base_cpu:.0f}% CPU with no load from us. "
                     "That usually means real users are on it (production?). "
                     "Use an idle test copy, or pass --force if you are sure.")
        log(f"Server idle at {base_cpu:.0f}% CPU. Starting.")
    connector = aiohttp.TCPConnector(limit=0, ssl=False if cfg.insecure else None)
    os.makedirs(cfg.out, exist_ok=True)

    async def fetch(url):
        try:
            async with s0.get(url, timeout=aiohttp.ClientTimeout(total=60)) as r:
                return await r.text() if r.status == 200 else ""
        except Exception:
            return ""

    sites, old_peak = [], 0.0
    async with aiohttp.ClientSession(connector=connector, connector_owner=False) as s0:
        for spec in cfg.sites:
            base, _, logfile = spec.partition(",")
            base = base.rstrip("/")
            if logfile:
                paths, pk = parse_log(logfile, profile.skip_prefixes)
                old_peak += pk
                src = f"access log ({len(paths)} pages, peak {pk:.1f} req/s)"
            else:
                paths, src = await profile.discover(fetch, base), "sitemap"
            if not paths:
                paths, src = ["/"], "fallback page '/' (no sitemap found)"
            log(f"{base}: {len(paths)} pages from {src}")
            sites.append((base, paths))

    st, limiter = _State(), _RateLimiter(cfg.max_rps)
    tasks = [asyncio.create_task(_visitor(i, st, sites, connector, cfg.think, limiter)) for i in range(cfg.max_users)]
    low, high = cfg.target_cpu - 5, cfg.target_cpu + 5
    log(f"\nTarget CPU band {low}-{high}%. Duration {cfg.duration}s. CPU read from {cfg.ssh or 'this machine'}. Ctrl+C stops early.")
    log(f"{'time':>6} {'users':>6} {'req/s':>7} {'cpu%':>6} {'load':>6} {'freeRAM%':>8} {'p95(s)':>7} {'err%':>5}  note")

    windows, total_req, total_err = [], 0, 0
    min_free, max_cpu, saturated = 100.0, 0.0, False
    csv = open(os.path.join(cfg.out, "timeline.csv"), "w")
    csv.write("sec,users,rps,cpu,load,free_ram_pct,p50,p95,p99,err_pct\n")
    start, step = time.monotonic(), max(1, cfg.max_users // 100)
    try:
        while time.monotonic() - start < cfg.duration:
            await asyncio.sleep(cfg.interval)
            cpu, load, mem = await asyncio.to_thread(sampler.sample)
            win, st.win = st.win, []
            rps = len(win) / cfg.interval
            errs = sum(1 for c, _ in win if c == 0 or c >= 500)
            lats = [l for _, l in win]
            err_pct = errs / len(win) * 100 if win else 0
            p50, p95, p99 = pct(lats, 50), pct(lats, 95), pct(lats, 99)
            min_free, max_cpu = min(min_free, mem), max(max_cpu, cpu)
            total_req += len(win)
            total_err += errs
            t = int(time.monotonic() - start)
            users_now = st.target
            windows.append(dict(cpu=cpu, users=users_now, rps=rps, p50=p50, p95=p95, p99=p99,
                                err_pct=err_pct, reqs=len(win), errs=errs))

            if err_pct > cfg.max_error_pct or p95 > cfg.max_p95:
                st.target = max(1, int(st.target * 0.85))
                note, saturated = "OVERLOADED -> reducing users", True
            elif mem < 8:
                st.target = max(1, int(st.target * 0.85))
                note = "LOW RAM -> reducing users"
            elif cpu < low and cfg.max_rps and rps >= cfg.max_rps * 0.95:
                note = "at requests/s limit (holding)"
            elif cpu < low:
                gap = (cfg.target_cpu - cpu) / cfg.target_cpu
                st.target = min(cfg.max_users, st.target + max(step, int(st.target * min(0.5, max(0.05, gap)))))
                note = "at visitor limit" if st.target >= cfg.max_users else "ramping up"
            elif cpu > high:
                st.target = max(1, int(st.target * 0.9))
                note = "above band -> reducing"
            else:
                note = "IN BAND"
            log(f"{t:>6} {users_now:>6} {rps:>7.1f} {cpu:>6.1f} {load:>6.1f} {mem:>8.1f} {p95:>7.2f} {err_pct:>5.1f}  {note}")
            csv.write(f"{t},{users_now},{rps:.1f},{cpu:.1f},{load:.1f},{mem:.1f},{p50:.3f},{p95:.3f},{p99:.3f},{err_pct:.2f}\n")
            csv.flush()
    except (KeyboardInterrupt, asyncio.CancelledError):
        log("\nStopped by user.")
    finally:
        st.stop = True
        for t in tasks:
            t.cancel()
        csv.close()
        await connector.close()

    return {
        "server": {"cores": sampler.cores, "ram_gb": round(sampler.ram_gb, 1)},
        "sites": [b for b, _ in sites],
        "old_peak_rps": round(old_peak, 2),
        "total_requests": total_req,
        "total_errors": total_err,
        "peak_cpu": round(max_cpu, 1),
        "min_free_ram_pct": round(min_free, 1),
        "saturated": saturated,
        "band": [low, high],
        "summary": summarize(windows, low, high, cfg.max_error_pct, cfg.max_p95),
    }
