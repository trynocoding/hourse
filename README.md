# hourse — 房价观察

跟踪国家统计局 70城与中指研究院百城的新房/二手房价格月度变化，首页展示**南京住房市场月报**，包括新建商品住宅和二手住宅成交量、二手住宅分面积段价格，以及同月量价状态。苏州趋势、全国背景和历史择机信号仍可在下方查看。

- 面板：https://trynocoding.github.io/hourse/ （GitHub Pages，每日自动更新）
- 术语表：[GLOSSARY.md](GLOSSARY.md)
- 设计共识：[docs/consensus.md](docs/consensus.md)
- 数据源实测：[docs/research/data-sources.md](docs/research/data-sources.md)
- 决策记录：[docs/adr/](docs/adr/)

数据全部来自公开源（国家统计局 / 中指研究院 / 东方财富），非投资建议。

## 运行

```bash
python3 -m src.update                    # 月度幂等更新：探测新数据→抓取→信号→面板
python3 -m src.fetch_nbs 202610MM          # 70城回补（至指定月份）
python3 -m src.fetch_cih snapshot        # 百城当月逐城快照 + 全国滚动12月
python3 scripts/merge_search_backfill.py # 验证并合并搜索回补（2015–2025 全国汇总）
python3 scripts/probe_sources.py         # 数据源可达性探测（本机/GHA 通用）
python3 scripts/visual_check.py          # 面板无头渲染检查（需 playwright + 缓存 Chromium）
```

## 自动化

- GitHub Actions `update-and-deploy`：每日 09:17（北京时间）检查两源并补齐已发布月份的缺失城市和字段。面板内容与线上版本一致时跳过部署；手动触发 `gh workflow run update.yml`。
- `probe-sources`：源可达性探测（2026-12-01 海外 runner 6/6 PASS）。
- 数据正典为 `data/*.csv`（git 跟踪、逐月可 diff）；`data/meta.json` 记录来源状态、最近成功入库时间和交叉校验结果。它只在数据或状态变化时更新。

## 离线回归测试

运行 `python3 -m unittest discover -s tests -v` 和 `node --test tests/test_panel.js`（Python 3.11、Node.js 24），分别验证采集入库和图表逻辑。两组测试由 GitHub Actions 执行。

国家统计局字段优先于东方财富。百城字段依次优先采用数据页快照、官方月报、历史搜索回补。同一来源可发布修订，缺值保留旧值。CSV 的 `prov` 通常为来源名，混合来源记录会带上 `|字段名=来源`。

## 南京住房市场月报

- 二手住宅成交来自[南京网上房地产市场行情](https://2024.njhouse.com.cn/search.html?categoryid=23)，全市二手住宅网签可比序列自 2025-03 起，CSV 每条记录带月报链接与发布日期。原报告以万套取整或保留小数时，面板显示为约数。合并发布的月份留空。
- 新建商品住宅成交来自[中指云南京成交页](https://www.cih-index.com/data/house/nanjing.html)，口径为不含保障性住房的商品住宅。历史滚动序列提供面积，当月表提供套数与面积。超过当月表确认月份的滚动值暂不入库。
- 二手住宅面积分档价格来自国家统计局 70 城指数，按 90㎡及以下、90–144㎡、144㎡以上展示环比和同比。可对照[国家统计局发布原表](https://www.stats.gov.cn/sj/zxfbhjd/202611/t20261116_1965836.html)。
- 量价状态对比同月成交面积环比和统计局价格环比。近 3 月与同比需要完整自然月和同口径数据，缺值留空。

## 已知口径边界

- 70城环比/同比有效起点 2006-01；官方定基 2023 起为空，长期位置用推算定基（2015-01=100，链式派生）。
- 苏州不在 70城，走百城口径；百城城市级历史自 2026-11 起（ADR-0001）。
- 信号阈值为初版，待校准；见 docs/consensus.md S1–S4。