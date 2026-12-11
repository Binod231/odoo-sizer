"""Optional cost comparison. All prices are supplied by the user; nothing is hard-coded."""


def compare(plan, vcpu_month, gb_ram_month, gb_disk_month, onprem_capex=0.0, onprem_monthly=0.0, months=36):
    cloud = plan.vcpu * vcpu_month + plan.ram_gb * gb_ram_month + plan.disk_gb * gb_disk_month
    onprem = onprem_capex / months + onprem_monthly if months else onprem_monthly
    out = {"cloud_monthly": round(cloud, 2), "onprem_monthly": round(onprem, 2), "months": months}
    if onprem_capex or onprem_monthly:
        diff = cloud - onprem_monthly
        out["breakeven_months"] = round(onprem_capex / diff, 1) if diff > 0 and onprem_capex else None
    return out
