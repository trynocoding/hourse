"""中指百城抓取（共识 D4）。

载体（2026-12-01 实测）：
- 数据页 SSR（newHouse.html / esfHouse.html）：当月 100 城逐城表 cityIndexInfo + 全国滚动约12月 chartData。
- 新闻稿页 SSR：data.landDataInfo.{newHouse,esfHouse}TopInfo 含全国精确汇总（4位小数），
  newsDetail.newsSummary 含百城字样可作校验。正文 city 细节为 PNG，不可解析。
- market 栏目归档列表 ?pageNum=N（10条/页，共约209页，公开深度约 2022-03 起）。
  百城月报发布于次月 1 日前后（day<=4 候选），URL = /news/<发布日>/<dataId>.html。
- 2015-01–2022-02 全国汇总由搜索回补代理另行采集（data/search_backfill_*.csv），本模块不覆盖。
"""
import json
import re
import time
from datetime import date

from .common import http, now_iso, prev_month, valid_month
from .config import CIH_SSR_NEW, CIH_SSR_ESF
from . import store

MARKET_LIST = "https://www.cih-index.com/industrydata/industrynews/market.html"
SSR_URLS = {"new": CIH_SSR_NEW, "esf": CIH_SSR_ESF}
EXPECTED_CITIES = 100
REQUIRED = ("avg_price", "mom_pct", "yoy_pct")


def _ssr(url):
    html = http(url, raw=True, timeout=60)
    m = re.search(r"__INITIAL_STATE__\s*=\s*", html)
    if not m:
        raise RuntimeError(f"无 SSR state: {url}")
    st, _ = json.JSONDecoder().raw_decode(html[m.end():])
    return st


def _norm_month(value, reference=None):
    raw = str(value or "").strip()
    match = re.fullmatch(r"(\d{4})(?:[.-]|年)(\d{1,2})月?", raw)
    if match:
        month = f"{match[1]}-{int(match[2]):02d}"
        if valid_month(month):
            return month
    if reference and re.fullmatch(r"\d{1,2}月?", raw):
        number = int(raw.removesuffix("月"))
        if 1 <= number <= 12:
            year, limit = map(int, reference.split("-"))
            return f"{year - (number > limit):04d}-{number:02d}"
    raise ValueError(f"无法解析月份: {value!r}")


def _find_news(o):
    if isinstance(o, dict):
        if "newsData" in o:
            return o["newsData"]
        for v in o.values():
            r = _find_news(v)
            if r:
                return r
    elif isinstance(o, list):
        for v in o:
            r = _find_news(v)
            if r:
                return r
    return None


def _national_row(ti, prov, ts, reference=None):
    return {
        "city": "全国", "month": _norm_month(ti.get("date"), reference),
        "avg_price": ti.get("average"),
        "mom_pct": ti.get("averageHuanBi"), "yoy_pct": ti.get("averageTongBi"),
        "prov": prov, "fetched_at": ts,
    }


def _market_snapshot(market, url, ts):
    data = _ssr(url)["data"]
    month = _norm_month(data["topInfoDate"])
    national = [_national_row(row, "cih_ssr", ts, month) for row in data.get("chartData") or []
                if str(row.get("city", "")).startswith("全国")]
    national = [row for row in national if row["month"] <= month]
    top = data.get("topInfo") or {}
    if top.get("average") not in (None, ""):
        national.append(_national_row({**top, "date": month}, "cih_ssr", ts))

    cities = [{
        "city": row["city"], "month": _norm_month(row.get("date"), month),
        "avg_price": row.get("average"), "mom_pct": row.get("averageHuanBi"),
        "yoy_pct": row.get("averageTongBi"), "prov": "cih_ssr", "fetched_at": ts,
    } for row in data.get("cityIndexInfo") or []]
    valid_cities = {
        row["city"] for row in cities if row["month"] == month
        and all(row[field] not in (None, "") for field in REQUIRED)
    }
    report = {"month": month, "city_count": len(valid_cities)}
    report["national"] = store.upsert("cih100", f"national_{market}", national)
    if len(cities) == len(valid_cities) == EXPECTED_CITIES:
        report["city"] = store.upsert("cih100", f"city_{market}", cities)
    else:
        report["error"] = f"{month} 城市快照覆盖 {len(valid_cities)}/{EXPECTED_CITIES}，上游返回 {len(cities)} 行"
    return report


def snapshot():
    """独立验证和写入新房与二手房快照。"""
    ts = now_iso()
    report = {}
    for market, url in SSR_URLS.items():
        try:
            report[market] = _market_snapshot(market, url, ts)
        except (RuntimeError, KeyError, TypeError, ValueError) as error:
            report[market] = {"error": str(error)}
    return report


def recent_news():
    """优先发现市场归档上的百城月报，归档异常时尝试首页。"""
    try:
        listed = _find_news(_ssr(MARKET_LIST + "?pageNum=1"))
        links = []
        for row in listed["result"]:
            summary = (row.get("normalColumnData") or {}).get("summary") or ""
            headline = row.get("combinedTitle") or ""
            if "百城价格指数" not in headline and not re.search(
                    r"百城(?:二手|新建)住宅(?:均价|平均价格)", summary):
                continue
            day = date.fromisoformat(row["newsDay"][:10])
            links.append((f"https://www.cih-index.com/news/{day}/{row['dataId']}.html",
                          prev_month(day.isoformat()[:7])))
        return list(dict.fromkeys(links)), None
    except (RuntimeError, KeyError, TypeError, ValueError) as error:
        archive_error = str(error)

    html = http("https://www.cih-index.com/", raw=True, timeout=60)
    links = re.findall(r"""href=["'](/news/(\d{4}-\d{2}-\d{2})/\d+\.html)["']""", html)
    return list(dict.fromkeys(
        ("https://www.cih-index.com" + path, prev_month(day[:7]))
        for path, day in links if 1 <= int(day[-2:]) <= 7 and valid_month(day[:7])
    )), archive_error


def _parse_text(text, expect):
    """从新闻稿正文/摘要解析全国汇总（历史文章 SSR topInfo 为实时当月，不可用）。"""
    rows = {}
    pat = re.compile(
        r"百城(二手|新建)住宅(?:均价|平均价格)\s*[为是]?\s*(\d+(?:\.\d+)?)\s*元/平方米"
        r"[^。]{0,40}?环比(上涨|下跌|持平)\s*(\d+(?:\.\d+)?)?\s*[%％]?"
        r"[^。]{0,60}?同比(上涨|下跌|持平)\s*(\d+(?:\.\d+)?)?\s*[%％]?")
    for m in pat.finditer(text):
        market = "esf" if m.group(1) == "二手" else "new"
        if market in rows:
            continue

        def pct(direction, num):
            if direction == "持平":
                return 0.0
            v = float(num) if num else None
            return v if direction == "上涨" else (-v if v is not None else None)

        rows[market] = {
            "city": "全国", "month": expect, "avg_price": float(m.group(2)),
            "mom_pct": pct(m.group(3), m.group(4)), "yoy_pct": pct(m.group(5), m.group(6)),
            "prov": "cih_news", "fetched_at": now_iso(),
        }
    return rows


def news_national(url, expect=None):
    """从月报正文确认数据月份和市场，再采用匹配月份的精确 SSR 值。"""
    if expect is None:
        match = re.search(r"/news/(\d{4}-\d{2}-\d{2})/", url)
        if not match:
            raise ValueError(f"无法从链接确定发布日: {url}")
        expect = prev_month(match[1][:7])

    data = _ssr(url)["data"]
    detail = data.get("newsDetail") or {}
    summary = detail.get("newsSummary") or ""
    content = re.sub(r"<[^>]+>", " ", detail.get("newscontent") or "")
    text = summary + " " + content
    year, month = expect.split("-")
    if not re.search(rf"{year}\s*年\s*0?{int(month)}\s*月", text):
        return {}, summary

    rows = _parse_text(text, expect)
    land = data.get("landDataInfo") or {}
    for market, key in (("new", "newHouseTopInfo"), ("esf", "esfHouseTopInfo")):
        top = land.get(key) or {}
        if market not in rows or top.get("average") in (None, ""):
            continue
        try:
            explicit_date = land.get(f"{key}Date") or data.get(f"{key}Date")
            row = _national_row({**top, "date": explicit_date or top.get("date")}, "cih_news", now_iso())
        except ValueError:
            continue
        if row["month"] == expect:
            rows[market].update({field: row[field] for field in REQUIRED if row[field] not in (None, "")})
    return rows, summary


def archive_backfill(max_pages=209, sleep=0.3):
    """market 栏目归档 → 逐月百城新闻稿 → 全国汇总。返回 {month: {market: row}}。"""
    candidates = []
    for pn in range(1, max_pages + 1):
        try:
            nd = _find_news(_ssr(MARKET_LIST + f"?pageNum={pn}"))
        except Exception as e:  # noqa: BLE001
            print(f"列表页 {pn} 失败: {e}")
            continue
        for r in (nd or {}).get("result") or []:
            day = r.get("newsDay") or ""
            if len(day) >= 10 and int(day[8:10]) <= 4 and r.get("dataId"):
                candidates.append((day[:10], str(r["dataId"])))
        time.sleep(sleep)
    print(f"候选新闻稿 {len(candidates)} 篇")

    found = {}
    for pub_date, data_id in candidates:
        url = f"https://www.cih-index.com/news/{pub_date}/{data_id}.html"
        expect = prev_month(pub_date[:7])
        try:
            rows, _ = news_national(url, expect)
        except Exception as e:  # noqa: BLE001
            print(f"  {url} 失败: {e}")
            time.sleep(sleep)
            continue
        if not rows:
            time.sleep(sleep)
            continue
        for market, row in rows.items():
            found.setdefault(row["month"], {})[market] = row
        time.sleep(sleep)

    ts_rows = {"new": [], "esf": []}
    for month, mk in sorted(found.items()):
        for market, row in mk.items():
            ts_rows[market].append(row)
    for market in ("new", "esf"):
        # 只补缺口：已有月份保留更高精度的 SSR/快照值，不被新闻稿两位小数覆盖
        have = {m for (_, m) in store.load("cih100", f"national_{market}")}
        rows = [r for r in ts_rows[market] if r["month"] not in have]
        a, u, t = store.upsert("cih100", f"national_{market}", rows)
        print(f"national_{market}: +{a} ~{u} 总{t}")
    return found


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "snapshot"
    if cmd == "snapshot":
        print(json.dumps(snapshot(), ensure_ascii=False, indent=1))
    elif cmd == "archive":
        found = archive_backfill()
        months = sorted(found)
        print(f"归档覆盖 {len(months)} 个月: {months[0] if months else '-'} → {months[-1] if months else '-'}")
    elif cmd == "news":
        rows, summary = news_national(sys.argv[2])
        print(summary[:150])
        print(json.dumps(rows, ensure_ascii=False, indent=1))