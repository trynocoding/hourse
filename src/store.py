"""CSV 正典存储（共识 A1）：按 源×市场 分文件，(city,month) 幂等 upsert。"""
import math
import os

from .common import DATA_DIR, read_csv, valid_month, write_csv

SCHEMA = {
    ("nbs70", "new"): ["city", "month", "mom_pct", "yoy_pct", "fixed_base_official", "prov", "fetched_at"],
    ("nbs70", "esf"): ["city", "month", "mom_pct", "yoy_pct", "fixed_base_official", "prov", "fetched_at"],
    ("cih100", "city_new"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
    ("cih100", "city_esf"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
    ("cih100", "national_new"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
    ("cih100", "national_esf"): ["city", "month", "avg_price", "mom_pct", "yoy_pct", "prov", "fetched_at"],
}

# 同一字段优先保留高优先级来源。同级可以发布修订。
PRIORITY = {
    "nbs_api": 3, "eastmoney": 2, "nbs_press": 1,
    "cih_ssr": 3, "cih_news": 2, "cih_search": 1,
}


def _provenance(row):
    source, *overrides = (row.get("prov") or "").split("|")
    return source, dict(item.split("=", 1) for item in overrides)


def field_source(row, field):
    source, overrides = _provenance(row)
    return overrides.get(field, source)


def path(source, market):
    return os.path.join(DATA_DIR, f"{source}_{market}.csv")


def load(source, market):
    """返回 {(city,month): row}。"""
    rows = read_csv(path(source, market))
    return {(r["city"], r["month"]): r for r in rows}


def load_all():
    return {key: load(*key) for key in SCHEMA}


def _merge(old, incoming, fields):
    row = dict(old)
    sources = {
        field: field_source(old, field) for field in fields
        if old.get(field) not in (None, "")
    }
    for field in fields:
        value = incoming.get(field)
        if value in (None, ""):
            continue
        try:
            number = float(value)
        except (ValueError, TypeError, OverflowError) as error:
            raise ValueError(f"非法数值 {field}: {value!r}") from error
        if not math.isfinite(number) or (field == "avg_price" and number <= 0):
            raise ValueError(f"非法数值 {field}: {value!r}")
        provider = field_source(incoming, field)
        if field in sources and PRIORITY.get(provider, 0) < PRIORITY.get(sources[field], 0):
            continue
        if field not in sources or number != float(old[field]):
            row[field] = str(value)
        sources[field] = provider

    if not sources:
        return old
    provider = max(sources.values(), key=lambda item: (PRIORITY.get(item, 0), item))
    overrides = [f"{field}={sources[field]}" for field in fields
                 if field in sources and sources[field] != provider]
    row["prov"] = "|".join([provider, *overrides])
    if row != old:
        row["fetched_at"] = incoming.get("fetched_at", "")
    return row


def upsert(source, market, new_rows):
    """合并有效字段，返回 (added, updated, total)。"""
    fields = SCHEMA[(source, market)]
    current = load(source, market)
    pending = {}
    for incoming in new_rows:
        city, month = incoming["city"], incoming["month"]
        if not isinstance(city, str) or not city.strip() or not valid_month(month):
            raise ValueError(f"非法城市或月份: {(city, month)!r}")
        key = (city, month)
        original = current.get(key, {"city": city, "month": month})
        row = _merge(pending.get(key, original), incoming, fields[2:-2])
        if row != original:
            pending[key] = row
        else:
            pending.pop(key, None)
    pending = {
        key: row for key, row in pending.items()
        if key not in current or any(
            row.get(field, "") != current[key].get(field, "") for field in fields[2:-1]
        )
    }
    added = sum(key not in current for key in pending)
    if pending:
        current.update(pending)
        write_csv(path(source, market), [current[key] for key in sorted(current)], fields)
    return added, len(pending) - added, len(current)


def series(source, market, city, field, rows=None):
    """单城市单字段的时间序列 {month: float|None}。"""
    out = {}
    for (c, m), r in (load(source, market) if rows is None else rows).items():
        if c != city:
            continue
        v = r.get(field)
        out[m] = float(v) if v not in (None, "") else None
    return out