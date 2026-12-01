"""CSV 正典存储（共识 A1）：按 源×市场 分文件，(city,month) 幂等 upsert。"""
import os

from .common import DATA_DIR, read_csv, write_csv

SCHEMA = {
    ("nbs70", "new"): ["city", "month", "mom_pct", "yoy_pct", "fixed_base_official", "prov", "fetched_at"],
    ("nbs70", "esf"): ["city", "month", "mom_pct", "yoy_pct", "fixed_base_official", "prov", "fetched_at"],
    ("cih100", "city_new"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
    ("cih100", "city_esf"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
    ("cih100", "national_new"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
    ("cih100", "national_esf"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
}


def path(source, market):
    return os.path.join(DATA_DIR, f"{source}_{market}.csv")


def load(source, market):
    """返回 {(city,month): row}。"""
    rows = read_csv(path(source, market))
    return {(r["city"], r["month"]): r for r in rows}


def upsert(source, market, new_rows):
    """幂等合并：同键新数据覆盖。返回 (added, updated, total)。"""
    fields = SCHEMA[(source, market)]
    cur = load(source, market)
    added = updated = 0
    for r in new_rows:
        key = (r["city"], r["month"])
        if key in cur:
            old = cur[key]
            if any(str(old.get(k, "")) != str(r.get(k, "")) for k in fields if k != "fetched_at"):
                updated += 1
            cur[key] = r
        else:
            added += 1
            cur[key] = r
    rows = sorted(cur.values(), key=lambda r: (r["city"], r["month"]))
    write_csv(path(source, market), rows, fields)
    return added, updated, len(rows)


def series(source, market, city, field):
    """单城市单字段的时间序列 {month: float|None}。"""
    out = {}
    for (c, m), r in load(source, market).items():
        if c != city:
            continue
        v = r.get(field)
        out[m] = float(v) if v not in (None, "") else None
    return out