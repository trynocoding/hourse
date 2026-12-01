"""统计局新版 API 抓取（70城主路径，共识 D5）。

实测要点：
- esData 多城市 das 只返回第一个城市 → 逐城请求，单城全历史 6 指标一次取回（262月×6=1572值，无上限问题）。
- 环比/同比有效起点 2006-01（2005 为空）；官方定基 2011–2022 有值（跨基期轮换），2023 起为空。
- 指数形式值换算：pct = value - 100。
"""
import math
import time

from .common import http, month_code, month_str, now_iso, valid_month
from .config import IND, IND_BY_ID, NBS_CID, NBS_DATA, NBS_ROOT, CITIES70
from . import store

START = "200501MM"  # 请求起点；有效数据自 2006-01


def _payload(city, code, start, end):
    return {
        "cid": NBS_CID, "rootId": NBS_ROOT,
        "indicatorIds": list(IND.values()),
        "das": [{"text": city, "value": code}],
        "dts": [f"{start}-{end}"], "showType": 1,
    }


def parse(resp):
    """esData 响应 → {"new": {month: {...}}, "esf": {month: {...}}}"""
    out = {"new": {}, "esf": {}}
    for m in resp.get("data") or []:
        month = month_str(m["code"])
        if not valid_month(month):
            raise ValueError(f"统计局返回非法月份: {m['code']!r}")
        for v in m.get("values") or []:
            key = IND_BY_ID.get(v.get("_id"))
            if not key:
                continue
            market, caliber = key.split("_")
            slot = out[market].setdefault(month, {"mom_pct": None, "yoy_pct": None, "fixed_base_official": None})
            val = v.get("value")
            if val in (None, ""):
                continue
            f = float(val)
            if not math.isfinite(f):
                raise ValueError(f"统计局返回非法数值: {val!r}")
            if caliber == "fix":
                slot["fixed_base_official"] = f
            else:
                slot[f"{caliber}_pct"] = round(f - 100.0, 2)
    return out


def fetch_indices(city, end, start=START, *, indicator_ids=None):
    payload = _payload(city, CITIES70[city], start, end)
    if indicator_ids is not None:
        payload["indicatorIds"] = list(indicator_ids)
    return http(NBS_DATA, payload, timeout=90)


def fetch_city(city, end, start=START):
    return parse(fetch_indices(city, end, start))


def latest_month(end_hint=None):
    """以北京二手环比探测最新可用月份。"""
    from datetime import datetime
    from .common import CST
    now = datetime.now(CST)
    end = end_hint or f"{now.year}{now.month:02d}MM"
    start = f"{int(end[:4]) - 1:04d}01MM"
    resp = http(NBS_DATA, _payload("北京", CITIES70["北京"], start, end), timeout=60)
    return max((month for month, row in parse(resp)["esf"].items()
                if month <= month_str(end) and row["mom_pct"] is not None), default=None)


def backfill(end, sleep=0.5, cities=None, start=START):
    """回补 70城（start=end 时仅抓单月，用于月度更新）。返回 (ok_cities, failed_cities)。"""
    ok, failed = [], []
    pending = {"new": [], "esf": []}
    ts = now_iso()
    cities = list(CITIES70) if cities is None else cities
    first, last = month_str(start), month_str(end)
    if not valid_month(first) or not valid_month(last) or first > last:
        raise ValueError(f"非法回补区间: {start}–{end}")
    for index, city in enumerate(cities, 1):
        try:
            data = fetch_city(city, end, start=start)
            counts = {}
            for market, months in data.items():
                rows = [
                    {"city": city, "month": month, **values, "prov": "nbs_api", "fetched_at": ts}
                    for month, values in months.items()
                    if first <= month <= last and any(value is not None for value in values.values())
                ]
                pending[market].extend(rows)
                counts[market] = len(rows)
            (ok if any(counts.values()) else failed).append(city)
            print(f"[{index}/{len(cities)}] {city}: 新房 {counts['new']} 月 / 二手 {counts['esf']} 月")
        except (RuntimeError, TypeError, ValueError, KeyError) as error:
            failed.append(city)
            print(f"[{index}/{len(cities)}] {city}: {error}")
        if index < len(cities):
            time.sleep(sleep)
    for market, rows in pending.items():
        if rows:
            store.upsert("nbs70", market, rows)
    return ok, failed


if __name__ == "__main__":
    import sys
    latest = sys.argv[1] if len(sys.argv) > 1 else latest_month()
    if not latest:
        raise SystemExit("无法探测统计局最新月份")
    end = month_code(latest) if valid_month(latest) else latest
    print("回补至", end)
    ok, failed = backfill(end)
    print(f"完成: {len(ok)} 城成功, 失败/全空: {failed}")