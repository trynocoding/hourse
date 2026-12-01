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

from .common import http, now_iso, prev_month
from .config import CIH_SSR_NEW, CIH_SSR_ESF
from . import store

MARKET_LIST = "https://www.cih-index.com/industrydata/industrynews/market.html"
SSR_URLS = {"new": CIH_SSR_NEW, "esf": CIH_SSR_ESF}


def _ssr(url):
    html = http(url, raw=True, timeout=60)
    m = re.search(r"__INITIAL_STATE__\s*=\s*", html)
    if not m:
        raise RuntimeError(f"无 SSR state: {url}")
    st, _ = json.JSONDecoder().raw_decode(html[m.end():])
    return st


def _norm_month(s):
    """'2026年11月' 或 '2026-11' -> '2026-11'"""
    if re.match(r"^\d{4}-\d{2}$", s or ""):
        return s
    m = re.match(r"(\d{4})\.(\d{1,2})$", s or "")
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.match(r"(\d{4})年(\d{1,2})月", s or "")
    if not m:
        raise ValueError(f"无法解析月份: {s}")
    return f"{m.group(1)}-{int(m.group(2)):02d}"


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


def _national_row(ti, prov, ts):
    return {
        "city": "全国", "month": _norm_month(ti.get("date")),
        "avg_price": ti.get("average"),
        "mom_pct": ti.get("averageHuanBi"), "yoy_pct": ti.get("averageTongBi"),
        "prov": prov, "fetched_at": ts,
    }


def snapshot():
    """当月百城逐城 + 全国滚动12月（SSR 数据页）。"""
    ts = now_iso()
    report = {}
    for market, url in SSR_URLS.items():
        d = _ssr(url)["data"]
        nat = [_national_row(r, "cih_ssr", ts) for r in d.get("chartData") or []
               if str(r.get("city", "")).startswith("全国")]
        ti = d.get("topInfo") or {}
        if ti.get("average") is not None and d.get("topInfoDate"):
            nat.append(_national_row({**ti, "date": d["topInfoDate"]}, "cih_ssr", ts))
        cities = []
        for r in d.get("cityIndexInfo") or []:
            cities.append({
                "city": r["city"], "month": _norm_month(r.get("date")),
                "avg_price": r.get("average"),
                "mom_pct": r.get("averageHuanBi"), "yoy_pct": r.get("averageTongBi"),
                "prov": "cih_ssr", "fetched_at": ts,
            })
        a1, u1, t1 = store.upsert("cih100", f"national_{market}", nat)
        a2, u2, t2 = store.upsert("cih100", f"city_{market}", cities)
        report[market] = {"national": (a1, u1, t1), "city": (a2, u2, t2),
                          "month": cities[0]["month"] if cities else None}
        time.sleep(0.4)
    return report


def _parse_text(text, expect):
    """从新闻稿正文/摘要解析全国汇总（历史文章 SSR topInfo 为实时当月，不可用）。"""
    rows = {}
    pat = re.compile(
        r"百城(二手|新建)住宅(?:均价|平均价格)\s*[为是]?\s*(\d+(?:\.\d+)?)\s*元/平方米"
        r"[^。]{0,40}?环比(上涨|下跌|持平)\s*(\d+(?:\.\d+)?)?\s*%?"
        r"[^。]{0,60}?同比(上涨|下跌|持平)\s*(\d+(?:\.\d+)?)?\s*%?")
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
    """单篇新闻稿 → 全国 new/esf 行 + 校验用 summary。

    expect='YYYY-MM' 时：SSR topInfo 仅在其月份等于 expect 时采用（topInfo 是实时当月数据），
    否则解析 newsSummary/newscontent 文本，并要求正文出现 expect 的中文月份。
    """
    d = _ssr(url)["data"]
    ld = d.get("landDataInfo") or {}
    ts = now_iso()
    rows = {}
    for market, key in (("new", "newHouseTopInfo"), ("esf", "esfHouseTopInfo")):
        ti = ld.get(key)
        if ti and ti.get("average") is not None:
            row = _national_row(ti, "cih_news", ts)
            if expect is None or row["month"] == expect:
                rows[market] = row
    detail = d.get("newsDetail") or {}
    summary = detail.get("newsSummary") or ""
    if expect is not None and len(rows) < 2:
        y, mo = expect.split("-")
        cn = f"{y}年{int(mo)}月"
        content = re.sub(r"<[^>]+>", " ", detail.get("newscontent") or "")
        text = summary + " " + content
        if cn in text:
            for market, row in _parse_text(text, expect).items():
                rows.setdefault(market, row)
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
            rows, summary = news_national(url, expect)
        except Exception as e:  # noqa: BLE001
            print(f"  {url} 失败: {e}")
            time.sleep(sleep)
            continue
        if "百城" not in summary or not rows:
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