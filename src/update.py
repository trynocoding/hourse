"""每日幂等更新入口（共识 A2）：探测新数据 → 抓取 → 信号 → 面板 → meta。

GHA schedule 每日运行；无新数据时仅刷新快照与面板（幂等）。
手动：python3 -m src.update
"""
import json
import traceback
from collections import defaultdict

from .common import load_meta, save_meta, now_iso, month_code, month_range
from .config import CITIES70
from . import fetch_nbs, fetch_cih, fetch_eastmoney, fetch_nanjing, signals, store


MARKETS = ("new", "esf")
NBS_REQUIRED = ("mom_pct", "yoy_pct")


def _nbs_rows():
    return {market: store.load("nbs70", market) for market in MARKETS}


def _nbs_gaps(rows, latest, *, official=False):
    start = min((month for table in rows.values() for _, month in table), default=latest)
    gaps = {}
    for month in month_range(start, latest):
        missing = []
        for city in CITIES70:
            for table in rows.values():
                row = table.get((city, month), {})
                if any(row.get(field) in (None, "") or
                       (official and store.field_source(row, field) != "nbs_api")
                       for field in NBS_REQUIRED):
                    missing.append(city)
                    break
        if missing:
            gaps[month] = missing
    return gaps


def _last_ingested(tables):
    return max((row["fetched_at"] for table in tables for row in table.values()
                if row.get("fetched_at")), default=None)


def update_nbs(meta):
    previous = meta.get("nbs70", {})
    try:
        latest = fetch_nbs.latest_month()
        if not latest:
            raise RuntimeError("无法探测最新月份")
    except (RuntimeError, TypeError, ValueError, KeyError) as error:
        info = {"status": "error", "error": str(error),
                "latest": previous.get("latest"),
                "last_success_at": previous.get("last_success_at") or _last_ingested(_nbs_rows().values())}
        meta["nbs70"] = info
        return info

    rows = _nbs_rows()
    gaps = _nbs_gaps(rows, latest, official=True)
    by_city = defaultdict(list)
    for month, cities in gaps.items():
        for city in cities:
            by_city[city].append(month)
    batches = defaultdict(list)
    for city, months in by_city.items():
        batches[months[0], months[-1]].append(city)
    for (start, end), cities in batches.items():
        fetch_nbs.backfill(month_code(end), sleep=0.4, cities=cities, start=month_code(start))
    if gaps:
        rows = _nbs_rows()
    missing = _nbs_gaps(rows, latest)

    cross_check = previous.get("cross_check") or {}
    info = {"latest": latest}
    check_latest = (latest in gaps or cross_check.get("month") != latest
                    or not cross_check.get("checked") or previous.get("cross_check_error"))
    em_months = {month for month in missing if month >= "2011-01"}
    if check_latest:
        em_months.add(latest)
    for month in sorted(em_months):
        try:
            em = fetch_eastmoney.fetch_month(month)
            if month == latest:
                checked, mismatches = fetch_eastmoney.cross_check(month, data=em)
                cross_check = {"month": month, "checked": checked, "mismatches": mismatches}
            if month in missing and fetch_eastmoney.fallback_upsert(month, data=em):
                rows = _nbs_rows()
        except (RuntimeError, TypeError, ValueError, KeyError) as error:
            print(f"东方财富 {month}：{error}")
            if month == latest:
                info["cross_check_error"] = str(error)
    if cross_check:
        info["cross_check"] = cross_check
    missing = _nbs_gaps(rows, latest)
    official_gaps = _nbs_gaps(rows, latest, official=True)
    info.update(
        status="partial" if latest in official_gaps else "ok",
        last_success_at=_last_ingested(rows.values()),
        expected_cities=len(CITIES70),
        complete_cities=len(CITIES70) - len(missing.get(latest, [])),
        pending_official_cities=official_gaps.get(latest, []),
        incomplete_months={month: len(cities) for month, cities in missing.items()},
    )
    meta["nbs70"] = info
    return info


def update_cih(meta):
    snapshot = fetch_cih.snapshot()
    previous_reports = meta.get("cih100", {}).get("news_reports", {})
    news_reports = {month: dict(markets) for month, markets in previous_reports.items()}
    info = {}
    news_errors = []
    archive_error = None
    try:
        links, archive_error = fetch_cih.recent_news()
        if archive_error:
            news_errors.append(archive_error)
    except (RuntimeError, KeyError, TypeError, ValueError) as error:
        links = []
        news_errors.append(str(error))

    candidates = {market: {} for market in MARKETS}
    for url, month in links:
        try:
            rows, _ = fetch_cih.news_national(url, month)
            if not rows and not archive_error:
                news_errors.append(f"{url}: 未提取到 {month} 的百城汇总")
            for market, row in rows.items():
                if month not in candidates[market]:
                    candidates[market][month] = (row, url)
        except (RuntimeError, KeyError, TypeError, ValueError) as error:
            news_errors.append(f"{url}: {error}")

    for market, reports in candidates.items():
        if not reports:
            continue
        try:
            store.upsert("cih100", f"national_{market}", [row for row, _ in reports.values()])
            for month, (_, url) in reports.items():
                news_reports.setdefault(month, {})[market] = url
        except (KeyError, TypeError, ValueError) as error:
            news_errors.append(f"{market} 月报入库失败：{error}")

    tables = []
    markets = {}
    for market in MARKETS:
        result = snapshot[market]
        national = store.load("cih100", f"national_{market}")
        cities = store.load("cih100", f"city_{market}")
        tables.extend([national, cities])
        latest_national = max((month for _, month in national), default=None)
        latest_city = max((month for _, month in cities), default=None)
        latest = max((month for month in (result.get("month"), latest_national, latest_city) if month),
                     default=None)
        row = national.get(("全国", latest), {})
        missing = [field for field in fetch_cih.REQUIRED if row.get(field) in (None, "")]
        coverage = sum(month == latest and all(row.get(field) not in (None, "")
                                               for field in fetch_cih.REQUIRED)
                       for (_, month), row in cities.items())
        markets[market] = {
            "latest": latest, "latest_national": latest_national, "latest_city": latest_city,
            "city_count": coverage, "expected_cities": fetch_cih.EXPECTED_CITIES,
            "missing_national_fields": missing,
        }
        if result.get("error"):
            markets[market]["error"] = result["error"]
    if news_errors:
        info["news_errors"] = news_errors

    status = "ok"
    if all("error" in market for market in markets.values()):
        status = "error"
    elif any(market.get("error") or market["missing_national_fields"] or
             market["city_count"] < market["expected_cities"] for market in markets.values()):
        status = "partial"
    info.update(status=status, last_success_at=_last_ingested(tables), markets=markets,
                news_reports={month: news_reports[month] for month in sorted(news_reports)[-12:]})
    meta.pop("cih_news_seen", None)
    meta["cih100"] = info
    return info


def main():
    from .build_panel import build

    meta = load_meta()
    before = dict(meta)
    for key, updater in (("nbs70", update_nbs), ("cih100", update_cih)):
        try:
            updater(meta)
        except (RuntimeError, KeyError, TypeError, ValueError) as error:
            traceback.print_exc()
            meta[key] = {"status": "error", "error": str(error),
                         "last_success_at": before.get(key, {}).get("last_success_at")}

    fetch_nanjing.refresh(meta)
    tables = store.load_all()
    monthly_breadth = signals.breadth_by_month(tables["nbs70", "esf"])
    rows = signals.compute_all(tables=tables, monthly_breadth=monthly_breadth)
    signals_changed = signals.save(rows)
    if signals_changed or meta != before or not meta.get("last_update"):
        meta["last_update"] = now_iso()
    build(tables=tables, sig_rows=rows, meta=meta, monthly_breadth=monthly_breadth)
    save_meta(meta)
    report = {"nbs": meta["nbs70"], "cih": meta["cih100"], "nanjing": meta["nanjing"],
              "signals_rows": len(rows)}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return report


if __name__ == "__main__":
    main()