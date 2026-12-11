"""CPU benchmark using only the standard library. Same workload on Linux, macOS and Windows.

Workload: zlib compression of a fixed 4 MB text. Score = MB compressed per second.
single-core: 1 process, 3 rounds, median. multi-core: 1 process per logical CPU.
"""
import multiprocessing as mp
import os
import platform
import random
import shutil
import socket
import statistics
import sys
import time
import zlib


def _make_data():
    rnd = random.Random(42)
    words = ["".join(rnd.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(rnd.randint(2, 10)))
             for _ in range(5000)]
    out, size = [], 0
    while size < 4 * 1024 * 1024:
        w = rnd.choice(words) + (" " if rnd.random() > 0.1 else "\n")
        out.append(w)
        size += len(w)
    return "".join(out).encode()


def _worker(seconds, q):
    if hasattr(os, "nice"):
        try:
            os.nice(19)
        except OSError:
            pass
    data = _make_data()
    zlib.compress(data, 6)  # warm-up
    done, start = 0, time.perf_counter()
    while time.perf_counter() - start < seconds:
        zlib.compress(data, 6)
        done += len(data)
    q.put(done / (time.perf_counter() - start) / 1e6)


def _cpu_times():
    try:
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:9]]
        return v + [0] * (8 - len(v))
    except OSError:
        return None


def _run(n, seconds):
    q = mp.Queue()
    a = _cpu_times()
    ps = [mp.Process(target=_worker, args=(seconds, q)) for _ in range(n)]
    for p in ps:
        p.start()
    res = [q.get() for _ in ps]
    for p in ps:
        p.join()
    b = _cpu_times()
    steal = None
    if a and b:
        d = [y - x for x, y in zip(a, b)]
        steal = 100 * d[7] / (sum(d) or 1)
    return sum(res), steal


def cpu_model():
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def logical_cpus():
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def ram_gb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal"):
                    return round(int(line.split()[1]) / 1024 / 1024, 1)
    except OSError:
        pass
    return None


def run_benchmark(seconds=5.0, path="."):
    """Return a dict with CPU/RAM/disk facts and single/multi-core scores."""
    if sys.platform.startswith("linux"):
        mp.set_start_method("fork", force=True)
    n = logical_cpus()
    singles = [_run(1, seconds)[0] for _ in range(3)]
    single = statistics.median(singles)
    multi, steal = _run(n, seconds)
    return {
        "host": socket.gethostname(),
        "cpu_model": cpu_model(),
        "logical_cpus": n,
        "ram_gb": ram_gb(),
        "disk_free_gb": round(shutil.disk_usage(path).free / 1e9, 1),
        "single_mb_s": round(single, 1),
        "multi_mb_s": round(multi, 1),
        "multi_per_cpu_mb_s": round(multi / n, 1),
        "steal_pct": None if steal is None else round(steal, 1),
        "python": platform.python_version(),
        "date": time.strftime("%Y-%m-%d %H:%M"),
    }
