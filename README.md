# hourse — 房价观察

跟踪国家统计局 70城与中指研究院百城的新房/二手房价格月度变化，为**南京（主目标城市）+ 苏州（对照城市）**提供规则化的择机买房信号。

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

## 已知口径边界

- 70城环比/同比有效起点 2006-01；官方定基 2023 起为空，长期位置用推算定基（2015-01=100，链式派生）。
- 苏州不在 70城，走百城口径；百城城市级历史自 2026-11 起（ADR-0001）。
- 信号阈值为初版，待校准；见 docs/consensus.md S1–S4。