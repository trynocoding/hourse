
"""南京月报的成交量、面积分档价格及同月量价比较。"""
from pathlib import Path

from . import common
from .common import prev_month
from .config import PRIMARY

TRADE_FILE = "nanjing_trades.csv"
SIZE_FILE = "nanjing_esf_size_prices.csv"
TRADE_FIELDS = ("month", "market", "units", "area_m2", "units_rounded", "source_url", "published_date")
SIZE_FIELDS = ("month", "band", "mom_pct", "yoy_pct")

SIZE_BANDS = {
    "up_to_90": "90㎡及以下",
    "90_to_144": "90–144㎡",
    "over_144": "144㎡以上",
}
MARKET_LABELS = {"new": "新建商品住宅", "esf": "二手住宅"}
TRADE_SOURCES = {
    "new": "中指云 · 新建商品住宅（不含保障性住房）",
    "esf": "南京市房地产市场监测分析中心 · 全市二手住宅网签",
}


def read(filename, group):
    return {(row[group], row["month"]): row
            for row in common.read_csv(Path(common.DATA_DIR) / filename)}


def save(filename, rows, fields):
    ordered = sorted(rows.values(), key=lambda row: (row["month"], row[fields[1]]))
    return common.write_csv(Path(common.DATA_DIR) / filename, ordered, fields)


def _pct(value, prior):
    if value is None or prior is None or prior == 0:
        return None
    return round((value / prior - 1) * 100, 1)


def _last_year(month):
    return f"{int(month[:4]) - 1:04d}-{month[5:]}"


def _three_months(series, month):
    previous = prev_month(month)
    values = [series.get(m) for m in (prev_month(previous), previous, month)]
    return None if any(value is None for value in values) else sum(values)


def market_state(volume_mom, price_mom):
    if volume_mom is None or price_mom is None:
        return None
    if volume_mom == price_mom == 0:
        return "量价持平"
    if volume_mom > 0 and price_mom > 0:
        return "量价齐升"
    if volume_mom < 0 and price_mom < 0:
        return "量价齐跌"
    volume = "升" if volume_mom > 0 else "缩" if volume_mom < 0 else "稳"
    price = "升" if price_mom > 0 else "跌" if price_mom < 0 else "稳"
    return f"量{volume}价{price}"


def collect(tables):
    trades = read(TRADE_FILE, "market")
    size_rows = read(SIZE_FILE, "band")
    markets = {}
    for market in MARKET_LABELS:
        areas = {month: int(row["area_m2"]) for (kind, month), row in trades.items()
                 if kind == market and row.get("area_m2") not in ("", None)}
        prices = {month: float(row["mom_pct"]) for (city, month), row in tables["nbs70", market].items()
                  if city == PRIMARY and row.get("mom_pct") not in ("", None)}
        month = max(areas, default=None)
        price_month = max(prices, default=None)
        markets[market] = {"areas": areas, "price_month": price_month, "latest": None}
        if not month:
            continue
        row = trades[market, month]
        volume_mom = _pct(areas[month], areas.get(prev_month(month)))
        prior_year = _last_year(month)
        trailing = _three_months(areas, month)
        price_mom = prices.get(month) if price_month == month else None
        markets[market]["latest"] = {
            **row, "area_m2": areas[month], "units": int(row["units"]) if row.get("units") else None,
            "volume_mom": volume_mom, "volume_yoy": _pct(areas[month], areas.get(prior_year)),
            "year_ago_area": areas.get(prior_year),
            "trailing": trailing, "trailing_yoy": _pct(trailing, _three_months(areas, prior_year)),
            "price_mom": price_mom, "state": market_state(volume_mom, price_mom),
        }

    size = {"mom": {}, "yoy": {}}
    for band in SIZE_BANDS:
        for metric in size:
            field = f"{metric}_pct"
            size[metric][band] = {month: float(row[field]) for (kind, month), row in size_rows.items()
                                  if kind == band and row.get(field) not in ("", None)}
    latest = max((month for series in size["mom"].values() for month in series), default=None)
    return {"markets": markets, "size": size, "size_month": latest,
            "trade_rows": sorted(trades.values(), key=lambda row: (row["month"], row["market"]), reverse=True)}
