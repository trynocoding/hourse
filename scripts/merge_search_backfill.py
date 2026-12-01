"""验证并合并搜索回补 CSV（data/search_backfill_*.csv）进百城全国正典。

验证规则：
- 月份在文件对应区间内；market ∈ {new,esf}
- 有数值的行必须带 source_url 与 quote
- 链式一致性：avg_t ≈ avg_{t-1}×(1+mom_t/100)，容差 0.15%（均价取整+环比两位小数的舍入）
- 同比一致性：avg_t ≈ avg_{t-12}×(1+yoy_t/100)，容差 0.15%（两侧月份都有均价时）
不通过的行剔除并列出，绝不入库。
"""
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.common import read_csv, now_iso, prev_month  # noqa: E402
from src import store  # noqa: E402

RANGES = {
    "search_backfill_2015_2018.csv": ("2015-01", "2018-12"),
    "search_backfill_2019_2022.csv": ("2019-01", "2022-02"),
    "search_backfill_2022_2025.csv": ("2022-03", "2025-04"),
    "search_backfill_2025_gap.csv": ("2025-05", "2025-11"),
}
TOL = 0.0015
# 已知口径断点：2020-06 百城样本城市替换（官方注明同环比为可比口径）。
# 均价水平在断点处跳变，故：环比链跳过断点当月；同比链跳过"去年同月早于断点"的月份。
SAMPLE_BREAK = "2020-06"


def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def main():
    ts = now_iso()
    accepted = {"new": [], "esf": []}
    rejected = []
    for path in sorted(glob.glob("data/search_backfill_*.csv")):
        name = os.path.basename(path)
        lo, hi = RANGES.get(name, ("0000-00", "9999-99"))
        rows = read_csv(path)
        by_key = {}
        for r in rows:
            m, mk = r.get("month"), r.get("market")
            if not m or mk not in ("new", "esf") or not (lo <= m <= hi):
                rejected.append((name, m, mk, "月份/市场非法"))
                continue
            avg, mom, yoy = fnum(r.get("avg_price")), fnum(r.get("mom_pct")), fnum(r.get("yoy_pct"))
            if avg is None and mom is None and yoy is None:
                continue  # 缺失行，跳过
            if not r.get("source_url") or not r.get("quote"):
                rejected.append((name, m, mk, "缺来源/原文"))
                continue
            by_key[(mk, m)] = {"avg": avg, "mom": mom, "yoy": yoy, "row": r}
        # 一致性校验
        for (mk, m), v in sorted(by_key.items()):
            problems = []
            pm = prev_month(m)
            prev = by_key.get((mk, pm))
            if v["avg"] is not None and v["mom"] is not None and prev and prev["avg"] and m != SAMPLE_BREAK:
                expect = prev["avg"] * (1 + v["mom"] / 100)
                if abs(v["avg"] - expect) / expect > TOL:
                    problems.append(f"环比链不一致 avg={v['avg']} expect≈{expect:.0f}")
            ym = "%04d-%s" % (int(m[:4]) - 1, m[5:])
            yprev = by_key.get((mk, ym))
            if v["avg"] is not None and v["yoy"] is not None and yprev and yprev["avg"] and ym >= SAMPLE_BREAK:
                expect = yprev["avg"] * (1 + v["yoy"] / 100)
                if abs(v["avg"] - expect) / expect > TOL:
                    problems.append(f"同比链不一致 avg={v['avg']} expect≈{expect:.0f}")
            if problems:
                rejected.append((name, m, mk, "; ".join(problems)))
                continue
            accepted[mk].append({
                "city": "全国", "month": m, "avg_price": v["avg"],
                "mom_pct": v["mom"], "yoy_pct": v["yoy"],
                "prov": "cih_search", "fetched_at": ts,
            })
    for mk in ("new", "esf"):
        a, u, t = store.upsert("cih100", f"national_{mk}", accepted[mk])
        print(f"national_{mk}: 入库 +{a} ~{u} 总{t}")
    print(f"剔除 {len(rejected)} 行:")
    for r in rejected:
        print("  ", r)


if __name__ == "__main__":
    main()