"""统计局新版 API 抓取（70城主路径，共识 D5）。

实测要点：
- esData 多城市 das 只返回第一个城市 → 逐城请求，单城全历史 6 指标一次取回（262月×6=1572值，无上限问题）。
- 环比/同比有效起点 2006-01（2005 为空）；官方定基 2011–2022 有值（跨基期轮换），2023 起为空。
- 指数形式值换算：pct = value - 100。
"""
import time

from .common import http, month_code, month_str, now_iso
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
            if caliber == "fix":
                slot["fixed_base_official"] = f
            else:
                slot[f"{caliber}_pct"] = round(f - 100.0, 2)
    return out


def fetch_city(city, end, start=START):
    code = CITIES70[city]
    resp = http(NBS_DATA, _payload(city, code, start, end), timeout=90)
    return parse(resp)


def latest_month(end_hint=None):
    """以北京二手环比探测最新可用月份。"""
    from datetime import datetime
    from .common import CST
    now = datetime.now(CST)
    end = end_hint or f"{now.year}{now.month:02d}MM"
    resp = http(NBS_DATA, _payload("北京", CITIES70["北京"], "202501MM", end), timeout=60)
    months = [month_str(m["code"]) for m in resp.get("data") or []
              if any(v.get("value") not in (None, "") for v in m.get("values") or [])]
    return max(months) if months else None


def backfill(end, sleep=0.5, cities=None, start=START):
    """回补 70城（start=end 时仅抓单月，用于月度更新）。返回 (ok_cities, failed_cities)。"""
    ok, failed = [], []
    ts = now_iso()
    for i, city in enumerate(cities or list(CITIES70)):
        try:
            data = fetch_city(city, end, start=start)
            rows = {"new": [], "esf": []}
            for market in ("new", "esf"):
                for month, slot in data[market].items():
                    if slot["mom_pct"] is None and slot["yoy_pct"] is None and slot["fixed_base_official"] is None:
                        continue
                    rows[market].append({"city": city, "month": month, **slot, "prov": "nbs_api", "fetched_at": ts})
            if not rows["new"] and not rows["esf"]:
                failed.append(city)
                print(f"[{i+1}/70] {city}: 全空（代码错误或不在样本）")
                continue
            for market in ("new", "esf"):
                store.upsert("nbs70", market, rows[market])
            ok.append(city)
            print(f"[{i+1}/70] {city}: new {len(rows['new'])} 月 / esf {len(rows['esf'])} 月")
        except Exception as e:  # noqa: BLE001
            failed.append(city)
            print(f"[{i+1}/70] {city}: 失败 {e}")
        time.sleep(sleep)
    return ok, failed


if __name__ == "__main__":
    import sys
    end = sys.argv[1] if len(sys.argv) > 1 else latest_month()
    print("回补至", end)
    ok, failed = backfill(end)
    print(f"完成: {len(ok)} 城成功, 失败/全空: {failed}")