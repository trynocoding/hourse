"""东方财富 70城 API（交叉校验/备援，共识 D5）。历史 2011-01 起，定基字段为 null。"""
import urllib.parse

from .common import http, now_iso
from .config import EM_URL, EM_REPORT, CITIES70
from . import store

COLS = "REPORT_DATE,CITY,FIRST_COMHOUSE_SAME,FIRST_COMHOUSE_SEQUENTIAL,SECOND_HOUSE_SAME,SECOND_HOUSE_SEQUENTIAL"


def fetch_month(month):
    """month='YYYY-MM' → {city: {"new": {mom_pct,yoy_pct}, "esf": {...}}}"""
    url = EM_URL + "?" + urllib.parse.urlencode({
        "reportName": EM_REPORT, "columns": COLS,
        "filter": f"(REPORT_DATE='{month}-01')",
        "pageSize": "80", "source": "WEB", "client": "WEB",
    })
    r = http(url, timeout=60)
    rows = (r.get("result") or {}).get("data") or []
    out = {}

    def pct(v):
        return round(float(v) - 100.0, 2) if v is not None else None

    for row in rows:
        if row["CITY"] not in CITIES70 or not str(row.get("REPORT_DATE", "")).startswith(f"{month}-01"):
            continue
        out[row["CITY"]] = {
            "new": {"mom_pct": pct(row.get("FIRST_COMHOUSE_SEQUENTIAL")), "yoy_pct": pct(row.get("FIRST_COMHOUSE_SAME"))},
            "esf": {"mom_pct": pct(row.get("SECOND_HOUSE_SEQUENTIAL")), "yoy_pct": pct(row.get("SECOND_HOUSE_SAME"))},
        }
    return out


def cross_check(month, tolerance=0.05, *, data=None):
    """与 NBS 正典对比同月数据。返回 (checked, mismatches)。"""
    em = fetch_month(month) if data is None else data
    mismatches = []
    checked = 0
    for market in ("new", "esf"):
        cur = store.load("nbs70", market)
        for city, mk in sorted(em.items()):
            row = cur.get((city, month))
            if not row:
                continue
            for cal in ("mom_pct", "yoy_pct"):
                a, b = row.get(cal), mk[market][cal]
                if a in (None, "") or b is None or store.field_source(row, cal) != "nbs_api":
                    continue
                checked += 1
                if abs(float(a) - b) > tolerance:
                    mismatches.append({"city": city, "month": month, "market": market,
                                       "caliber": cal, "nbs": float(a), "eastmoney": b})
    return checked, mismatches


def fallback_upsert(month, *, data=None):
    """用东财补充缺失字段。返回新增或更新的记录数。"""
    em = fetch_month(month) if data is None else data
    ts = now_iso()
    n = 0
    for market in ("new", "esf"):
        cur = store.load("nbs70", market)
        rows = []
        for city, mk in sorted(em.items()):
            old = cur.get((city, month), {})
            slot = {field: value for field, value in mk[market].items()
                    if old.get(field) in (None, "") or store.field_source(old, field) == "eastmoney"}
            if not any(value is not None for value in slot.values()):
                continue
            rows.append({"city": city, "month": month, **slot, "fixed_base_official": None,
                         "prov": "eastmoney", "fetched_at": ts})
        if rows:
            added, updated, _ = store.upsert("nbs70", market, rows)
            n += added + updated
    return n


if __name__ == "__main__":
    import json
    import sys
    month = sys.argv[1] if len(sys.argv) > 1 else "2026-10"
    checked, mm = cross_check(month)
    print(f"{month}: 对比 {checked} 个数值, 不一致 {len(mm)}")
    print(json.dumps(mm[:10], ensure_ascii=False, indent=1))