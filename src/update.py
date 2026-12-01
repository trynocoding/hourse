"""每日幂等更新入口（共识 A2）：探测新数据 → 抓取 → 信号 → 面板 → meta。

GHA schedule 每日运行；无新数据时仅刷新快照与面板（幂等）。
手动：python3 -m src.update
"""
import json
import re

from .common import http, load_meta, save_meta, now_iso, month_code
from .config import PRIMARY
from . import fetch_nbs, fetch_cih, fetch_eastmoney, signals, store


def update_nbs(meta):
    latest = fetch_nbs.latest_month()
    if not latest:
        return {"error": "无法探测最新月份"}
    cur = store.load("nbs70", "esf")
    stored_max = max((m for (_, m) in cur), default="")
    info = {"latest": latest, "stored_max": stored_max}
    if latest > stored_max:
        ok, failed = fetch_nbs.backfill(month_code(latest), sleep=0.4, start=month_code(latest))
        info["new_month_fetched"] = latest
        info["failed_cities"] = failed
        # 东财交叉校验 + 缺位补位（D5）
        try:
            checked, mm = fetch_eastmoney.cross_check(latest)
            info["cross_check"] = {"checked": checked, "mismatches": mm}
            if failed:
                n = fetch_eastmoney.fallback_upsert(latest)
                info["eastmoney_fallback_rows"] = n
        except Exception as e:  # noqa: BLE001
            info["cross_check_error"] = str(e)
    meta["nbs70"] = {**meta.get("nbs70", {}), **info, "fetched_at": now_iso()}
    return info


def update_cih(meta):
    info = {}
    # 数据页快照（当月百城 + 全国滚动12月），幂等
    try:
        info["snapshot"] = fetch_cih.snapshot()
    except Exception as e:  # noqa: BLE001
        info["snapshot_error"] = str(e)
    # 首页新闻链接 → 新百城文章（每月1日）
    seen = set(meta.get("cih_news_seen", []))
    try:
        html = http("https://www.cih-index.com/", raw=True, timeout=60)
        links = re.findall(r'href="(/news/(\d{4}-\d{2}-\d{2})/(\d+)\.html)"', html)
        for path, day, data_id in links:
            if data_id in seen:
                continue
            url = "https://www.cih-index.com" + path
            try:
                rows, summary = fetch_cih.news_national(url, prev_month(day[:7]))
            except Exception:  # noqa: BLE001
                continue
            if "百城" in summary and rows:
                for market, row in rows.items():
                    store.upsert("cih100", f"national_{market}", [row])
                info.setdefault("news_added", []).append({"id": data_id, "month": next(iter(rows.values()))["month"]})
            seen.add(data_id)
    except Exception as e:  # noqa: BLE001
        info["news_error"] = str(e)
    meta["cih_news_seen"] = sorted(seen)[-500:]
    meta["cih100"] = {**meta.get("cih100", {}), **info, "fetched_at": now_iso()}
    return info


def main():
    meta = load_meta()
    nbs_info = update_nbs(meta)
    cih_info = update_cih(meta)
    rows = signals.compute_all()
    from .common import write_csv
    fields = ["city", "month", "source", "state", "window", "mom_pct", "yoy_pct",
              "new_mom_pct", "divergence", "breadth", "breadth_up", "breadth_total", "derived_base"]
    write_csv("data/signals.csv", rows, fields)
    from .build_panel import build
    build()
    meta["last_update"] = now_iso()
    save_meta(meta)
    print(json.dumps({"nbs": nbs_info, "cih": cih_info, "signals_rows": len(rows)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()