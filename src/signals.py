"""择机信号计算（共识 S1–S4）。

三态：回暖确认（出手窗口）> 筑底观察（观察窗口）> 仍在下行；序列不足3个月判"数据不足"。
主信号：南京二手房环比（70城口径）。苏州走百城口径，仅对照。
推算定基：环比链式，2015-01=100（共识 D6，派生口径）。
"""
from collections import Counter
from pathlib import Path

from .common import prev_month
from .config import SIG, PRIMARY, COMPARE, CITIES70, DERIVED_BASE_MONTH
from . import common, store

STATES = ("回暖确认", "筑底观察", "仍在下行", "数据不足")
WINDOW = {"回暖确认": "出手窗口", "筑底观察": "观察窗口", "仍在下行": "—", "数据不足": "—"}
FIELDS = ["city", "month", "source", "state", "window", "mom_pct", "yoy_pct",
          "new_mom_pct", "divergence", "breadth", "breadth_up", "breadth_total", "derived_base"]


def derived_fixed_base(mom_series, base_month=DERIVED_BASE_MONTH):
    """{month: pct} → {month: index}，基期=100，逐月链式；断链处跳过。"""
    idx = {}
    for m in sorted(mom_series):
        if m < base_month:
            continue
        v = mom_series[m]
        if m == base_month:
            idx[m] = 100.0
            continue
        pm = prev_month(m)
        if v is None or pm not in idx:
            continue
        idx[m] = round(idx[pm] * (1 + v / 100.0), 2)
    return idx


def classify(mom_hist, yoy_hist, month):
    """三态判定（S1）。mom_hist/yoy_hist: {month: pct|None}。"""
    window = [prev_month(prev_month(month)), prev_month(month), month]
    m = [mom_hist.get(x) for x in window]
    y = [yoy_hist.get(x) for x in window]
    if any(v is None for v in m):
        return "数据不足"
    if all(v >= 0 for v in m):
        if y[-1] is not None and y[-1] >= 0:
            return "回暖确认"
        if any(v is None for v in y):
            return "数据不足"
        if y[0] < y[1] < y[2]:
            return "回暖确认"
    narrowing = all(v < 0 for v in m) and m[0] < m[1] < m[2]
    flat = all(abs(v) <= SIG["bottom_flat_band"] for v in m)
    if narrowing or flat:
        return "筑底观察"
    return "仍在下行"


def breadth_by_month(rows):
    """一次汇总 70 城二手房各月的 (占比, 环比非负城市数, 有效城市数)。"""
    sample = Counter()
    nonnegative = Counter()
    for (city, month), row in rows.items():
        value = row.get("mom_pct")
        if city not in CITIES70 or value in (None, ""):
            continue
        sample[month] += 1
        nonnegative[month] += float(value) >= 0
    return {month: (round(nonnegative[month] / total, 4), nonnegative[month], total)
            for month, total in sample.items()}


def breadth(month):
    return breadth_by_month(store.load("nbs70", "esf")).get(month, (None, 0, 0))


def divergence(new_mom, esf_mom):
    """新房/二手背离（S2）：最新环比方向相反。"""
    if new_mom is None or esf_mom is None:
        return False
    return new_mom * esf_mom < 0


def city_series(city, tables=None):
    """70 城样本走统计局序列，其余对照城市走百城序列。"""
    source, esf_market, new_market = (
        ("nbs70", "esf", "new") if city in CITIES70 else ("cih100", "city_esf", "city_new")
    )
    load = store.load if tables is None else lambda src, market: tables[src, market]
    esf, new = load(source, esf_market), load(source, new_market)
    return (store.series(source, esf_market, city, "mom_pct", esf),
            store.series(source, esf_market, city, "yoy_pct", esf),
            store.series(source, new_market, city, "mom_pct", new), source)


def compute_all(start="2015-01", *, tables=None, monthly_breadth=None):
    """逐月计算目标城市信号 + 广度 + 背离 + 推算定基。返回行列表。"""
    if tables is None:
        tables = store.load_all()
    if monthly_breadth is None:
        monthly_breadth = breadth_by_month(tables["nbs70", "esf"])
    rows = []
    for city in [PRIMARY] + COMPARE:
        esf, esf_yoy, new, src = city_series(city, tables)
        if not esf:
            continue
        base = derived_fixed_base(esf)
        months = sorted(esf)
        for m in months:
            if m < start:
                continue
            state = classify(esf, esf_yoy, m)
            b_ratio, b_up, b_total = monthly_breadth.get(m, (None, 0, 0)) if src == "nbs70" else (None, 0, 0)
            rows.append({
                "city": city, "month": m, "source": src, "state": state,
                "window": WINDOW[state] if city == PRIMARY else "—",
                "mom_pct": esf[m], "yoy_pct": esf_yoy.get(m),
                "new_mom_pct": new.get(m),
                "divergence": int(divergence(new.get(m), esf[m])),
                "breadth": b_ratio, "breadth_up": b_up, "breadth_total": b_total,
                "derived_base": base.get(m),
            })
    return rows


def transitions(rows, city):
    """信号状态变化历史（触发记录）。"""
    out = []
    prev = None
    for r in rows:
        if r["city"] != city:
            continue
        if r["state"] != prev:
            out.append({"month": r["month"], "from": prev, "to": r["state"]})
            prev = r["state"]
    return out


def save(rows):
    return common.write_csv(Path(common.DATA_DIR) / "signals.csv", rows, FIELDS)


if __name__ == "__main__":
    import json
    rows = compute_all()
    save(rows)
    for city in [PRIMARY] + COMPARE:
        cr = [r for r in rows if r["city"] == city]
        if cr:
            last = cr[-1]
            print(f"{city} ({last['source']}): {last['month']} {last['state']} "
                  f"环比{last['mom_pct']}% 同比{last['yoy_pct']}% 推算定基{last['derived_base']}")
        tr = transitions(rows, city)
        print("  最近触发:", json.dumps(tr[-3:], ensure_ascii=False))