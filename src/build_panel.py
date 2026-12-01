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
AREA_BANDS = {**nanjing.SIZE_BANDS, "90_to_144": "＞90 至 144㎡"}

STATE_META = {
    "回暖确认": ("good", "✓", "回暖信号"),
    "筑底观察": ("warning", "◐", "筑底信号"),
    "仍在下行": ("critical", "▼", "未达观察条件"),
    "数据不足": ("neutral", "…", "数据不足"),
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
            r = esf_cur.get((city, lm), {})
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
    for (src, mk), table in sorted(tables.items()):
        rows = table.values()
        ms = sorted({r["month"] for r in rows})
        d["coverage"][f"{src}_{mk}"] = {
            "rows": len(rows), "start": ms[0] if ms else None, "end": ms[-1] if ms else None,
            "prov": sorted({r.get("prov", "") for r in rows}),
        }
    d["meta"] = load_meta() if meta is None else meta
    d["nanjing"] = {**nanjing.collect(tables), "size_labels": AREA_BANDS}
    return d


# ---------- 服务端静态 HTML 部件 ----------

def badge(state):
    tone, icon, label = STATE_META.get(state, STATE_META["数据不足"])
    return f'<span class="badge st-{tone}"><span aria-hidden="true">{icon}</span> {label}</span>'


def fmt(v, suffix="%", nd=1):
    if v is None:
        return "—"
    if suffix in ("%", " 个百分点"):
        value = round(v, nd)
        return f"{value:+.{nd}f}{suffix}" if value else f"{0:.{nd}f}{suffix}"
    return f"{v:,.0f}{suffix}"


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
        state = row["state"] or "成交与价格月份不同"
        if not row["state"] and not info["price_month"]:
            state = "暂无价格数据"
        elif not row["state"] and row["month"] == info["price_month"]:
            state = "无法计算面积环比"
        freshness = status.get(market, {}).get("status")
        health = " · 更新异常，显示最近一期" if freshness in {"error", "partial"} else ""
        units = "—" if row["units"] is None else f"{row['units']:,} 套"
        if row.get("units_rounded") == "1" and row["units"] is not None:
            units = "约 " + units
        trailing = "—" if row["trailing"] is None else f"{row['trailing'] / 10000:,.2f} 万㎡"
        year_ago = "—" if row["year_ago_area"] is None else f"{row['year_ago_area'] / 10000:,.2f} 万㎡"
        url = escape(row["source_url"], quote=True)
        published = f" · {escape(row['published_date'])} 发布" if row.get("published_date") else ""
        period = f"{row['month']} 成交"
        if info["price_month"] != row["month"]:
            period += f" · 最新价格 {info['price_month'] or '暂无'}"
        cards.append(f"""
<article class="card market-card">
  <div class="card-head"><h2>{label}成交</h2><span class="market-state">{state}</span></div>
  <div class="market-period">{period}{health}</div>
  <div class="market-total">{row['area_m2'] / 10000:,.2f} <small>万㎡</small><span>{units}</span></div>
  <dl class="market-metrics">
    <div><dt>面积环比</dt><dd>{fmt(row['volume_mom'])}</dd></div>
    <div><dt>面积同比</dt><dd>{fmt(row['volume_yoy'])}</dd></div>
    <div><dt>价格环比</dt><dd>{fmt(row['price_mom'])}</dd></div>
    <div><dt>近 3 月累计面积</dt><dd>{trailing}</dd></div>
    <div><dt>近 3 月累计同比</dt><dd>{fmt(row['trailing_yoy'])}</dd></div>
    <div><dt>去年同月面积</dt><dd>{year_ago}</dd></div>
  </dl>
  <p class="market-source"><a href="{url}">{source}</a>{published}</p>
</article>""")

    size_month = local["size_month"]
    size_note = " · 更新异常，显示已有数据" if status.get("sizes", {}).get("status") in {"error", "partial"} else ""
    rows = "".join(
        f'<tr><th scope="row">{escape(label)}</th>'
        f'<td>{fmt(local["size"]["mom"][band].get(size_month))}</td>'
        f'<td>{fmt(local["size"]["yoy"][band].get(size_month))}</td></tr>'
        for band, label in AREA_BANDS.items()
    )
    return f"""
<section id="nanjing" aria-labelledby="nanjing-heading">
  <h2 id="nanjing-heading" class="section-title">南京成交与价格</h2>
  <div class="overview-grid">{''.join(cards)}
  <article class="card market-card size-card">
    <div class="card-head"><h2>二手住宅分面积段价格</h2></div>
    <div class="market-period">{size_month or '暂无数据'} · 国家统计局 · 南京市辖区{size_note}</div>
    <table class="market-table"><thead><tr><th scope="col">建筑面积</th><th scope="col">价格环比</th><th scope="col">价格同比</th></tr></thead>
    <tbody>{rows}</tbody></table>
  </article></div>
  <p class="note market-footnote">量价标签比较同月成交面积和价格指数的环比变化。近 3 月按自然月累计。「—」表示数据缺失或无法计算。</p>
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
  <div class="market-grid">
    <article class="card">
      <h3>住宅成交面积 <small>万㎡</small></h3>{trade_chart}
      <p class="note chart-note">2026 年 1–2 月二手住宅网签合并发布，图中这两个月留空。</p>
      <details class="tbl"><summary>查看月度成交数据与来源</summary>
        <table><thead><tr><th>月份</th><th>市场</th><th>面积（万㎡）</th><th>套数</th><th>出处</th></tr></thead>
        <tbody>{''.join(detail)}</tbody></table></details>
    </article>
    <article class="card">
      <h3>二手住宅分面积段价格走势 <small>环比 · 近 36 个月</small></h3>{size_chart}
      <p class="note chart-note"><a href="https://www.stats.gov.cn/sj/zxfb/">国家统计局 70 城二手住宅销售价格分类指数</a></p>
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
    tone, icon, label = STATE_META.get(last.get("state", "数据不足"), STATE_META["数据不足"])
    return f"""
<div class="hero">
  <div class="hero-main">
    <div class="hero-kicker">{PRIMARY}二手住宅 · {last.get('month', '—')} · 国家统计局</div>
    <div class="hero-state st-{tone}"><span class="hero-icon" aria-hidden="true">{icon}</span>{label}</div>
  </div>
  <div class="hero-tiles">
    <div class="tile"><div class="tile-v">{fmt(last.get('mom_pct'))}</div><div class="tile-k">二手房环比</div></div>
    <div class="tile"><div class="tile-v">{fmt(last.get('yoy_pct'))}</div><div class="tile-k">二手房同比</div></div>
    <div class="tile"><div class="tile-v">{last.get('derived_base') if last.get('derived_base') is not None else '—'}</div><div class="tile-k">累计价格指数（2015-01=100）</div></div>
    <div class="tile"><div class="tile-v">{b.get('up', '—')}/{b.get('total', '—')}</div><div class="tile-k">价格环比上涨或持平城市数</div></div>
  </div>
</div>"""


def city_cards_html(d):
    out = []
    for city in [PRIMARY] + COMPARE:
        c = d["cities"].get(city)
        if not c:
            continue
        last = c.get("last") or {}
        role = "南京月报" if city == PRIMARY else "对照"
        src_note = "国家统计局 70 城价格指数" if c["source"] == "nbs70" else "中指百城二手住宅挂牌价格"
        cih = c.get("cih") or {}
        cih_html = ""
        if cih.get("esf_avg") is not None:
            cih_html = f"""<div class="tile"><div class="tile-v">{cih['esf_avg']:,.0f}</div><div class="tile-k">百城二手住宅挂牌均价（元/㎡ · {cih['month']}）</div></div>"""
            if c["source"] == "nbs70":
                cih_html += f'<div class="tile"><div class="tile-v">{fmt(cih.get("esf_mom"), nd=2)}</div><div class="tile-k">百城二手住宅挂牌环比</div></div>'
        start_note = f"历史数据始于 {c['history_start']}" if c["history_start"] else "暂无历史数据"
        series_label = "二手住宅价格" if c["source"] == "nbs70" else "二手住宅挂牌价格"
        out.append(f"""
<div class="card city-card">
  <div class="card-head"><h3>{city} <small>{role}</small></h3>{badge(last.get('state', '数据不足'))}</div>
  <div class="tiles">
    <div class="tile"><div class="tile-v">{fmt(last.get('mom_pct'))}</div><div class="tile-k">{series_label}环比（{last.get('month', '—')}）</div></div>
    <div class="tile"><div class="tile-v">{fmt(last.get('yoy_pct'))}</div><div class="tile-k">{series_label}同比</div></div>
    <div class="tile"><div class="tile-v">{last.get('derived_base') if last.get('derived_base') is not None else '—'}</div><div class="tile-k">累计价格指数</div></div>
    {cih_html}
  </div>
  <div class="spark-wrap"><div class="spark-title">{series_label}环比 · 最多 24 个月</div><div id="spark-{city}" class="spark"></div></div>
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
                label = STATE_META[st][2] if st else "无数据"
                cells.append('<span class="tl-cell st-%s" title="%s-%s %s"></span>' % (tone, y, key, label))
            rows.append('<div class="tl-row"><span class="tl-year">%s</span>%s</div>' % (y, "".join(cells)))
        tr = d["triggers"].get(city, [])
        tr_rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (t["month"], STATE_META[t["from"]][2] if t["from"] else "—", STATE_META[t["to"]][2]) for t in reversed(tr))
        legend = "".join('<span class="badge st-%s"><span aria-hidden="true">%s</span>%s</span>' % (tone, icon, label)
                         for tone, icon, label in STATE_META.values())
        title = "二手住宅价格状态" if city == PRIMARY else "二手住宅挂牌价格状态"
        out.append(f"""
<div class="card">
  <div class="card-head"><h3>{city} · {title}</h3></div>
  <div class="tl-legend">{legend}</div>
  <div class="timeline">{''.join(rows)}</div>
  <details class="tbl"><summary>查看最近 12 次状态变化</summary>
    <table><thead><tr><th>月份</th><th>从</th><th>到</th></tr></thead><tbody>{tr_rows}</tbody></table>
  </details>
</div>""")
    return "".join(out)


def rank_table_html(d):
    rows = sorted(d["rank"], key=lambda row: (row["mom"] is None, -(row["mom"] or 0)))
    tr = "".join(
        f'<tr data-city="{r["city"]}"{" class=hl" if r["city"] == PRIMARY else ""}>'
        f'<th scope="row">{r["city"]}</th><td>{fmt(r["mom"])}</td><td>{fmt(r["yoy"])}</td>'
        f'<td>{fmt(r["narrow"], " 个百分点")}</td><td>{fmt(r["new_mom"])}</td></tr>'
        for r in rows)
    return f"""<details class="tbl"><summary>查看全部样本城市数据</summary>
<table><thead><tr><th>城市</th><th>二手环比</th><th>二手同比</th><th>环比变化（较 3 个月前）</th><th>新房环比</th></tr></thead>
<tbody id="rank-table">{tr}</tbody></table></details>"""


def ranking_html(d):
    month = d["rank_month"] or "暂无数据"
    sample = sum(row["mom"] is not None for row in d["rank"])
    return f"""
<section id="ranking" aria-labelledby="rank-heading">
  <div class="section-heading">
    <h2 id="rank-heading">70 城二手住宅价格变化排行</h2>
    <p>{month} · 国家统计局 · <span id="rank-count">有效数据 {sample}/{d['expected_cities']} 城</span></p>
  </div>
  <article class="card rank-card">
    <div class="rank-controls">
      <label>指标 <select id="rank-sel"><option value="mom">价格环比</option><option value="narrow">环比变化（较 3 个月前）</option></select></label>
      <div class="rank-search">
        <label for="rank-search">查找城市</label><input type="search" id="rank-search" placeholder="输入城市名" autocomplete="off">
        <button type="button" id="rank-primary">定位{d['primary']}</button>
      </div>
    </div>
    <p class="note rank-caption" id="rank-explainer">价格指数较上月的变化（%），按数值从高到低排列。</p>
    <ul class="rank-legend" aria-label="图例">
      <li><span class="legend-swatch rank-up"></span><span id="rank-up-label">上涨</span></li>
      <li><span class="legend-swatch rank-zero"></span><span id="rank-zero-label">0% · 持平</span></li>
      <li><span class="legend-swatch rank-down"></span><span id="rank-down-label">下跌</span></li>
    </ul>
    <p id="rank-empty" class="rank-empty" hidden></p>
    <div id="chart-rank" class="rank-chart" role="img" aria-label="70 城二手住宅价格变化排行" aria-describedby="rank-explainer"></div>
    <div class="rank-footer">
      <span id="rank-page" aria-live="polite"></span>
      <div><button type="button" id="rank-prev">上一页</button> <button type="button" id="rank-next">下一页</button></div>
    </div>
    {rank_table_html(d)}
  </article>
</section>"""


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
    return f"""<details class="tbl"><summary>查看价格环比数据（2015 年起）</summary>
<table><thead><tr><th>月份</th><th>70城新房均值</th><th>70城二手均值</th><th>百城新房</th><th>百城二手挂牌</th></tr></thead><tbody>{tr}</tbody></table></details>"""


def source_health_html(meta):
    labels = {"ok": "正常", "partial": "部分缺失", "error": "失败"}
    rows = []
    for key, name in (("nbs70", "国家统计局"), ("cih100", "中指研究院")):
        source = meta.get(key, {})
        last_success = source.get("last_success_at") or "—"
        errors = [source["error"]] if source.get("error") else []
        if source.get("cross_check_error"):
            errors.append("东方财富交叉校验异常：" + source["cross_check_error"])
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
        rows.append(f"<li>{name}：{state} · 最近成功更新 {escape(last_success[:16].replace('T', ' '))}{details}</li>")
    return f'<ul class="notes">{"".join(rows)}</ul>'


def freshness_html(d):
    cov = d["coverage"]
    rows = []
    label = {
        "nbs70_new": "70城 新建商品住宅", "nbs70_esf": "70城 二手住宅",
        "cih100_city_new": "百城 新建住宅（城市级）", "cih100_city_esf": "百城 二手住宅（城市级）",
        "cih100_national_new": "百城 新建住宅（全国）", "cih100_national_esf": "百城 二手住宅（全国）",
    }
    source_labels = {
        "nbs_api": "国家统计局", "eastmoney": "东方财富", "cih_ssr": "中指百城数据页",
        "cih_news": "中指月报", "cih_search": "历史公开报道",
    }
    for k, v in cov.items():
        sources = {part.rsplit("=", 1)[-1] for origin in v["prov"] for part in origin.split("|") if part}
        source_text = "、".join(source_labels.get(source, source) for source in sorted(sources)) or "—"
        rows.append(f"<tr><td>{label.get(k, k)}</td><td>{v['start'] or '—'}</td><td>{v['end'] or '—'}</td>"
                    f"<td>{v['rows']:,}</td><td>{escape(source_text)}</td></tr>")
    cc = (d["meta"].get("nbs70") or {}).get("cross_check") or {}
    cc_txt = f"最近一次交叉校验（{cc.get('month') or '月份未记录'}）：{cc.get('checked', 0)} 个数值，不一致 {len(cc.get('mismatches', []))} 个" if cc else "交叉校验待运行"
    return f"""
<div class="card">
  <h3>数据更新状态</h3>
  {source_health_html(d["meta"])}
  <table class="fresh"><thead><tr><th>序列</th><th>起始月份</th><th>最新月份</th><th>记录数</th><th>来源</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
  <ul class="notes">
    <li>国家统计局通常在月中发布上月数据（最新 {d['latest']['nbs70'] or '暂无'}）。中指研究院通常在月初发布上月数据（最新 {d['latest']['cih100'] or '暂无'}）。</li>
    <li>{cc_txt}，对比国家统计局和东方财富数据，容差为 0.05 个百分点。</li>
    <li>70 城趋势采用有数据城市的等权平均。苏州使用中指百城挂牌价格，城市历史数据从 2026 年 11 月开始收录。</li>
    <li>累计价格指数从 2015 年 1 月的 100 点出发，按各月环比逐月计算。</li>
    <li>百城新建住宅全国序列在 2016 年 12 月至 2018 年 11 月缺少部分数据。百城二手住宅全国序列从 2020 年 6 月开始。图中断点表示缺失月份。</li>
    <li>百城样本于 2020 年 6 月调整。均价可能因样本变化跳变，环比和同比采用中指研究院的可比口径。</li>
  </ul>
</div>"""


# ---------- JS（无模板字面量，避免与 Python 冲突） ----------

JS = r"""
var DATA = __DATA__;
var state = {range: '5', caliber: 'mom', rankSort: 'mom', rankPage: 0, rankSearch: ''};
var RANK_PAGE_SIZE = 14;
var charts = {};
function tok(n){return getComputedStyle(document.documentElement).getPropertyValue(n).trim();}
function pal(){return {s1:tok('--series-1'),s2:tok('--series-2'),s3:tok('--series-3'),s4:tok('--series-4'),
  ink:tok('--text-primary'),ink2:tok('--text-secondary'),grid:tok('--grid'),axis:tok('--axis'),
  up:tok('--diverge-up'),down:tok('--diverge-down'),mid:tok('--rank-neutral')};}
function cutoff(){
  if(state.range==='all') return '0000-00';
  var end=DATA.latest.nbs70||DATA.latest.cih100;
  if(!end)return '0000-00';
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
function tip(p, unit){
  var option={trigger:'axis',confine:true,axisPointer:{type:'line',lineStyle:{color:p.axis,type:'dashed'}},
    backgroundColor:tok('--surface-1'),borderColor:p.grid,textStyle:{color:p.ink,fontSize:13}};
  if(unit)option.valueFormatter=function(value){return value==null||value==='-'?'—':value+unit;};
  return option;
}
function legend(p){return {show:true,top:4,textStyle:{color:p.ink2,fontSize:12},icon:'roundRect',itemWidth:14,itemHeight:4,itemGap:14};}

function renderNanjing(){
  if(!DATA.nanjing)return;
  var p=pal(), local=DATA.nanjing;
  var trades=local.markets, tms=calendarMonths(Object.assign({},trades.new.areas,trades.esf.areas));
  mk('chart-nj-trades',{grid:baseGrid(p,24),legend:legend(p),tooltip:tip(p,' 万㎡'),xAxis:axisX(p,tms),
    yAxis:axisY(p,'{value}'),series:[['new','新建商品住宅',p.s1],['esf','二手住宅',p.s2]].map(function(item){
      return lineSeries(item[1],tms.map(function(m){
        var value=trades[item[0]].areas[m];
        return value===undefined?null:value/10000;
      }),item[2],p,false);
    })});
  var data=local.size.mom, labels=local.size_labels;
  var bands=[['up_to_90',p.s1],['90_to_144',p.s2],['over_144',p.s3]];
  var sms=calendarMonths(Object.assign({},data.up_to_90,data['90_to_144'],data.over_144)).slice(-36);
  mk('chart-nj-sizes',{grid:baseGrid(p,24),legend:legend(p),tooltip:tip(p,'%'),xAxis:axisX(p,sms),
    yAxis:axisY(p,'{value}%'),series:bands.map(function(item){
      return lineSeries(labels[item[0]],sms.map(function(m){
        return data[item[0]][m]===undefined?null:data[item[0]][m];
      }),item[1],p,false);
    })});
}

function renderTrend(){
  var p=pal(), cal=state.caliber;
  var defs=[['nbs_new_avg','70 城新房均值',p.s1],['nbs_esf_avg','70 城二手均值',p.s2],['cih_new','百城新房',p.s3],['cih_esf','百城二手挂牌',p.s4]];
  var allM={};
  var series=defs.map(function(df){
    var d=sliceD(DATA.trend[df[0]][cal]);
    months(d).forEach(function(m){allM[m]=1;});
    var end=(df[0]==='nbs_esf_avg'||df[0]==='cih_esf');
    return {df:df,d:d,end:end};
  });
  var ms=calendarMonths(allM);
  mk('chart-trend',{color:[p.s1,p.s2,p.s3,p.s4],grid:baseGrid(p,150),legend:legend(p),tooltip:tip(p,'%'),
    xAxis:axisX(p,ms),yAxis:axisY(p,'{value}%'),
    series:series.map(function(s){
      var sr=lineSeries(s.df[1],ms.map(function(m){return s.d[m]===undefined?null:s.d[m];}),s.df[2],p,s.end);
      return sr;})});
}
function renderPrice(){
  var p=pal();
  var dn=sliceD(DATA.price.cih_new), de=sliceD(DATA.price.cih_esf);
  var ms=calendarMonths(Object.assign({},dn,de));
  mk('chart-price',{grid:baseGrid(p,160),legend:legend(p),tooltip:tip(p,' 元/㎡'),xAxis:axisX(p,ms),yAxis:axisY(p,'{value}'),
    series:[lineSeries('百城新房均价',ms.map(function(m){return dn[m]===undefined?null:dn[m];}),p.s3,p,true),
            lineSeries('百城二手挂牌样本均价',ms.map(function(m){return de[m]===undefined?null:de[m];}),p.s4,p,true)]});
}
function renderBase(){
  var p=pal();
  var defs=[[DATA.primary+'_esf',DATA.primary+'二手',p.s1,true],[DATA.primary+'_new',DATA.primary+'新房',p.s2,false],
            [DATA.compare[0]+'_esf',DATA.compare[0]+'二手',p.s3,false],['nbs_esf_avg','70 城二手均值',p.ink2,false]];
  var allM={};var ss=defs.map(function(df){var d=sliceD(DATA.base[df[0]]||{});months(d).forEach(function(m){allM[m]=1;});return {df:df,d:d};});
  var ms=calendarMonths(allM);
  var yb=axisY(p,'{value}');yb.min=function(v){return Math.floor(v.min/10)*10;};
  mk('chart-base',{grid:baseGrid(p),legend:legend(p),tooltip:tip(p),xAxis:axisX(p,ms),yAxis:yb,
    series:ss.map(function(s){var sr=lineSeries(s.df[1],ms.map(function(m){return s.d[m]===undefined?null:s.d[m];}),s.df[2],p,s.df[3]);
      if(s.df[0]==='nbs_esf_avg'){sr.lineStyle.width=1.5;sr.lineStyle.type='solid';}
      return sr;})});
}
function rankRows(){
  var metric=state.rankSort;
  return DATA.rank.filter(function(row){return row[metric]!=null;})
    .sort(function(a,b){return b[metric]-a[metric];});
}
function rankValue(value,unit){
  if(value==null)return '—';
  return (value>0?'+':'')+value.toFixed(2).replace(/(\.\d)0$/,'$1')+unit;
}
function renderRank(){
  var p=pal(), metric=state.rankSort, difference=metric==='narrow';
  var unit=difference?' 个百分点':'%', allRows=rankRows();
  var rows=allRows.filter(function(row){return row.city.includes(state.rankSearch);});
  var pages=Math.ceil(rows.length/RANK_PAGE_SIZE);
  state.rankPage=Math.max(0,Math.min(state.rankPage,pages-1));
  var start=state.rankPage*RANK_PAGE_SIZE;
  var page=rows.slice(start,start+RANK_PAGE_SIZE);
  var target=document.getElementById('chart-rank');
  if(target){
    var label=difference?'环比变化（较 3 个月前）':'价格环比';
    document.getElementById('rank-count').textContent='有效数据 '+allRows.length+'/'+DATA.expected_cities+' 城';
    document.getElementById('rank-explainer').textContent=difference
      ?'用当月价格环比减去 3 个月前的环比，单位为百分点，按数值从高到低排列。'
      :'价格指数较上月的变化（%），按数值从高到低排列。';
    document.getElementById('rank-up-label').textContent=difference?'高于 3 个月前':'上涨';
    document.getElementById('rank-zero-label').textContent=difference?'0 个百分点 · 环比相同':'0% · 持平';
    document.getElementById('rank-down-label').textContent=difference?'低于 3 个月前':'下跌';
    document.getElementById('rank-page').textContent=page.length
      ?(pages>1?'第 '+(state.rankPage+1)+' / '+pages+' 页 · ':'')+'显示 '+(start+1)+'–'+(start+page.length)+' / '+rows.length+' 城'
      :'显示 0 城';
    document.getElementById('rank-prev').disabled=state.rankPage===0;
    document.getElementById('rank-next').disabled=state.rankPage+1>=pages;
    var primary=document.getElementById('rank-primary');
    primary.disabled=!allRows.some(function(row){return row.city===DATA.primary;});
    var empty=document.getElementById('rank-empty');
    empty.hidden=page.length>0;
    empty.textContent=state.rankSearch?'没有匹配且具备该指标的城市。':'该指标暂无数据。';
    target.hidden=!page.length;
    target.style.height=Math.max(116,page.length*29+50)+'px';
    target.setAttribute('aria-label','70 城二手住宅'+label+'排行');

    var tbody=document.getElementById('rank-table');
    var tableRows=new Map(Array.from(tbody.rows,function(row){return [row.dataset.city,row];}));
    allRows.forEach(function(row){tbody.appendChild(tableRows.get(row.city));tableRows.delete(row.city);});
    tableRows.forEach(function(row){tbody.appendChild(row);});
  }
  if(!page.length){
    if(charts['chart-rank']){charts['chart-rank'].dispose();delete charts['chart-rank'];}
    return;
  }
  var values=allRows.map(function(row){return row[metric];});
  var xAxis=axisY(p,difference?'{value}':'{value}%');
  // Keep a common axis when paging or searching, with room for values at both ends.
  var min=Math.min(0,Math.min.apply(null,values)), max=Math.max(0,Math.max.apply(null,values));
  var pad=Math.max((max-min)*0.15,0.1);
  xAxis.min=Math.floor((min-pad)*10)/10;
  xAxis.max=Math.ceil((max+pad)*10)/10;
  xAxis.splitNumber=7;
  xAxis.name=difference?'百分点':'';
  xAxis.nameTextStyle={color:p.ink2};
  var tooltip=tip(p);
  tooltip.axisPointer={type:'shadow',shadowStyle:{color:tok('--rank-hover')}};
  tooltip.formatter=function(items){
    if(!items.length)return '';
    var row=page[items[0].dataIndex];
    if(!row)return '';
    return row.city+'<br>二手环比 '+rankValue(row.mom,'%')+' · 二手同比 '+rankValue(row.yoy,'%')+
      '<br>环比变化（较 3 个月前） '+rankValue(row.narrow,' 个百分点')+'<br>新房环比 '+rankValue(row.new_mom,'%');
  };
  mk('chart-rank',{animation:false,grid:{left:76,right:76,top:10,bottom:34},tooltip:tooltip,xAxis:xAxis,
    yAxis:{type:'category',inverse:true,data:page.map(function(row){return row.city;}),
      axisLine:{onZero:true,lineStyle:{color:p.axis,width:1}},axisTick:{show:false},
      axisLabel:{margin:16,fontSize:13,color:function(city){return city===DATA.primary?p.s3:p.ink;},
        formatter:function(city){return city===DATA.primary?'{primary|'+city+'}':city;},
        rich:{primary:{fontWeight:700,fontSize:13,color:p.s3}}}},
    series:[{type:'bar',barWidth:12,data:page.map(function(row){
      var v=row[metric];
      if(v===0)return null;
      return {value:v,itemStyle:{color:v>0?p.up:p.down,borderRadius:v>0?[0,3,3,0]:[3,0,0,3]},
        label:{show:true,position:v>0?'right':'left',formatter:rankValue(v,unit),
          color:p.ink,fontWeight:row.city===DATA.primary?700:400}};
    })},{type:'scatter',symbolSize:8,itemStyle:{color:p.mid,opacity:1},
      data:page.map(function(row){
        return row[metric]===0?{value:[0,row.city],label:{show:true,position:'right',formatter:rankValue(0,unit),
          color:p.ink,fontWeight:row.city===DATA.primary?700:400}}:null;
      }),
      z:4}]
  });
}
function renderBreadth(){
  var p=pal();var d=sliceD(DATA.breadth);var ms=calendarMonths(d);
  var tooltip=tip(p);
  tooltip.formatter=function(params){
    if(!params.length)return '';
    var month=params[0].axisValue, row=d[month];
    return row?month+'<br/>上涨或持平：'+(row.ratio*100).toFixed(1)+'%（'+row.up+'/'+row.total+'）'
      +'<br/>样本 '+row.total+'/'+DATA.expected_cities+' 城':month+' · 缺数据';
  };
  mk('chart-breadth',{grid:baseGrid(p,90),tooltip:tooltip,xAxis:axisX(p,ms),
    yAxis:axisY(p,'{value}%'),
    series:[{name:'上涨或持平城市占比',type:'line',data:ms.map(function(m){return d[m]?+(d[m].ratio*100).toFixed(1):null;}),
      showSymbol:false,symbolSize:8,lineStyle:{width:2,color:p.s1},itemStyle:{color:p.s1},
      endLabel:{show:true,formatter:function(o){return o.value+'%';},color:p.ink2,fontSize:11,distance:8},
      markLine:{silent:true,symbol:'none',lineStyle:{color:p.ink2,type:'dashed',width:1},
        label:{formatter:'50%',color:p.ink2,fontSize:11},data:[{yAxis:50}]}}]});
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
function currentTheme(){
  return document.documentElement.getAttribute('data-theme')
    ||(window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');
}
function updateThemeButton(){
  document.getElementById('theme-btn').textContent=currentTheme()==='dark'?'切换浅色':'切换深色';
}
function applyTheme(t){
  document.documentElement.setAttribute('data-theme',t);
  try{localStorage.setItem('hourse-theme',t);}catch(e){}
  updateThemeButton();
  renderAll();
}
document.addEventListener('DOMContentLoaded',function(){
  state.range=document.getElementById('range-sel').value;
  state.caliber=document.getElementById('caliber-sel').value;
  state.rankSort=document.getElementById('rank-sel').value;
  var saved=null;try{saved=localStorage.getItem('hourse-theme');}catch(e){}
  if(saved==='dark'||saved==='light'){document.documentElement.setAttribute('data-theme',saved);}
  updateThemeButton();
  document.getElementById('theme-btn').addEventListener('click',function(){
    applyTheme(currentTheme()==='dark'?'light':'dark');
  });
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change',function(){
    if(!document.documentElement.hasAttribute('data-theme')){updateThemeButton();renderAll();}
  });
  document.getElementById('range-sel').addEventListener('change',function(e){state.range=e.target.value;renderTrend();renderPrice();renderBase();renderBreadth();});
  document.getElementById('caliber-sel').addEventListener('change',function(e){state.caliber=e.target.value;renderTrend();});
  document.getElementById('rank-sel').addEventListener('change',function(e){
    state.rankSort=e.target.value;state.rankPage=0;renderRank();
  });
  var search=document.getElementById('rank-search');
  search.addEventListener('input',function(){
    state.rankSearch=search.value.trim();state.rankPage=0;renderRank();
  });
  document.getElementById('rank-primary').addEventListener('click',function(){
    var index=rankRows().findIndex(function(row){return row.city===DATA.primary;});
    if(index<0)return;
    search.value='';state.rankSearch='';state.rankPage=Math.floor(index/RANK_PAGE_SIZE);renderRank();
  });
  document.getElementById('rank-prev').addEventListener('click',function(){state.rankPage--;renderRank();});
  document.getElementById('rank-next').addEventListener('click',function(){state.rankPage++;renderRank();});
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
:root {
  color-scheme: light;
  --page:#f3f6f7; --surface-1:#fff; --surface-2:#eaf0f2;
  --text-primary:#172731; --text-secondary:#475d69; --accent:#096a61;
  --grid:#e0e7ea; --axis:#8196a2; --border:#d7e1e6;
  --mast:#132d39; --mast-text:#f1f8f8; --mast-muted:#bad0d5; --mast-border:#4a6670;
  --series-1:#1e67b1; --series-2:#b44e20; --series-3:#08796a; --series-4:#8b4695;
  --diverge-up:#bc4550; --diverge-down:#2869a4; --diverge-mid:#e0e7ea;
  --rank-neutral:#526a75; --rank-hover:rgba(44,96,116,.09);
  --status-good:#117246; --status-warning:#926018; --status-critical:#ac484f; --status-neutral:#576b76;
}
@media (prefers-color-scheme:dark) {
  :root:not([data-theme="light"]) {
    color-scheme:dark;
    --page:#0f1a21; --surface-1:#17262f; --surface-2:#21343e;
    --text-primary:#edf4f6; --text-secondary:#acbec8; --accent:#89d7c0;
    --grid:#2c414c; --axis:#728e9d; --border:#334953;
    --mast:#142e3a; --mast-muted:#bad0d5; --mast-border:#4a6670;
    --series-1:#77b4f1; --series-2:#f2a276; --series-3:#77d1b9; --series-4:#d7a1e2;
    --diverge-up:#f1868c; --diverge-down:#6ca9ea; --diverge-mid:#293d47;
    --rank-neutral:#bdcdd5; --rank-hover:rgba(172,205,220,.1);
    --status-good:#79d4a0; --status-warning:#edc273; --status-critical:#f29a9e; --status-neutral:#aabac5;
  }
}
:root[data-theme="dark"] {
  color-scheme:dark;
  --page:#0f1a21; --surface-1:#17262f; --surface-2:#21343e;
  --text-primary:#edf4f6; --text-secondary:#acbec8; --accent:#89d7c0;
  --grid:#2c414c; --axis:#728e9d; --border:#334953;
  --mast:#142e3a; --mast-muted:#bad0d5; --mast-border:#4a6670;
  --series-1:#77b4f1; --series-2:#f2a276; --series-3:#77d1b9; --series-4:#d7a1e2;
  --diverge-up:#f1868c; --diverge-down:#6ca9ea; --diverge-mid:#293d47;
  --rank-neutral:#bdcdd5; --rank-hover:rgba(172,205,220,.1);
  --status-good:#79d4a0; --status-warning:#edc273; --status-critical:#f29a9e; --status-neutral:#aabac5;
}
* {box-sizing:border-box}
[hidden] {display:none!important}
body {margin:0;background:var(--page);color:var(--text-primary);
  font:15px/1.6 system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
.wrap {width:min(100% - 64px,1320px);margin-inline:auto}
.top {background:var(--mast);color:var(--mast-text)}
.masthead {padding:24px 0 28px}
.mast-top,.mast-body {display:flex;justify-content:space-between;align-items:center;gap:20px}
.mast-top {margin-bottom:20px}
.brand {font-size:14px;font-weight:650;color:var(--mast-muted);display:flex;align-items:center;gap:10px}
.brand::before {content:"";width:22px;height:20px;border:1px solid var(--mast-border);border-radius:5px;
  background:linear-gradient(#9bdbc9,#9bdbc9) 5px 11px/2px 4px,
  linear-gradient(#9bdbc9,#9bdbc9) 9px 8px/2px 7px,linear-gradient(#9bdbc9,#9bdbc9) 13px 5px/2px 10px;
  background-repeat:no-repeat}
h1,h2,h3,p {margin:0}
h1 {font-size:clamp(30px,3.1vw,44px);line-height:1.2;letter-spacing:-.025em}
.subtitle {margin-top:10px;color:var(--mast-muted)}
.mast-meta {border-left:1px solid var(--mast-border);padding-left:22px;color:var(--mast-muted);
  font-size:13px;font-variant-numeric:tabular-nums}
.mast-meta strong {display:block;color:var(--mast-text);font-size:21px;line-height:1.3;margin:4px 0 5px}
.nav {position:sticky;top:0;z-index:10;background:var(--surface-1);border-bottom:1px solid var(--border)}
.nav .wrap {display:flex;gap:30px;align-items:center;min-height:52px}
.nav a {color:var(--text-secondary);padding:13px 1px;font-size:14px;font-weight:600;
  text-decoration:none;white-space:nowrap}
.nav a:hover {color:var(--accent);text-decoration:underline;text-underline-offset:5px}
main.wrap {padding-top:24px;padding-bottom:32px}
section[id] {scroll-margin-top:72px}
main>section[id]+section[id],#national {margin-top:44px}
h2,.section-title {font-size:22px;line-height:1.35;letter-spacing:-.015em}
.section-title {margin:0 0 13px}
.section-heading {display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin-bottom:13px}
.section-heading p {color:var(--text-secondary);font-size:13px}
h3 {font-size:16px;line-height:1.45}
h3 small {color:var(--text-secondary);font-weight:500;font-size:12px;margin-left:6px}
a {color:var(--accent);text-underline-offset:3px}
button,select,input {font:inherit;color:inherit}
button,select,input[type="search"] {min-height:35px;border:1px solid var(--border);border-radius:7px;
  background:var(--surface-1);padding:5px 10px;font-size:13px}
button,select,summary {cursor:pointer}
button:hover:not(:disabled) {background:var(--surface-2)}
button:disabled {opacity:.55;cursor:default}
:focus-visible {outline:2px solid var(--series-1);outline-offset:3px}
#theme-btn {background:transparent;color:var(--mast-text);border-color:var(--mast-border);padding-inline:13px}
#theme-btn:hover {background:var(--mast-border)}
.card,.hero {background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:18px 20px;min-width:0}
.card-head {display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;flex-wrap:wrap}
.overview-grid {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.market-grid,.city-grid,.signal-grid {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.market-card {padding:16px 18px;border-top:3px solid var(--series-1);display:flex;flex-direction:column}
.market-card:nth-child(2) {border-top-color:var(--series-2)}
.market-card.size-card {border-top-color:var(--series-3)}
.market-card h2 {font-size:16px;font-weight:700}
.market-card .card-head {min-height:24px;margin-bottom:5px}
.market-state {font-size:12px;font-weight:600;color:var(--accent);background:var(--surface-2);border-radius:5px;padding:2px 7px}
.market-period,.market-source,.note {font-size:13px;color:var(--text-secondary)}
.market-total {font-size:37px;font-weight:700;line-height:1.18;margin:6px 0 12px;font-variant-numeric:tabular-nums}
.market-total small,.market-total span {font-size:13px;font-weight:500;color:var(--text-secondary)}
.market-total span {margin-left:12px}
.market-metrics {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px 8px;padding-top:9px;
  border-top:1px solid var(--grid);margin:0 0 10px}
.market-metrics dt {font-size:12px;color:var(--text-secondary)}
.market-metrics dd {margin:1px 0 0;font-weight:650;font-variant-numeric:tabular-nums;font-size:14px}
.market-source {font-size:12px;margin-top:auto}
.market-table {margin-top:16px}
.market-table th,.market-table td {padding:8px 4px}
.market-table td {font-weight:600}
.market-table tbody th {color:var(--text-primary)}
.market-table :is(th,td):not(:first-child) {text-align:right}
.market-footnote {padding:8px 2px 13px}
.chart {width:100%;height:315px}
#chart-trend {height:350px}
.chart-note {margin-top:5px}
.note {margin-top:7px}
.filters {display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:4px;flex-wrap:wrap}
.filter-selects,.rank-controls,.rank-search {display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.filter-selects label,.rank-controls label {color:var(--text-secondary);font-size:13px}
.national-grid {margin-top:16px}
.rank-card {padding:16px 20px}
.rank-controls {justify-content:space-between}
.rank-search input {width:145px}
.rank-caption {margin-top:9px}
.rank-legend {display:flex;flex-wrap:wrap;gap:18px;align-items:center;list-style:none;margin:8px 0;padding:0;color:var(--text-secondary);font-size:13px}
.rank-legend li {display:inline-flex;gap:7px;align-items:center}
.legend-swatch {width:15px;height:5px;border-radius:2px}
.rank-up {background:var(--diverge-up)}
.rank-down {background:var(--diverge-down)}
.rank-zero {background:var(--rank-neutral);border-radius:50%;height:8px;width:8px}
.rank-chart {width:100%}
.rank-empty {padding:28px 6px;color:var(--text-secondary)}
.rank-footer {display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--grid);
  padding-top:10px;font-size:13px;color:var(--text-secondary)}
.hero {margin-bottom:16px;display:flex;gap:20px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.hero-kicker {color:var(--text-secondary);font-size:13px;margin-bottom:4px}
.hero-state {font-size:25px;font-weight:700;display:flex;align-items:center;gap:8px}
.hero-tiles,.tiles {display:flex;gap:8px;flex-wrap:wrap}
.tile {background:var(--page);border-radius:8px;padding:8px 11px;min-width:95px}
.tile-v {font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}
.tile-k,.spark-title {color:var(--text-secondary);font-size:12px}
.st-good {color:var(--status-good)}
.st-warning {color:var(--status-warning)}
.st-critical {color:var(--status-critical)}
.st-neutral {color:var(--status-neutral)}
.badge {display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:650;
  background:var(--surface-2);border-radius:5px;padding:2px 8px}
.spark {width:100%;height:58px}
.spark-wrap {margin-top:12px}
.notes {color:var(--text-secondary);font-size:13px;padding-left:20px;margin:10px 0 0}
.notes li {margin-bottom:6px}
.tbl {margin-top:9px}
.tbl summary {color:var(--accent);font-size:13px;font-weight:600;padding-block:6px}
table {border-collapse:collapse;width:100%;margin-top:8px;font-size:13px;font-variant-numeric:tabular-nums}
th,td {text-align:left;padding:6px 9px;border-bottom:1px solid var(--grid)}
th {color:var(--text-secondary);font-weight:600}
#rank-table tr.hl {background:var(--surface-2);font-weight:700}
#rank-table tr.hl th {color:var(--accent)}
.tbl[open] {max-height:420px;overflow:auto}
.tbl thead {position:sticky;top:0;background:var(--surface-1);box-shadow:0 1px var(--grid)}
.timeline {margin-top:10px}
.tl-row {display:flex;align-items:center;gap:3px;margin-bottom:3px}
.tl-year {width:44px;color:var(--text-secondary);font-size:12px;flex:none}
.tl-cell {width:18px;height:14px;border-radius:3px;background:var(--diverge-mid);flex:none}
.tl-cell.st-good {background:var(--status-good)}
.tl-cell.st-warning {background:var(--status-warning)}
.tl-cell.st-critical {background:var(--status-critical)}
.tl-legend {display:flex;gap:5px;flex-wrap:wrap;margin-top:6px}
footer {color:var(--text-secondary);font-size:13px;margin-top:28px;border-top:1px solid var(--border);padding-top:14px}
@media (max-width:1020px) {.wrap {width:calc(100% - 36px)}.overview-grid {grid-template-columns:repeat(2,minmax(0,1fr))}.size-card {grid-column:1/-1}}
@media (max-width:760px) {
  .market-grid,.city-grid,.signal-grid,.overview-grid {grid-template-columns:1fr}
  .nav .wrap {overflow:auto;gap:18px}.mast-body,.section-heading {align-items:flex-start;flex-direction:column}
  .mast-meta {padding-left:0;border-left:0}.card {padding-inline:12px}
}
@media print {.nav,.filters,#theme-btn,.rank-controls,.rank-footer {display:none}.card {break-inside:avoid}}
@media (forced-colors:active) {.tl-cell,.badge,.legend-swatch {border:1px solid CanvasText}}
"""

    trade_months = [market["latest"]["month"] for market in d["nanjing"]["markets"].values() if market["latest"]]
    latest_trade = max(trade_months, default=None)
    trade_label = f"{int(latest_trade[:4])} 年 {int(latest_trade[5:])} 月" if latest_trade else "暂无数据"
    last_update = d["meta"].get("last_update")
    update_label = last_update[:16].replace("T", " ") if last_update else "—"

    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <title>南京住房市场月报 · 房价观察</title>
  <link rel="icon" type="image/png" href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAT0lEQVR4nGMQ1rVkQML/6YThdjKMOoCOlmLFow4Yng6YffskHI86YNQBNHMAPktGHTDqgOHjAHItGXXAqAOGjwPogUcdMOqAQdE1G9kOAABNhXa14O2m6gAAAABJRU5ErkJggg==">
  <meta name="description" content="南京住宅成交面积、二手住宅价格，以及苏州与全国重点城市的价格走势。">
  <style>{css}</style></head>
<body>
<header class="top">
  <div class="wrap masthead">
    <div class="mast-top"><span class="brand">房价观察</span><button id="theme-btn" type="button">切换深色</button></div>
    <div class="mast-body">
      <div><h1>南京住房市场月报</h1><p class="subtitle">住宅成交面积、二手住宅价格与全国重点城市对照</p></div>
      <div class="mast-meta">南京成交最新月份<strong>{trade_label}</strong>数据更新 {escape(update_label)}</div>
    </div>
  </div>
</header>
<nav class="nav" aria-label="页面导航"><div class="wrap">
  <a href="#nanjing">南京市场</a><a href="#ranking">70 城排行</a><a href="#national">全国趋势</a>
  <a href="#cities">城市对照</a><a href="#signal-history">历史信号</a><a href="#sources">数据来源</a>
</div></nav>
<main class="wrap">
{market_overview_html(d).strip()}
{market_trends_html(d).strip()}
{ranking_html(d).strip()}
  <section id="national" aria-labelledby="national-heading">
    <h2 class="section-title" id="national-heading">全国重点城市趋势</h2>
    <article class="card">
      <div class="filters">
        <h3>住宅价格变化</h3>
        <div class="filter-selects">
          <label>全国图表时段 <select id="range-sel"><option value="all">全部</option><option value="10">近 10 年</option><option value="5" selected>近 5 年</option><option value="3">近 3 年</option></select></label>
          <label>价格变化 <select id="caliber-sel"><option value="mom">环比</option><option value="yoy">同比</option></select></label>
        </div>
      </div>
      <p class="note">70 城为有数据城市的等权平均。百城为中指研究院汇总，二手住宅采用挂牌价格。</p>
      <div id="chart-trend" class="chart" role="img" aria-label="70 城与百城住宅价格变化"></div>
      {trend_table_html(d)}
    </article>
    <div class="market-grid national-grid">
      <article class="card">
        <h3>百城住宅均价 <small>元/㎡</small></h3>
        <div id="chart-price" class="chart" role="img" aria-label="百城新建住宅和二手住宅挂牌均价"></div>
      </article>
      <article class="card">
        <h3>二手住宅价格环比上涨或持平的城市占比 <small>70 城</small></h3>
        <div id="chart-breadth" class="chart" role="img" aria-label="70 城二手住宅价格环比上涨或持平的城市占比"></div>
      </article>
    </div>
  </section>
  <section id="cities" aria-labelledby="cities-heading">
    <h2 class="section-title" id="cities-heading">城市对照</h2>
    <div class="city-grid">{city_cards_html(d)}</div>
    <article class="card national-grid">
      <div class="filters">
        <div><h3>累计价格指数 <small>2015 年 1 月 = 100</small></h3>
          <p class="note">按各月环比推算。图表时段与全国趋势联动。</p></div>
      </div>
      <div id="chart-base" class="chart" role="img" aria-label="城市累计价格指数"></div>
    </article>
  </section>
  <section id="signal-history" aria-labelledby="signal-heading">
    <h2 class="section-title" id="signal-heading">二手住宅历史信号</h2>
{hero_html(d).strip()}
    <div class="signal-grid">{timeline_html(d)}</div>
    <p class="note">信号根据连续 3 个月的价格变化按规则判定。“未达观察条件”包括个别月份价格上涨或持平的情形。仅供市场观察。</p>
  </section>
  <section id="sources" aria-labelledby="sources-heading">
    <h2 class="section-title" id="sources-heading">数据来源与统计口径</h2>
{freshness_html(d).strip()}
  </section>
  <footer>数据来自国家统计局、南京市房地产市场监测分析中心、中指研究院和东方财富。仅供参考。
    <a href="https://github.com/trynocoding/hourse">查看项目和计算规则</a></footer>
</main>
<script>{echarts}</script><script>{js}</script></body></html>"""

    if write_if_changed(OUT, html.encode("utf-8")):
        print(f"面板已生成: {OUT} ({len(html)/1e6:.2f} MB)")
    else:
        print("面板无实质变化，跳过写入")
    return str(OUT)


if __name__ == "__main__":
    build()