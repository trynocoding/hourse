
"""采集南京新房成交、官方二手住宅网签和统计局面积分档价格。"""
import math
import re
import unicodedata
from decimal import Decimal
from html import unescape

from . import fetch_cih, fetch_nbs, nanjing
from .common import http, month_code, month_str, now_iso, valid_month
from .config import CITIES70, PRIMARY

NJHOUSE = "https://2024.njhouse.com.cn"
NJ_CONTENT = f"{NJHOUSE}/jsmart/web/content"
CIH_NEW = "https://www.cih-index.com/data/house/nanjing.html"

# 2025-02 月报只有全用途网签与备案面积。住宅可比序列从 2025-03 起。
ESF_START = "2025-03"
ESF_REPORT = re.compile(r"(\d{4})年(\d{1,2})月南京房地产市场分析")
ESF_AREA = re.compile(
    r"(?:二手住宅|存量住宅)(?:交易)?(?:网签)?成交面积(?:为)?"
    r"(\d+(?:\.\d+)?)(万?)(?:m2|平方米)(?:\((\d+(?:\.\d+)?)(万?)套\))?"
)
SIZE_IDS = {
    "up_to_90": ("98fb96672e1c4666adb821e393499b46", "e9a41436e75841bc95eaadb21ab1f02e"),
    "90_to_144": ("45871773323240bb91dddbfa5e2a1b55", "0a73708bfa9e45798883a9b186b7f703"),
    "over_144": ("3b970e6f7834459b909a2a9203242c2e", "dae265212c9f4e48bbbd9038362f628e"),
}


def _integer(value, scale=1):
    number = Decimal(str(value)) * scale
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise ValueError(f"无效的面积或套数：{value!r}")
    return int(number)


def _nj_response(method, form):
    response = http(f"{NJ_CONTENT}/{method}", form=form, tries=2, timeout=20)
    if str(response.get("code")) != "0":
        raise RuntimeError(f"南京网上房地产接口异常：{response.get('message')}")
    return response["data"]


def parse_esf_report(report, month, source_url):
    title = ESF_REPORT.fullmatch(report["title"].strip())
    if not title or f"{title[1]}-{int(title[2]):02d}" != month:
        raise ValueError("南京月报标题与成交月份不符")
    text = unicodedata.normalize("NFKC", unescape(re.sub(r"<[^>]+>", "", report["content"])))
    text = re.sub(r"\s+|(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    section = re.split(r"[一二三四五]、(?:二手房|存量房)成交", text, maxsplit=1)
    match = ESF_AREA.search(section[-1]) if len(section) == 2 else None
    if not match:
        raise ValueError("南京月报未提取到全市二手住宅成交面积")
    amount, area_scale, units, units_scale = match.groups()
    return {
        "month": month, "market": "esf", "area_m2": _integer(amount, 10000 if area_scale else 1),
        "units": _integer(units, 10000 if units_scale else 1) if units else None,
        "units_rounded": "1" if units_scale else "0", "source_url": source_url,
        "published_date": report["releaseTime"][:10],
    }


def fetch_esf(existing):
    articles = _nj_response("findAllByParam", {
        "page.pageNumber": 1, "page.pageSize": 20, "searchable.orderTop": 1,
        "searchable.title": "南京房地产市场分析", "searchable.categoryIds": "23",
    })
    reports = {}
    for article in articles:
        match = ESF_REPORT.fullmatch(article["title"].strip())
        if not match:
            continue
        month = f"{match[1]}-{int(match[2]):02d}"
        if valid_month(month) and month >= ESF_START and re.fullmatch(r"[0-9a-fA-F]{32}", article["id"]):
            reports.setdefault(month, article["id"])
    if not reports:
        raise ValueError("南京市场行情目录无可识别的单月报告")
    months = sorted(reports, reverse=True)
    rows, errors = [], {}
    for index, month in enumerate(months):
        if index >= 2 and month in existing:
            continue
        article_id = reports[month]
        url = f"{NJHOUSE}/xwzxDetail.html?contentid={article_id}"
        try:
            report = _nj_response("getDetailsByTContentId", {"tContentId": article_id})
            rows.append(parse_esf_report(report, month, url))
        except (RuntimeError, ValueError, KeyError, TypeError, ArithmeticError) as error:
            errors[month] = str(error)
    return rows, months[0], errors


def parse_new_data(data):
    if data["cityName"] != PRIMARY:
        raise ValueError("中指新房数据城市不符")
    latest = data["monthInfo"]
    if latest["resultCode"] != 200 or len(latest["showList"]) != 1:
        raise ValueError("中指未返回当期新建商品住宅成交数据")
    columns = {v["value"]: (str(i), v["unit"]) for i, v in enumerate(latest["indexs"])}
    units_key, units_unit = columns["dealNum"]
    area_key, area_unit = columns["dealArea"]
    current = latest["showList"][0]
    month = current["row_0"]
    if not valid_month(month) or units_unit != "套" or area_unit != "万㎡":
        raise ValueError("中指月度成交表的月份或计量单位异常")

    graph = data["dealMonth"]
    series_columns = {v["name"]: v for v in graph["schema"]}
    area = series_columns["dealArea"]
    if area["unit"] != area_unit:
        raise ValueError("中指成交面积历史序列计量单位异常")
    rows = {}
    for values in graph["data"]:
        date = str(values[series_columns["date"]["index"]])
        if re.fullmatch(r"\d{2}-\d{2}", date):
            date = f"20{date}"
        value = values[area["index"]]
        if valid_month(date) and date < month and value not in (None, "", "--"):
            rows[date] = {"month": date, "market": "new", "area_m2": _integer(value, 10000),
                          "source_url": CIH_NEW}
    rows[month] = {"month": month, "market": "new", "area_m2": _integer(current[area_key], 10000),
                   "units": _integer(current[units_key]), "units_rounded": "0", "source_url": CIH_NEW}
    return list(rows.values()), month, {}


def fetch_new():
    return parse_new_data(fetch_cih._ssr(CIH_NEW)["data"])


def parse_sizes(response, first, last):
    if response.get("success") is not True:
        raise ValueError("统计局未返回有效的面积分档指数")
    indicators = {identifier: (band, field) for band, ids in SIZE_IDS.items()
                  for identifier, field in zip(ids, ("mom_pct", "yoy_pct"))}
    rows = {}
    for period in response["data"]:
        month = month_str(period["code"])
        if not valid_month(month) or not first <= month <= last:
            continue
        for value in period.get("values") or []:
            key = indicators.get(value.get("_id"))
            raw = value.get("value")
            if key is None or raw in (None, ""):
                continue
            index = float(raw)
            if not math.isfinite(index) or index <= 0 or value.get("da") != CITIES70[PRIMARY]:
                raise ValueError(f"统计局面积分档返回异常数据：{month}")
            band, field = key
            row = rows.setdefault((band, month), {"band": band, "month": month})
            row[field] = round(index - 100, 2)
    return list(rows.values())


def fetch_sizes(latest):
    period = latest or now_iso()[:7]
    year = int(period[:4])
    start = f"{year - 2:04d}-01"
    response = fetch_nbs.fetch_indices(
        PRIMARY, month_code(period), month_code(start),
        indicator_ids=[identifier for ids in SIZE_IDS.values() for identifier in ids],
    )
    rows = parse_sizes(response, start, period)
    if not rows:
        raise ValueError("统计局面积分档指数为空")
    return rows, latest or max(row["month"] for row in rows), {}


def _merge_rows(cache, incoming, group):
    changed = False
    for row in incoming:
        key = (row[group], row["month"])
        existing = cache.get(key, {})
        values = {field: str(value) for field, value in row.items() if value is not None}
        # 月度卡片优先于滚动图。同月历史值可以补缺。
        if group == "market" and row.get("units") is None and existing.get("units"):
            values.pop("area_m2", None)
        merged = {**existing, **values}
        if merged != existing:
            cache[key] = merged
            changed = True
    return changed


def refresh(meta):
    """更新三个来源。单源异常时保留已存数据和月份。"""
    previous = meta.get("nanjing", {})
    nbs = meta.get("nbs70", {})
    hint = nbs.get("latest") if nbs.get("status") != "error" else None
    trades = nanjing.read(nanjing.TRADE_FILE, "market")
    sizes = nanjing.read(nanjing.SIZE_FILE, "band")
    status = {}
    trade_changed = size_changed = False
    for key in ("new", "esf", "sizes"):
        old = previous.get(key, {})
        existing = {month: row for (market, month), row in trades.items() if market == key}
        try:
            if key == "sizes":
                if hint and old.get("status") == "ok" and old.get("latest") == hint and all(
                    (band, hint) in sizes for band in SIZE_IDS
                ):
                    status[key] = old
                    continue
                rows, expected, errors = fetch_sizes(hint)
                changed = size_changed = _merge_rows(sizes, rows, "band")
                months = {month for _, month in sizes}
                complete = all(sizes.get((band, expected), {}).get(field) not in (None, "")
                               for band in SIZE_IDS for field in ("mom_pct", "yoy_pct"))
            else:
                rows, expected, errors = fetch_new() if key == "new" else fetch_esf(existing)
                changed = _merge_rows(trades, rows, "market")
                trade_changed |= changed
                months = {month for market, month in trades if market == key}
                complete = expected in months and expected not in errors
            info = {"status": "ok" if complete else "partial",
                    "latest": max(months, default=old.get("latest")),
                    "last_success_at": now_iso() if changed else old.get("last_success_at")}
            if errors:
                info["errors"] = errors
            if not complete:
                info["expected"] = expected
            status[key] = info
        except (RuntimeError, ValueError, KeyError, TypeError, ArithmeticError) as error:
            months = {month for _, month in sizes} if key == "sizes" else existing
            status[key] = {"status": "error", "latest": max(months, default=None),
                           "last_success_at": old.get("last_success_at"), "error": str(error)}
    if trade_changed:
        nanjing.save(nanjing.TRADE_FILE, trades, nanjing.TRADE_FIELDS)
    if size_changed:
        nanjing.save(nanjing.SIZE_FILE, sizes, nanjing.SIZE_FIELDS)
    meta["nanjing"] = status
    return status
