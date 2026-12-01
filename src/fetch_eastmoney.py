"""东方财富 70城 API（交叉校验/备援，共识 D5）。历史 2011-01 起，定基字段为 null。"""
import urllib.parse

from .common import http, now_iso
from .config import EM_URL, EM_REPORT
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
        out[row["CITY"]] = {
            "new": {"mom_pct": pct(row.get("FIRST_COMHOUSE_SEQUENTIAL")), "yoy_pct": pct(row.get("FIRST_COMHOUSE_SAME"))},
            "esf": {"mom_pct": pct(row.get("SECOND_HOUSE_SEQUENTIAL")), "yoy_pct": pct(row.get("SECOND_HOUSE_SAME"))},
        }
    return out


def cross_check(month, tolerance=0.05):
    """与 NBS 正典对比同月数据。返回 (checked, mismatches)。"""
    em = fetch_month(month)
    mismatches = []
    checked = 0
    for market in ("new", "esf"):
        cur = store.load("nbs70", market)
        for city, mk in em.items():
            row = cur.get((city, month))
            if not row:
                continue
            for cal in ("mom_pct", "yoy_pct"):
                a, b = row.get(cal), mk[market][cal]
                if a in (None, "") or b is None:
                    continue
                checked += 1
                if abs(float(a) - b) > tolerance:
                    mismatches.append({"city": city, "month": month, "market": market,
                                       "caliber": cal, "nbs": float(a), "eastmoney": b})
    return checked, mismatches


def fallback_upsert(month):
    """NBS 缺失该月时以东财补位（prov=eastmoney）。返回补位城市数。"""
    em = fetch_month(month)
    ts = now_iso()
    n = 0
    for market in ("new", "esf"):
        cur = store.load("nbs70", market)
        rows = []
        for city, mk in em.items():
            if (city, month) in cur:
                continue
            slot = mk[market]
            if slot["mom_pct"] is None and slot["yoy_pct"] is None:
                continue
            rows.append({"city": city, "month": month, **slot, "fixed_base_official": None,
                         "prov": "eastmoney", "fetched_at": ts})
        if rows:
            store.upsert("nbs70", market, rows)
            n += len(rows)
    return n


if __name__ == "__main__":
    import json
    import sys
    month = sys.argv[1] if len(sys.argv) > 1 else "2026-10"
    checked, mm = cross_check(month)
    print(f"{month}: 对比 {checked} 个数值, 不一致 {len(mm)}")
    print(json.dumps(mm[:10], ensure_ascii=False, indent=1))