"""生成自包含 HTML 面板（共识 A4 / 面板五视图）。

ECharts 内联（assets/echarts.min.js），无外部依赖；输出 docs/ai/index.html。
配色：dataviz 参考调色板（已跑 validate_palette 双模式 PASS）；
亮色低对比槽位以 endLabel + 数据表缓解；状态色固定并始终图标+文字。
"""
import json
from html import escape
from pathlib import Path

from .common import ROOT, load_meta, prev_month, write_if_changed
from .config import PRIMARY, COMPARE, CITIES70
from . import nanjing, store, signals

OUT = Path(ROOT) / "docs" / "ai" / "index.html"

STATE_META = {
    "回暖确认": ("good", "✓", "出手窗口"),
    "筑底观察": ("warning", "◐", "观察窗口"),
    "仍在下行": ("critical", "▼", "等待"),
    "数据不足": ("neutral", "…", "—"),
}


def _f(v):
    return float(v) if v not in (None, "") else None


def _avg_series(rows, caliber):
    """70城简单平均（派生口径，等权）。"""
    acc = {}
    for (c, m), r in rows.items():
        if c not in CITIES70:
            continue
        v = _f(r.get(f"{caliber}_pct"))
        if v is not None:
            acc.setdefault(m, []).append(v)
    return {m: round(sum(vs) / len(vs), 3) for m, vs in sorted(acc.items())}


def _cih_national(rows, field):
    return {month: _f(row[field]) for (city, month), row in rows.items()
            if city == "全国" and row.get(field) not in (None, "")}


def _latest(d):
    return max(d) if d else None


def collect(*, tables=None, sig_rows=None, meta=None, monthly_breadth=None):
    if tables is None:
        tables = store.load_all()
    if monthly_breadth is None:
        monthly_breadth = signals.breadth_by_month(tables["nbs70", "esf"])
    if sig_rows is None:
        sig_rows = signals.compute_all(tables=tables, monthly_breadth=monthly_breadth)

    d = {"primary": PRIMARY, "compare": COMPARE, "expected_cities": len(CITIES70)}
    new_cur, esf_cur = (tables["nbs70", market] for market in ("new", "esf"))
    cih_nat_new, cih_nat_esf = (tables["cih100", f"national_{market}"] for market in ("new", "esf"))
    d["trend"] = {
        "nbs_new_avg": {"mom": _avg_series(new_cur, "mom"), "yoy": _avg_series(new_cur, "yoy")},
        "nbs_esf_avg": {"mom": _avg_series(esf_cur, "mom"), "yoy": _avg_series(esf_cur, "yoy")},
        "cih_new": {"mom": _cih_national(cih_nat_new, "mom_pct"), "yoy": _cih_national(cih_nat_new, "yoy_pct")},
        "cih_esf": {"mom": _cih_national(cih_nat_esf, "mom_pct"), "yoy": _cih_national(cih_nat_esf, "yoy_pct")},
    }
    d["price"] = {"cih_new": _cih_national(cih_nat_new, "avg_price"),
                  "cih_esf": _cih_national(cih_nat_esf, "avg_price")}
    city_series = {city: signals.city_series(city, tables) for city in [PRIMARY] + COMPARE}
    d["base"] = {}
    for city in [PRIMARY] + COMPARE:
        esf, _, new, src = city_series[city]
        d["base"][city + "_esf"] = signals.derived_fixed_base(esf)
        if src == "nbs70":
            d["base"][city + "_new"] = signals.derived_fixed_base(new)
    d["base"]["nbs_esf_avg"] = signals.derived_fixed_base(d["trend"]["nbs_esf_avg"]["mom"])

    d["rank"] = []
    months = sorted({m for (_, m) in esf_cur})
    lm = months[-1] if months else None
    if lm:
        m3 = prev_month(prev_month(prev_month(lm)))
        for city in sorted(CITIES70):
            r = esf_cur.get((city, lm))
            if not r:
                continue
            mom = _f(r.get("mom_pct"))
            old = _f((esf_cur.get((city, m3)) or {}).get("mom_pct"))
            d["rank"].append({
                "city": city, "mom": mom, "yoy": _f(r.get("yoy_pct")),
                "narrow": round(mom - old, 2) if mom is not None and old is not None else None,
                "new_mom": _f((new_cur.get((city, lm)) or {}).get("mom_pct")),
            })
    d["rank_month"] = lm

    d["breadth"] = {month: {"ratio": ratio, "up": up, "total": total}
                    for month, (ratio, up, total) in sorted(monthly_breadth.items())}

    d["timeline"] = {}
    d["triggers"] = {}
    for city in [PRIMARY] + COMPARE:
        cr = [r for r in sig_rows if r["city"] == city]
        d["timeline"][city] = [{"month": r["month"], "state": r["state"]} for r in cr]
        d["triggers"][city] = signals.transitions(sig_rows, city)[-12:]

    d["cities"] = {}
    for city in [PRIMARY] + COMPARE:
        esf, _, _, src = city_series[city]
        cr = [r for r in sig_rows if r["city"] == city]
        last = cr[-1] if cr else None
        spark_m = sorted(esf)[-24:]
        cih_esf = store.series("cih100", "city_esf", city, "avg_price", tables["cih100", "city_esf"])
        cih_esf_mom = store.series("cih100", "city_esf", city, "mom_pct", tables["cih100", "city_esf"])
        cih_new = store.series("cih100", "city_new", city, "avg_price", tables["cih100", "city_new"])
        lm_cih = _latest(cih_esf)
        d["cities"][city] = {
            "source": src, "last": last,
            "spark": [{"m": m, "v": esf[m]} for m in spark_m],
            "cih": {"month": lm_cih, "esf_avg": cih_esf.get(lm_cih), "esf_mom": cih_esf_mom.get(lm_cih),
                    "new_avg": cih_new.get(_latest(cih_new))} if lm_cih else None,
            "history_start": min(esf) if esf else None,
        }

    d["latest"] = {"nbs70": lm, "cih100": _latest(d["price"]["cih_esf"])}
    d["coverage"] = {}
    for (src, mk), table in tables.items():
        rows = table.values()
        ms = sorted({r["month"] for r in rows})
        d["coverage"][f"{src}_{mk}"] = {
            "rows": len(rows), "start": ms[0] if ms else None, "end": ms[-1] if ms else None,
            "prov": sorted({r.get("prov", "") for r in rows}),
        }
    d["meta"] = load_meta() if meta is None else meta
    d["nanjing"] = nanjing.collect(tables)
    return d


# ---------- 服务端静态 HTML 部件 ----------

def badge(state, show_window=True):
    tone, icon, win = STATE_META.get(state, STATE_META["数据不足"])
    window = f"<small>{win}</small>" if show_window else ""
    return f'<span class="badge st-{tone}"><span aria-hidden="true">{icon}</span> {state}{window}</span>'


def fmt(v, suffix="%", nd=1):
    if v is None:
        return "—"
    return f"{v:+.{nd}f}{suffix}" if suffix in ("%", " pp") else f"{v:,.0f}{suffix}"


def market_overview_html(d):
    local = d["nanjing"]
    status = d["meta"].get("nanjing", {})
    cards = []
    for market, label in nanjing.MARKET_LABELS.items():
        info = local["markets"][market]
        row = info["latest"]
        source = escape(nanjing.TRADE_SOURCES[market])
        if not row:
            cards.append(f'<article class="card"><h2>{label}成交</h2><p>暂无成交数据</p>'
                         f'<p class="note">{source}</p></article>')
            continue
        state = row["state"] or "待同月量价数据"
        if not row["state"] and row["month"] == info["price_month"]:
            state = "缺少上月成交面积"
        freshness = status.get(market, {}).get("status")
        health = " · 更新异常，显示最近一期" if freshness in {"error", "partial"} else ""
        units = "—" if row["units"] is None else f"{row['units']:,} 套"
        if row.get("units_rounded") == "1" and row["units"] is not None:
            units = "约 " + units
        trailing = "—" if row["trailing"] is None else f"{row['trailing'] / 10000:,.2f} 万㎡"
        year_ago = "—" if row["year_ago_area"] is None else f"{row['year_ago_area'] / 10000:,.2f} 万㎡"
        url = escape(row["source_url"], quote=True)
        published = f" · {escape(row['published_date'])} 发布" if row.get("published_date") else ""
        cards.append(f"""
<article class="card market-card">
  <div class="card-head"><h2>{label}成交</h2><span class="market-state">{state}</span></div>
  <div class="market-period">成交 {row['month']} · 价格 {info['price_month'] or '—'}{health}</div>
  <div class="market-total">{row['area_m2'] / 10000:,.2f} <small>万㎡</small><span>{units}</span></div>
  <dl class="market-metrics">
    <div><dt>面积环比</dt><dd>{fmt(row['volume_mom'])}</dd></div>
    <div><dt>面积同比</dt><dd>{fmt(row['volume_yoy'])}</dd></div>
    <div><dt>价格环比</dt><dd>{fmt(row['price_mom'])}</dd></div>
    <div><dt>近3月面积</dt><dd>{trailing}</dd></div>
    <div><dt>近3月面积同比</dt><dd>{fmt(row['trailing_yoy'])}</dd></div>
    <div><dt>去年同月面积</dt><dd>{year_ago}</dd></div>
  </dl>
  <a class="note market-source" href="{url}">{source}</a><small class="note">{published}</small>
</article>""")

    size_month = local["size_month"]
    size_note = " · 更新异常，显示已有数据" if status.get("sizes", {}).get("status") in {"error", "partial"} else ""
    rows = "".join(
        f'<tr><th scope="row">{label}</th>'
        f'<td>{fmt(local["size"]["mom"][band].get(size_month))}</td>'
        f'<td>{fmt(local["size"]["yoy"][band].get(size_month))}</td></tr>'
        for band, label in nanjing.SIZE_BANDS.items()
    )
    return f"""
<section aria-label="南京市场摘要">
  <div class="market-grid">{''.join(cards)}</div>
  <article class="card market-card">
    <div class="card-head"><h2>二手住宅分面积段价格</h2>
      <span class="market-period">{size_month or '暂无数据'} · 统计局 70 城指数 · 市辖区{size_note}</span>
    </div>
    <table class="market-table"><thead><tr><th scope="col">建筑面积</th><th scope="col">价格环比</th><th scope="col">价格同比</th></tr></thead>
    <tbody>{rows}</tbody></table>
  </article>
  <p class="note market-footnote">量价状态使用同月成交面积环比和统计局价格指数环比。面积同比与近3月同比按同口径完整月份计算，缺数以「—」显示。</p>
</section>"""


def market_trends_html(d):
    markets = d["nanjing"]["markets"]
    trade_chart = ('<div id="chart-nj-trades" class="chart" role="img" aria-label="南京月度住宅成交面积趋势"></div>'
                   if any(market["areas"] for market in markets.values()) else '<p class="note">暂无成交历史</p>')
    size_chart = ('<div id="chart-nj-sizes" class="chart" role="img" aria-label="南京分面积段二手住宅价格环比趋势"></div>'
                  if d["nanjing"]["size_month"] else '<p class="note">暂无分档价格历史</p>')
    detail = []
    for row in d["nanjing"]["trade_rows"]:
        market, month = row["market"], row["month"]
        units = f"{int(row['units']):,}" if row.get("units") else "—"
        if row.get("units_rounded") == "1" and row.get("units"):
            units = "约 " + units
        source = escape(row["source_url"], quote=True)
        detail.append(f"<tr><td>{month}</td><td>{nanjing.MARKET_LABELS[market]}</td>"
                      f"<td>{int(row['area_m2']) / 10000:.2f}</td><td>{units}</td>"
                      f'<td><a href="{source}">来源</a></td></tr>')
    return f"""
<section aria-label="南京市场走势">
  <h2>南京成交与价格走势</h2>
  <div class="market-grid">
    <article class="card">
      <h3>新房与二手住宅成交面积 <small>万㎡</small></h3>{trade_chart}
      <p class="note">南京官方 2026 年 1–2 月月报合并发布，二手住宅月度序列在这两个月留空。</p>
      <details class="tbl"><summary>查看月度成交数据与来源</summary>
        <table><thead><tr><th>月份</th><th>市场</th><th>面积（万㎡）</th><th>套数</th><th>出处</th></tr></thead>
        <tbody>{''.join(detail)}</tbody></table></details>
    </article>
    <article class="card">
      <h3>二手住宅分面积段价格 <small>环比 · 最近三年</small></h3>{size_chart}
      <p class="note"><a href="https://www.stats.gov.cn/sj/zxfb/">国家统计局 70 城二手住宅销售价格分类指数</a></p>
    </article>
  </div>
</section>"""


def hero_html(d):
    nj = d["cities"].get(PRIMARY, {})
    last = nj.get("last") or {}
    breadth_month = d["latest"]["nbs70"]
    b = d["breadth"].get(breadth_month or "", {})
    if breadth_month and (not last or last["month"] < breadth_month):
        last = {"month": breadth_month, "state": "数据不足"}
    tone, icon, win = STATE_META.get(last.get("state", "数据不足"), STATE_META["数据不足"])
    return f"""
<div class="hero">
  <div class="hero-main">
    <div class="hero-kicker">{PRIMARY} · 二手房择机信号（{last.get('month', '—')} · 70城口径）</div>
    <div class="hero-state st-{tone}"><span class="hero-icon" aria-hidden="true">{icon}</span>{last.get('state', '数据不足')}<small>{win}</small></div>
  </div>
  <div class="hero-tiles">
    <div class="tile"><div class="tile-v">{fmt(last.get('mom_pct'))}</div><div class="tile-k">二手房环比</div></div>
    <div class="tile"><div class="tile-v">{fmt(last.get('yoy_pct'))}</div><div class="tile-k">二手房同比</div></div>
    <div class="tile"><div class="tile-v">{last.get('derived_base') if last.get('derived_base') is not None else '—'}</div><div class="tile-k">推算定基（2015-01=100）</div></div>
    <div class="tile"><div class="tile-v">{b.get('up', '—')}/{b.get('total', '—')}</div><div class="tile-k">二手环比≥0 · 样本 {b.get('total', 0)}/{d['expected_cities']} 城</div></div>
  </div>
</div>"""


def city_cards_html(d):
    out = []
    for city in [PRIMARY] + COMPARE:
        c = d["cities"].get(city)
        if not c:
            continue
        last = c.get("last") or {}
        role = "主目标城市" if city == PRIMARY else "对照城市"
        src_note = "70城口径（统计局）" if c["source"] == "nbs70" else "百城口径（中指）"
        cih = c.get("cih") or {}
        cih_html = ""
        if cih.get("esf_avg") is not None:
            cih_html = f"""<div class="tile"><div class="tile-v">{cih['esf_avg']:,.0f}</div><div class="tile-k">百城二手挂牌均价 元/㎡（{cih['month']}）</div></div>
            <div class="tile"><div class="tile-v">{fmt(cih.get('esf_mom'), nd=2)}</div><div class="tile-k">百城二手挂牌环比</div></div>"""
        start_note = f"序列起点 {c['history_start']}" + ("（百城城市级自 2026-11 累积，无深历史）" if c["source"] == "cih100" else "")
        out.append(f"""
<div class="card city-card">
  <div class="card-head"><h3>{city} <small>{role}</small></h3>{badge(last.get('state', '数据不足'), show_window=city == PRIMARY)}</div>
  <div class="tiles">
    <div class="tile"><div class="tile-v">{fmt(last.get('mom_pct'))}</div><div class="tile-k">二手环比（{last.get('month', '—')}）</div></div>
    <div class="tile"><div class="tile-v">{fmt(last.get('yoy_pct'))}</div><div class="tile-k">二手同比</div></div>
    <div class="tile"><div class="tile-v">{last.get('derived_base') if last.get('derived_base') is not None else '—'}</div><div class="tile-k">推算定基</div></div>
    {cih_html}
  </div>
  <div class="spark-wrap"><div class="spark-title">二手房环比 · 近24个月</div><div id="spark-{city}" class="spark"></div></div>
  <div class="note">{src_note} · {start_note}</div>
</div>""")
    return "".join(out)


def timeline_html(d):
    out = []
    for city in [PRIMARY] + COMPARE:
        tl = d["timeline"].get(city, [])
        if not tl:
            continue
        years = {}
        for r in tl:
            years.setdefault(r["month"][:4], {})[r["month"][5:7]] = r["state"]
        rows = []
        for y in sorted(years):
            cells = []
            for mo in range(1, 13):
                key = "%02d" % mo
                st = years[y].get(key)
                tone = STATE_META[st][0] if st else "neutral"
                label = st or "无数据"
                cells.append('<span class="tl-cell st-%s" title="%s-%s %s"></span>' % (tone, y, key, label))
            rows.append('<div class="tl-row"><span class="tl-year">%s</span>%s</div>' % (y, "".join(cells)))
        tr = d["triggers"].get(city, [])
        tr_rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (t["month"], t["from"] or "—", t["to"]) for t in reversed(tr))
        legend = "".join('<span class="badge st-%s"><span aria-hidden="true">%s</span>%s</span>' % (tone, icon, s)
                         for s, (tone, icon, _) in STATE_META.items())
        title = "信号状态时间线" if city == PRIMARY else "二手房趋势状态时间线"
        out.append(f"""
<div class="card">
  <div class="card-head"><h3>{city} · {title}</h3></div>
  <div class="tl-legend">{legend}</div>
  <div class="timeline">{''.join(rows)}</div>
  <details class="tbl"><summary>状态变化记录（最近12次）</summary>
    <table><thead><tr><th>月份</th><th>从</th><th>到</th></tr></thead><tbody>{tr_rows}</tbody></table>
  </details>
</div>""")
    return "".join(out)


def rank_table_html(d):
    rows = sorted(d["rank"], key=lambda r: (r["mom"] is None, r["mom"]))
    tr = "".join(
        f"<tr{' class=hl' if r['city'] == PRIMARY else ''}><td>{r['city']}</td><td>{fmt(r['mom'])}</td><td>{fmt(r['yoy'])}</td><td>{fmt(r['narrow'], ' pp')}</td><td>{fmt(r['new_mom'])}</td></tr>"
        for r in rows)
    return f"""<details class="tbl"><summary>数据表 · {d['rank_month']} 70城二手房（按环比升序）</summary>
<table><thead><tr><th>城市</th><th>环比</th><th>同比</th><th>近3月收窄幅度</th><th>新房环比</th></tr></thead><tbody>{tr}</tbody></table></details>"""


def trend_table_html(d):
    months = sorted(set(d["trend"]["nbs_esf_avg"]["mom"]) | set(d["trend"]["cih_esf"]["mom"]))
    months = [m for m in months if m >= "2015-01"]
    tr = "".join(
        "<tr><td>{m}</td><td>{a}</td><td>{b}</td><td>{c}</td><td>{e}</td></tr>".format(
            m=m,
            a=fmt(d["trend"]["nbs_new_avg"]["mom"].get(m)),
            b=fmt(d["trend"]["nbs_esf_avg"]["mom"].get(m)),
            c=fmt(d["trend"]["cih_new"]["mom"].get(m)),
            e=fmt(d["trend"]["cih_esf"]["mom"].get(m)))
        for m in months)
    return f"""<details class="tbl"><summary>数据表 · 全国环比（2015起）</summary>
<table><thead><tr><th>月份</th><th>70城新房均值</th><th>70城二手均值</th><th>百城新房</th><th>百城二手挂牌</th></tr></thead><tbody>{tr}</tbody></table></details>"""


def source_health_html(meta):
    labels = {"ok": "正常", "partial": "部分缺失", "error": "失败"}
    rows = []
    for key, name in (("nbs70", "国家统计局"), ("cih100", "中指研究院")):
        source = meta.get(key, {})
        last_success = source.get("last_success_at") or "—"
        errors = [source["error"]] if source.get("error") else []
        if source.get("cross_check_error"):
            errors.append("东财校验异常：" + source["cross_check_error"])
        if source.get("incomplete_months"):
            errors.append(f"待补齐月份 {len(source['incomplete_months'])} 个")
        if source.get("pending_official_cities"):
            errors.append(f"待统计局补齐 {len(source['pending_official_cities'])} 城")
        for market, label in (("new", "新房"), ("esf", "二手房")):
            coverage = source.get("markets", {}).get(market, {})
            if coverage.get("error"):
                errors.append(f"{label}：{coverage['error']}")
            elif coverage.get("missing_national_fields"):
                errors.append(f"{label}全国汇总缺 {len(coverage['missing_national_fields'])} 个字段")
        if source.get("news_errors"):
            errors.append("月报抓取异常：" + "；".join(source["news_errors"]))
        state = labels.get(source.get("status"), "待更新")
        details = f"<br>{escape('；'.join(errors))}" if errors else ""
        rows.append(f"<li>{name}：{state} · 最近成功入库 {escape(last_success)}{details}</li>")
    return f'<ul class="notes">{"".join(rows)}</ul>'


def freshness_html(d):
    cov = d["coverage"]
    rows = []
    label = {
        "nbs70_new": "70城 新建商品住宅", "nbs70_esf": "70城 二手住宅",
        "cih100_city_new": "百城 新建住宅（城市级）", "cih100_city_esf": "百城 二手住宅（城市级）",
        "cih100_national_new": "百城 新建住宅（全国）", "cih100_national_esf": "百城 二手住宅（全国）",
    }
    for k, v in cov.items():
        rows.append(f"<tr><td>{label.get(k, k)}</td><td>{v['start'] or '—'}</td><td>{v['end'] or '—'}</td><td>{v['rows']}</td><td>{escape(', '.join(v['prov']))}</td></tr>")
    cc = (d["meta"].get("nbs70") or {}).get("cross_check") or {}
    cc_txt = f"最近交叉校验（{cc.get('month') or '月份未记录'}）：{cc.get('checked', 0)} 个数值，不一致 {len(cc.get('mismatches', []))} 个" if cc else "交叉校验：待首次月度更新运行"
    return f"""
<div class="card">
  <div class="card-head"><h3>数据 freshness 与口径说明</h3></div>
  {source_health_html(d["meta"])}
  <table class="fresh"><thead><tr><th>序列</th><th>起点</th><th>最新</th><th>行数</th><th>来源路径</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
  <ul class="notes">
    <li>两源发布节奏不同：统计局每月中旬发布上月数据（最新 {d['latest']['nbs70']}），中指每月初发布当月数据（最新 {d['latest']['cih100']}），相差约一个月属正常。</li>
    <li>{cc_txt}（统计局 vs 东方财富，容差 0.05 个百分点）。</li>
    <li><strong>苏州不在 70城名单</strong>，走百城口径；百城城市级历史自 2026-11 起累积（ADR-0001，不可逆缺口）。</li>
    <li>官方定基指数 2023 年起为空（基期轮换过渡），面板长期位置一律使用<strong>推算定基</strong>：环比链式、2015-01=100，派生口径，存在微小累积漂移。</li>
    <li>中指百城二手价格来自公开挂牌样本。南京成交面积和套数采用各自卡片注明的月度来源。</li>
    <li>70城全国趋势线为<strong>等权简单平均（派生）</strong>，非官方加权指数。</li>
    <li>百城全国新房序列 <strong>2016-12→2018-11 缺段</strong>（历史报道无法被公开检索定位，来源见 data/search_backfill_*.csv）；百城全国二手序列<strong>始于 2020-06</strong>（此前仅"十大城市主城区二手"样本）。缺段在图上显示为断点，不插值。</li>
    <li>2020-06 百城样本城市替换（官方注明同环比为可比口径）：均价水平在断点跳变，但环比为可比口径，故推算定基链式不受影响。</li>
    <li>信号阈值为初版（共识 S1），待校准；环比刚归零的月份按规则可能仍判"仍在下行"（回暖需连续3月≥0），属设计内保守性。</li>
    <li>数据来源：国家统计局（70城指数）、中指研究院（百城价格指数）、东方财富（交叉校验/备援）。全部公开数据，非投资建议。</li>
  </ul>
</div>"""


# ---------- JS（无模板字面量，避免与 Python 冲突） ----------

JS = r"""
var DATA = __DATA__;
var state = {range: 'all', caliber: 'mom', rankSort: 'mom'};
var charts = {};
function tok(n){return getComputedStyle(document.documentElement).getPropertyValue(n).trim();}
function pal(){return {s1:tok('--series-1'),s2:tok('--series-2'),s3:tok('--series-3'),s4:tok('--series-4'),
  ink:tok('--text-primary'),ink2:tok('--text-secondary'),grid:tok('--grid'),axis:tok('--axis'),
  up:tok('--diverge-up'),down:tok('--diverge-down'),mid:tok('--diverge-mid'),good:tok('--status-good')};}
function cutoff(){
  if(state.range==='all') return '0000-00';
  var end=DATA.latest.nbs70||'2026-10';
  var y=parseInt(end.slice(0,4),10), n=parseInt(state.range,10);
  return (y-n)+'-'+end.slice(5);
}
function sliceD(d){var c=cutoff(),o={};for(var k in d){if(k>=c)o[k]=d[k];}return o;}
function months(d){return Object.keys(d).sort();}
function calendarMonths(d){
  var keys=months(d);
  if(!keys.length)return keys;
  var first=keys[0].split('-').map(Number), last=keys[keys.length-1].split('-').map(Number);
  var out=[];
  for(var m=first[0]*12+first[1]-1;m<=last[0]*12+last[1]-1;m++){
    out.push(Math.floor(m/12)+'-'+String(m%12+1).padStart(2,'0'));
  }
  return out;
}
function mk(id,opt){var el=document.getElementById(id);if(!el)return;
  if(charts[id]){charts[id].dispose();}
  var c=echarts.init(el);c.setOption(opt);charts[id]=c;}
function baseGrid(p,right){return {left:52,right:right||120,top:40,bottom:30};}
function axisX(p,ms){return {type:'category',data:ms,axisLine:{lineStyle:{color:p.axis}},axisTick:{show:false},axisLabel:{color:p.ink2}};}
function axisY(p,fmt){return {type:'value',axisLabel:{color:p.ink2,formatter:fmt},splitLine:{lineStyle:{color:p.grid,type:'solid'}},axisLine:{show:false},axisTick:{show:false}};}
function lineSeries(name,data,color,p,endLabel){return {name:name,type:'line',data:data,showSymbol:false,symbol:'circle',symbolSize:8,
  connectNulls:false,lineStyle:{width:2,color:color},itemStyle:{color:color},emphasis:{focus:'series'},
  endLabel:endLabel?{show:true,formatter:function(o){return o.seriesName+' '+(o.value==null?'—':o.value);},color:p.ink2,fontSize:11,distance:8}:{show:false}};}
function tip(p){return {trigger:'axis',confine:true,axisPointer:{type:'cross',label:{backgroundColor:p.axis,color:tok('--surface-1')}},
  backgroundColor:tok('--surface-1'),borderColor:p.grid,textStyle:{color:p.ink,fontSize:12}};}
function legend(p){return {show:true,top:4,textStyle:{color:p.ink2,fontSize:12},icon:'roundRect',itemWidth:14,itemHeight:4,itemGap:14};}

function renderNanjing(){
  if(!DATA.nanjing)return;
  var p=pal(), local=DATA.nanjing;
  var trades=local.markets, tms=calendarMonths(Object.assign({},trades.new.areas,trades.esf.areas));
  mk('chart-nj-trades',{grid:baseGrid(p,24),legend:legend(p),tooltip:tip(p),xAxis:axisX(p,tms),
    yAxis:axisY(p,'{value}'),series:[['new','新建商品住宅',p.s1],['esf','二手住宅',p.s2]].map(function(item){
      return lineSeries(item[1],tms.map(function(m){
        var value=trades[item[0]].areas[m];
        return value===undefined?null:value/10000;
      }),item[2],p,false);
    })});
  var data=local.size.mom, bands=[['up_to_90','90㎡及以下',p.s1],['90_to_144','90–144㎡',p.s2],['over_144','144㎡以上',p.s3]];
  var sms=calendarMonths(Object.assign({},data.up_to_90,data['90_to_144'],data.over_144)).slice(-36);
  mk('chart-nj-sizes',{grid:baseGrid(p,24),legend:legend(p),tooltip:tip(p),xAxis:axisX(p,sms),
    yAxis:axisY(p,'{value}%'),series:bands.map(function(item){
      return lineSeries(item[1],sms.map(function(m){
        return data[item[0]][m]===undefined?null:data[item[0]][m];
      }),item[2],p,false);
    })});
}

function renderTrend(){
  var p=pal(), cal=state.caliber, suf=cal==='mom'?'%':'%';
  var defs=[['nbs_new_avg','70城新房均值',p.s1],['nbs_esf_avg','70城二手均值',p.s2],['cih_new','百城新房',p.s3],['cih_esf','百城二手',p.s4]];
  var allM={};
  var series=defs.map(function(df,i){
    var d=sliceD(DATA.trend[df[0]][cal]);
    months(d).forEach(function(m){allM[m]=1;});
    var end=(df[0]==='nbs_esf_avg'||df[0]==='cih_esf');
    return {df:df,d:d,end:end};
  });
  var ms=calendarMonths(allM);
  mk('chart-trend',{color:[p.s1,p.s2,p.s3,p.s4],grid:baseGrid(p),legend:legend(p),tooltip:tip(p),
    xAxis:axisX(p,ms),yAxis:axisY(p,'{value}'+suf),
    series:series.map(function(s){
      var sr=lineSeries(s.df[1],ms.map(function(m){return s.d[m]===undefined?null:s.d[m];}),s.df[2],p,s.end);
      return sr;})});
}
function renderPrice(){
  var p=pal();
  var dn=sliceD(DATA.price.cih_new), de=sliceD(DATA.price.cih_esf);
  var ms=calendarMonths(Object.assign({},dn,de));
  mk('chart-price',{grid:baseGrid(p),legend:legend(p),tooltip:tip(p),xAxis:axisX(p,ms),yAxis:axisY(p,'{value}'),
    series:[lineSeries('百城新房均价',ms.map(function(m){return dn[m]===undefined?null:dn[m];}),p.s3,p,true),
            lineSeries('百城二手挂牌样本均价',ms.map(function(m){return de[m]===undefined?null:de[m];}),p.s4,p,true)]});
}
function renderBase(){
  var p=pal();
  var defs=[[DATA.primary+'_esf',DATA.primary+'二手',p.s1,true],[DATA.primary+'_new',DATA.primary+'新房',p.s2,false],
            [DATA.compare[0]+'_esf',DATA.compare[0]+'二手',p.s3,false],['nbs_esf_avg','70城二手均值(参照)',p.ink2,false]];
  var allM={};var ss=defs.map(function(df){var d=sliceD(DATA.base[df[0]]||{});months(d).forEach(function(m){allM[m]=1;});return {df:df,d:d};});
  var ms=Object.keys(allM).sort();
  var yb=axisY(p,'{value}');yb.min=function(v){return Math.floor(v.min/10)*10;};
  mk('chart-base',{grid:baseGrid(p),legend:legend(p),tooltip:tip(p),xAxis:axisX(p,ms),yAxis:yb,
    series:ss.map(function(s){var sr=lineSeries(s.df[1],ms.map(function(m){return s.d[m]===undefined?null:s.d[m];}),s.df[2],p,s.df[3]);
      if(s.df[0]==='nbs_esf_avg'){sr.lineStyle.width=1.5;sr.lineStyle.type='solid';}
      return sr;})});
}
function renderRank(){
  var p=pal();
  var ml=document.getElementById('rank-metric');
  if(ml){ml.textContent=state.rankSort==='narrow'?'近3月收窄幅度':'环比';}
  var metric=state.rankSort==='narrow'?'narrow':'mom', unit=metric==='narrow'?' pp':'%';
  var rows=DATA.rank.filter(function(r){return r[metric]!=null;});
  rows.sort(function(a,b){return metric==='narrow'?b.narrow-a.narrow:a.mom-b.mom;});
  var count=document.getElementById('rank-count');
  if(count){count.textContent='样本 '+rows.length+'/'+DATA.expected_cities+' 城';}
  var cats=rows.map(function(r){return r.city;});
  mk('chart-rank',{grid:{left:64,right:70,top:10,bottom:26},
    tooltip:{trigger:'item',confine:true,backgroundColor:tok('--surface-1'),borderColor:p.grid,textStyle:{color:p.ink},
      formatter:function(o){var r=rows[o.dataIndex];return r.city+'<br/>二手环比 '+r.mom+'% · 同比 '+(r.yoy==null?'—':r.yoy+'%')+'<br/>近3月收窄 '+(r.narrow==null?'—':r.narrow+'pp')+' · 新房环比 '+(r.new_mom==null?'—':r.new_mom+'%');}},
    xAxis:axisY(p,'{value}'+unit),
    yAxis:{type:'category',data:cats,axisLine:{lineStyle:{color:p.axis}},axisTick:{show:false},axisLabel:{color:p.ink2,fontSize:11}},
    series:[{type:'bar',barWidth:12,data:rows.map(function(r){
      var v=r[metric];
      var col=v>0?p.up:(v<0?p.down:p.mid);
      var it={value:v,itemStyle:{color:col,borderRadius:v>=0?[0,4,4,0]:[4,0,0,4]}};
      if(r.city===DATA.primary){it.label={show:true,position:v>=0?'right':'left',formatter:DATA.primary+' '+v+unit,color:p.ink,fontSize:11};}
      return it;})}]});
}
function renderBreadth(){
  var p=pal();var d=sliceD(DATA.breadth);var ms=calendarMonths(d);
  var tooltip=tip(p);
  tooltip.formatter=function(params){
    if(!params.length)return '';
    var month=params[0].axisValue, row=d[month];
    return row?month+'<br/>环比≥0：'+(row.ratio*100).toFixed(1)+'%（'+row.up+'/'+row.total+'）'
      +'<br/>样本 '+row.total+'/'+DATA.expected_cities+' 城':month+' · 缺数据';
  };
  mk('chart-breadth',{grid:baseGrid(p,90),tooltip:tooltip,xAxis:axisX(p,ms),
    yAxis:axisY(p,'{value}%'),
    series:[{name:'环比≥0城市占比',type:'line',data:ms.map(function(m){return d[m]?+(d[m].ratio*100).toFixed(1):null;}),
      showSymbol:false,symbolSize:8,lineStyle:{width:2,color:p.s1},itemStyle:{color:p.s1},
      endLabel:{show:true,formatter:function(o){return o.value+'%';},color:p.ink2,fontSize:11,distance:8},
      markLine:{silent:true,symbol:'none',lineStyle:{color:p.ink2,type:'dashed',width:1},
        label:{formatter:'50% 过半线',color:p.ink2,fontSize:11},data:[{yAxis:50}]}}]});
}
function renderSparks(){
  var p=pal();
  [DATA.primary].concat(DATA.compare).forEach(function(city){
    var c=DATA.cities[city];if(!c)return;
    var el=document.getElementById('spark-'+city);if(!el)return;
    mk('spark-'+city,{grid:{left:2,right:2,top:4,bottom:4},tooltip:tip(p),
      xAxis:{type:'category',show:false,data:c.spark.map(function(x){return x.m;})},
      yAxis:{type:'value',show:false},
      series:[{type:'line',data:c.spark.map(function(x){return x.v;}),showSymbol:c.spark.length<3,symbolSize:8,
        lineStyle:{width:2,color:p.s1},itemStyle:{color:p.s1},
        markLine:{silent:true,symbol:'none',lineStyle:{color:p.grid,width:1},label:{show:false},data:[{yAxis:0}]}}]});
  });
}
function renderAll(){renderNanjing();renderTrend();renderPrice();renderBase();renderRank();renderBreadth();renderSparks();}
function applyTheme(t){
  document.documentElement.setAttribute('data-theme',t);
  try{localStorage.setItem('hourse-theme',t);}catch(e){}
  renderAll();
}
document.addEventListener('DOMContentLoaded',function(){
  state.range=document.getElementById('range-sel').value;
  state.caliber=document.getElementById('caliber-sel').value;
  state.rankSort=document.getElementById('rank-sel').value;
  var saved=null;try{saved=localStorage.getItem('hourse-theme');}catch(e){}
  if(saved){document.documentElement.setAttribute('data-theme',saved);}
  document.getElementById('theme-btn').addEventListener('click',function(){
    var cur=document.documentElement.getAttribute('data-theme');
    if(!cur){cur=(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches)?'dark':'light';}
    applyTheme(cur==='dark'?'light':'dark');
  });
  document.getElementById('range-sel').addEventListener('change',function(e){state.range=e.target.value;renderTrend();renderPrice();renderBase();renderBreadth();});
  document.getElementById('caliber-sel').addEventListener('change',function(e){state.caliber=e.target.value;renderTrend();});
  document.getElementById('rank-sel').addEventListener('change',function(e){state.rankSort=e.target.value;renderRank();});
  renderAll();
  var rt=null;window.addEventListener('resize',function(){clearTimeout(rt);rt=setTimeout(function(){for(var k in charts)charts[k].resize();},150);});
});
"""


def build(**kwargs):
    d = collect(**kwargs)
    echarts = (Path(ROOT) / "assets" / "echarts.min.js").read_text(encoding="utf-8")
    chart_data = {key: value for key, value in d.items() if key != "meta"}
    data_json = json.dumps(chart_data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    js = JS.replace("__DATA__", data_json.replace("<", r"\u003c"))

    css = """
:root{color-scheme:light;
 --surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;--text-secondary:#666666;
 --grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,0.10);
 --series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--series-4:#f2a600;
 --diverge-up:#ec4647;--diverge-down:#257de0;--diverge-mid:#efefef;
 --status-good:#0aac23;--status-warning:#fbb315;--status-critical:#dc3c3d;--status-neutral:#9c9c9c;
 --success-text:#006c10;}
@media (prefers-color-scheme: dark){
 :root:where(:not([data-theme="light"])){color-scheme:dark;
  --surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;
  --grid:#303030;--axis:#474747;--border:rgba(255,255,255,0.10);
  --series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--series-4:#d28e05;
  --diverge-up:#eb6263;--diverge-down:#338ced;--diverge-mid:#383838;
  --success-text:#53c556;}
}
:root[data-theme="dark"]{color-scheme:dark;
 --surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;
 --grid:#303030;--axis:#474747;--border:rgba(255,255,255,0.10);
 --series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--series-4:#d28e05;
 --diverge-up:#eb6263;--diverge-down:#338ced;--diverge-mid:#383838;
 --success-text:#53c556;}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--text-primary);
 font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
 font-size:14px;line-height:1.55;}
.wrap{max-width:1120px;margin:0 auto;padding:20px 16px 48px;}
header.top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:14px;}
h1{font-size:22px;margin:0 0 2px;}
.sub{color:var(--text-secondary);font-size:13px;}
h2{font-size:17px;margin:30px 0 10px;}
h3{font-size:15px;margin:0;}
h3 small{color:var(--text-secondary);font-weight:400;font-size:12px;margin-left:6px;}
#theme-btn{border:1px solid var(--border);background:var(--surface-1);color:var(--text-primary);
 border-radius:8px;padding:6px 12px;cursor:pointer;font-size:13px;flex:none;}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:16px;margin-bottom:14px;}
.card-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;flex-wrap:wrap;}
.hero{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:18px;margin-bottom:14px;
 display:flex;gap:20px;flex-wrap:wrap;align-items:center;justify-content:space-between;}
.hero-kicker{color:var(--text-secondary);font-size:13px;margin-bottom:6px;}
.hero-state{font-size:26px;font-weight:700;display:flex;align-items:center;gap:10px;}
.hero-state small{font-size:13px;font-weight:400;color:var(--text-secondary);}
.hero-icon{font-size:22px;}
.hero-tiles,.tiles{display:flex;gap:10px;flex-wrap:wrap;}
.tile{background:var(--page);border:1px solid var(--border);border-radius:10px;padding:10px 14px;min-width:120px;}
.tile-v{font-size:22px;font-weight:650;}
.tile-k{color:var(--text-secondary);font-size:12px;margin-top:2px;}
.st-good{color:var(--status-good);} .st-warning{color:#b57e00;} .st-critical{color:var(--status-critical);} .st-neutral{color:var(--status-neutral);}
:root[data-theme="dark"] .st-warning{color:var(--status-warning);}
@media (prefers-color-scheme: dark){:root:where(:not([data-theme="light"])) .st-warning{color:var(--status-warning);}}
.badge{display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;
 border:1px solid var(--border);border-radius:999px;padding:3px 10px;background:var(--surface-1);}
.badge small{font-weight:400;color:var(--text-secondary);}
.filters{display:flex;gap:14px;flex-wrap:wrap;align-items:center;background:var(--surface-1);
 border:1px solid var(--border);border-radius:12px;padding:10px 16px;margin-bottom:14px;}
.filters label{color:var(--text-secondary);font-size:13px;display:flex;gap:6px;align-items:center;}
.filters select{background:var(--page);color:var(--text-primary);border:1px solid var(--border);border-radius:8px;padding:4px 8px;font-size:13px;}
.chart{width:100%;height:340px;}
.chart-tall{width:100%;height:1460px;}
.spark{width:100%;height:56px;}
.spark-wrap{margin-top:10px;}
.spark-title{color:var(--text-secondary);font-size:12px;margin-bottom:2px;}
.city-grid,.market-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;}
.market-grid>.card{min-width:0;}
.market-card h2{margin:0;}
.market-state{font-size:13px;font-weight:700;background:var(--page);border:1px solid var(--border);border-radius:6px;padding:2px 8px;}
.market-period{font-size:12px;color:var(--text-secondary);}
.market-total{font-size:31px;font-weight:700;line-height:1.25;margin:7px 0 10px;font-variant-numeric:tabular-nums;}
.market-total small,.market-total span{font-size:13px;font-weight:400;color:var(--text-secondary);}
.market-total span{margin-left:12px;}
.market-metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px 12px;margin:0 0 10px;}
.market-metrics dt{font-size:12px;color:var(--text-secondary);}
.market-metrics dd{margin:0;font-weight:650;font-variant-numeric:tabular-nums;}
.market-source,.note a,.tbl a{color:var(--series-1);text-underline-offset:2px;}
.market-table td{font-variant-numeric:tabular-nums;}
.market-footnote{margin-top:0;}
@media (max-width:760px){.city-grid,.market-grid{grid-template-columns:1fr;}.chart{height:300px;}.hero-tiles{width:100%;}}
.note{color:var(--text-secondary);font-size:12px;margin-top:10px;}
.notes{color:var(--text-secondary);font-size:13px;padding-left:20px;margin:10px 0 0;}
.notes li{margin-bottom:6px;}
.tbl{margin-top:12px;}
.tbl summary{cursor:pointer;color:var(--text-secondary);font-size:13px;}
table{border-collapse:collapse;width:100%;margin-top:8px;font-size:13px;font-variant-numeric:tabular-nums;}
th,td{text-align:left;padding:5px 10px;border-bottom:1px solid var(--grid);}
th{color:var(--text-secondary);font-weight:500;}
tr.hl td{font-weight:700;}
.tbl{max-height:420px;overflow:auto;}
.timeline{margin-top:10px;}
.tl-row{display:flex;align-items:center;gap:2px;margin-bottom:2px;}
.tl-year{width:44px;color:var(--text-secondary);font-size:12px;flex:none;}
.tl-cell{width:20px;height:14px;border-radius:3px;background:var(--diverge-mid);flex:none;}
.tl-cell.st-good{background:var(--status-good);}
.tl-cell.st-warning{background:var(--status-warning);}
.tl-cell.st-critical{background:var(--status-critical);}
.tl-cell.st-neutral{background:var(--diverge-mid);}
.tl-legend{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px;}
.fresh{margin-top:4px;}
footer{color:var(--text-secondary);font-size:12px;margin-top:28px;border-top:1px solid var(--grid);padding-top:14px;}
footer a{color:var(--series-1);}
@media print{.filters,#theme-btn{display:none;}.card{break-inside:avoid;}}
@media (forced-colors: active){.tl-cell,.badge{border:1px solid CanvasText;}}
"""

    html = ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>南京住房市场月报 · 房价观察</title>"
            "<meta name=\"description\" content=\"南京新房和二手住宅成交量、分面积段价格趋势，以及长三角与全国对照。\">"
            "<style>" + css + "</style></head><body><div class=\"wrap\">"
            "<header class=\"top\"><div><h1>南京住房市场月报</h1>"
            "<div class=\"sub\">成交量、二手房分面积段价格 · 最近变更 " + escape(d["meta"].get("last_update") or "—") + "</div></div>"
            "<button id=\"theme-btn\" type=\"button\">◐ 主题</button></header>"
            + market_overview_html(d) + market_trends_html(d) +
            "<div class=\"filters\">"
            "<label>全国时间范围 <select id=\"range-sel\"><option value=\"all\">全部</option><option value=\"10\">近10年</option><option value=\"5\" selected>近5年</option><option value=\"3\">近3年</option></select></label>"
            "<label>全国趋势口径 <select id=\"caliber-sel\"><option value=\"mom\">环比</option><option value=\"yoy\">同比</option></select></label>"
            "<label>排行排序 <select id=\"rank-sel\"><option value=\"mom\">按环比</option><option value=\"narrow\">按近3月收窄幅度</option></select></label>"
            "</div>"
            "<h2>全国总览</h2>"
            "<div class=\"card\"><div class=\"card-head\"><h3>全国价格趋势 <small>70城均值为等权派生 · 百城为全国汇总</small></h3></div>"
            "<div id=\"chart-trend\" class=\"chart\"></div>" + trend_table_html(d) + "</div>"
            "<div class=\"card\"><div class=\"card-head\"><h3>百城住宅均价 <small>元/㎡ · 二手为挂牌样本</small></h3></div>"
            "<div id=\"chart-price\" class=\"chart\"></div></div>"
            "<div class=\"card\"><div class=\"card-head\"><h3>推算定基 <small>2015-01=100 · 环比链式派生口径，非官方定基</small></h3></div>"
            "<div id=\"chart-base\" class=\"chart\"></div></div>"
            "<h2>目标城市</h2><div class=\"city-grid\">" + city_cards_html(d) + "</div>"
            "<h2>70城筑底排行 <small style=\"font-weight:400;color:var(--text-secondary)\">" + str(d["rank_month"]) + " 二手房 · <span id=\"rank-metric\">环比</span> · <span id=\"rank-count\">样本 " + str(sum(row["mom"] is not None for row in d["rank"])) + "/" + str(d["expected_cities"]) + " 城</span> · 蓝=负 红=正</small></h2>"
            "<div class=\"card\"><div id=\"chart-rank\" class=\"chart-tall\"></div>" + rank_table_html(d) + "</div>"
            "<h2 id=\"signal-history\">历史信号</h2>" + hero_html(d) + timeline_html(d) +
            "<div class=\"card\"><div class=\"card-head\"><h3>市场广度 <small>70城二手房环比≥0 城市占比</small></h3></div>"
            "<div id=\"chart-breadth\" class=\"chart\"></div></div>"
            "<h2>数据时效与口径</h2>" + freshness_html(d) +
            "<footer>数据来源：国家统计局 · 南京市房地产市场监测分析中心 · 中指研究院 · 东方财富。"
            "信号为规则判定而非价格预测，非投资建议。"
            " · <a href=\"https://github.com/trynocoding/hourse\">GitHub</a>"
            " · 术语与决策见仓库 GLOSSARY.md / docs/consensus.md / ADR-0001。</footer>"
            "</div><script>" + echarts + "</script><script>" + js + "</script></body></html>")

    if write_if_changed(OUT, html.encode("utf-8")):
        print(f"面板已生成: {OUT} ({len(html)/1e6:.2f} MB)")
    else:
        print("面板无实质变化，跳过写入")
    return str(OUT)


if __name__ == "__main__":
    build()