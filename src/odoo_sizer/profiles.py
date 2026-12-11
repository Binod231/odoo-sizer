"""Application profiles.

A profile tells odoo-sizer how to crawl an app, how much RAM its workers need and
which config values to suggest. Add support for another app by subclassing
``Profile`` and registering it under the ``odoo_sizer.profiles`` entry point group
(or calling ``register``).
"""
import math
import re
from urllib.parse import urlparse

try:
    from importlib.metadata import entry_points
except ImportError:  # pragma: no cover
    entry_points = None

LOC_RE = re.compile(r"<loc>([^<]+)</loc>")


class Profile:
    name = "generic"
    description = "Any web app: crawls sitemap.xml, sizes CPU from measured throughput."
    skip_prefixes = ()          # request paths ignored when replaying an access log
    users_per_worker = None     # sanity check only; None = no rule

    async def discover(self, fetch, base):
        """Return page paths for ``base``. ``fetch(url)`` returns text ('' on failure)."""
        return await sitemap_pages(fetch, base)

    def workers(self, vcpu):
        return vcpu

    def ram_model_gb(self, vcpu):
        """Minimum RAM from a rule of thumb, before measured RAM is applied."""
        return 2 + 0.5 * vcpu

    def tuning(self, vcpu, ram_gb):
        return {}


class OdooProfile(Profile):
    name = "odoo"
    description = ("Odoo: sitemap/log replay of website pages, workers = 2 x vCPU + 1, "
                   "about 6 concurrent users per worker (Odoo deployment guide rules of thumb).")
    skip_prefixes = ("/websocket", "/longpolling", "/web/static", "/website/static", "/web/assets",
                     "/web/webclient", "/bus/", "/web/session", "/web/dataset", "/jsonrpc", "/mail/",
                     "/web/login", "/web/database", "/shop/cart/update", "/web/action")
    users_per_worker = 6

    async def discover(self, fetch, base):
        pages = await sitemap_pages(fetch, base)
        if not pages:
            return ["/", "/shop", "/contactus"]
        extra = max(5, len(pages) // 20)  # home and shop get more weight, like real traffic
        return pages + ["/"] * extra + ["/shop"] * extra

    def workers(self, vcpu):
        return 2 * vcpu + 1

    def ram_model_gb(self, vcpu):
        # Odoo guide: ~20% of workers are heavy (~1 GB), ~80% light (~150 MB) => ~0.32 GB/worker.
        # Add 2 GB for the OS and divide by 0.7 so PostgreSQL and its cache get ~30% of RAM.
        return (self.workers(vcpu) * 0.32 + 2) / 0.7

    def tuning(self, vcpu, ram_gb):
        w = self.workers(vcpu)
        return {
            "odoo.conf": "\n".join([
                f"workers = {w}",
                "max_cron_threads = 1" if vcpu < 8 else "max_cron_threads = 2",
                "limit_memory_soft = 2147483648",
                "limit_memory_hard = 2684354560",
                "limit_time_cpu = 600",
                "limit_time_real = 1200",
                "db_maxconn = 64",
            ]),
            "postgresql.conf": "\n".join([
                f"shared_buffers = {max(1, int(ram_gb * 0.25))}GB",
                f"effective_cache_size = {max(1, int(ram_gb * 0.5))}GB",
                f"max_connections = {max(100, w * 64 // 4)}",
            ]),
        }


_REGISTRY = {}


def register(profile_cls):
    _REGISTRY[profile_cls.name] = profile_cls
    return profile_cls


register(Profile)
register(OdooProfile)


def available():
    if entry_points is not None:
        try:
            eps = entry_points()
            group = eps.select(group="odoo_sizer.profiles") if hasattr(eps, "select") \
                else eps.get("odoo_sizer.profiles", [])
            for ep in group:
                try:
                    register(ep.load())
                except Exception:
                    pass
        except Exception:
            pass
    return dict(_REGISTRY)


def get(name):
    profiles = available()
    if name not in profiles:
        raise KeyError(f"Unknown profile '{name}'. Available: {', '.join(sorted(profiles))}")
    return profiles[name]()


async def sitemap_pages(fetch, base):
    locs = LOC_RE.findall(await fetch(base + "/sitemap.xml"))
    pages = [l for l in locs if not l.endswith(".xml")]
    for sub in [l for l in locs if l.endswith(".xml")][:30]:
        pages += LOC_RE.findall(await fetch(sub))
    out = []
    for loc in pages[:20000]:
        u = urlparse(loc)
        out.append(u.path + ("?" + u.query if u.query else ""))
    return out
