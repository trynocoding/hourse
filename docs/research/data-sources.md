# 房价指数公开数据源实测报告

实测日期：2026-12-01（后台调研代理验证，全部数值为真实返回片段）。本文件是事实记录，不是设计决策；源选择待用户确认。

## 1. 国家统计局新版 API（70城，主路径候选）

- 旧 `easyquery.htm` 已失效：任意参数返回 WAF 403（reason:UrlACL），带 cookie/Referer 无效。旧教程与 akshare 旧实现不可用。
- 平台已改版为 SPA：`https://data.stats.gov.cn/dg/website/page.html#/pc/national/home`
- 新版公开 REST API，无需登录/cookie/JS 挑战，直接 JSON：
  - 指标树：`GET https://data.stats.gov.cn/dg/website/publicrelease/web/external/new/queryIndexTreeAsync?code=7`
    - 「70个大中城市住宅销售价格指数」cid=`3eb43764c74741469b745c396cf002d1`，共 35 个指标（新建商品住宅/二手住宅 × 环比/同比/定基 + 面积段）
  - 数据：`POST https://data.stats.gov.cn/dg/website/publicrelease/web/external/stream/esData`
    ```json
    {"cid":"3eb43764c74741469b745c396cf002d1","rootId":"327ecbb2e6b14c669da1e99e39faa24c","indicatorIds":["732f9cca00c84facb9bb8dd8365bc0e7"],"das":[{"text":"北京","value":"110000000000"}],"dts":["200501MM-202610MM"],"showType":1}
    ```
- 最新月份：2026-10。历史：2005-01 起（262 个月实测返回；1998–2004 为空）。
- **定基指标坑**：2016–2020 有值（北京 2020-12=147.9），2025–2026 为空（基期轮换过渡）；近期定基需由环比链式推算。
- 返回值为指数形式（上月=100），换算涨跌幅：pct = value − 100。
- 示例返回：`{"code":"202610MM","name":"2026年10月","values":[{"i_showname":"新建商品住宅销售价格指数 (上月=100)","value":"99.9","da_name":"北京市"}]}`（二手环比同月=100.0）
- 反爬：WAF 仅封旧路径；新 API 宽松，建议低频。

## 2. 统计局官网新闻稿（权威兜底）

- 可达，curl 直取 200，无反爬。
- 最新一期：《2026年10月份70个大中城市商品住宅销售价格变动情况》，2026-11-16 发布。
- URL：`https://www.stats.gov.cn/sj/zxfb/202611/t20261116_1965836.html`；逐月归档在 `/sj/zxfb/`。
- 正文含 70 城完整表格（新建/二手 × 环比/同比/1-10月平均 + 90㎡以下/90-144/144以上分段，共 4 张表）。

## 3. 东方财富 API（70城，交叉校验/备选）

- 页面：`https://data.eastmoney.com/cjsj/newhouse.html`
- 公开 JSON API（实测无反爬）：
  ```
  https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_HOUSE_PRICE&columns=REPORT_DATE,CITY,FIRST_COMHOUSE_SAME,FIRST_COMHOUSE_SEQUENTIAL,SECOND_HOUSE_SAME,SECOND_HOUSE_SEQUENTIAL&filter=(REPORT_DATE='2026-10-01')&pageSize=80&source=WEB&client=WEB
  ```
- 最新 2026-10；历史 2011-01 起（北京 190 个月实测）；定基字段为 null；无百城序列。
- 示例：`{"REPORT_DATE":"2026-10-01","CITY":"上海","FIRST_COMHOUSE_SAME":102.7,"FIRST_COMHOUSE_SEQUENTIAL":100.2,"SECOND_HOUSE_SAME":102.2,"SECOND_HOUSE_SEQUENTIAL":100.5}`（同为指数形式，pct = value − 100）

## 4. 中指研究院（百城）

- 最新一期 2026-11，2026-12-01 08:15 发布。
- 公开三层：
  1. **新闻稿 HTML**：`https://www.cih-index.com/news/2026-12-01/55278208.html`
     - 百城新建均价 17338 元/㎡，环比 +0.13%，同比 +1.77%
     - 百城二手均价 12303 元/㎡，环比 −0.59%，同比 −6.39%
     - 城市细节为 **PNG 图**（文本不可直接解析）
  2. **数据页 SSR JSON（免登录）**：`https://www.cih-index.com/data/index/newHouse.html`、`esfHouse.html`
     - HTML 内嵌 `__INITIAL_STATE__`：当月 100 城逐城表（均价/环比/同比/中位数）+ 全国近 12 个月走势
     - 示例：`{"city":"北京","average":59649,"averageHuanBi":-0.8248,"averageTongBi":-8.2098,"date":"2026年11月"}`（二手）
  3. 城市历史序列页（`/data/index/city/beijing.html`）与月度 PDF：**需登录/申请试用（付费墙）**
- 公开历史深度：全国滚动约 12 个月 + 当月百城逐城；城市级长序列公开不可得。
- 转载备份源：news.fang.com、证券之星、财联社、东财快讯（均转载中指稿）。

## 5. 关键结论与风险

- 两源天然相差约一个月：统计局最新 2026-10（11月数据 12月中旬发布），中指最新 2026-11（每月 1 日发布）。面板须分源标注 freshness。
- 70城历史可全量回补（2005 起）；**百城城市级历史无法从公开源回补到 2015**，与已确认的 Q4（2015 起）存在冲突，需用户决策（见 grill Q14）。
- 百城全国 aggregate 可从逐月新闻稿文本回补（全国均价/环比/同比在正文文字中）。
- 统计局定基近期为空 → 需环比链式推算"推算定基"并显式标注（见 grill Q13）。
- 网络：本机经 HTTP 代理出口（北京 IP），外网正常。

## 6. GHA 海外出口探测结果（2026-12-01，run 46566790630）

**6/6 PASS**：nbs_tree（25.2s，偏慢但通）/ nbs_esdata / eastmoney / cih_ssr / cih_news / nbs_press 全部从 GitHub Actions 海外 runner 直连成功。
→ 共识 A2 主路径成立：GHA 唯一生产，无需降级混合路径（降级方案保留为书面预案）。

## 7. 开发期补充实测（2026-12-01）

- esData 多城市 das 只返回第一个城市 → **逐城请求**；单城全历史 6 指标一次取回（262月×6=1572值）无上限问题。
- 70城环比/同比有效起点 **2006-01**（2005 为空）；官方定基 2011–2022 有值（跨基期轮换：2015-12=139.4 基2010、2020-12=153.7 基2015、2022-12=116.0 基2020），**2023 起为空**。
- 指标树懒加载：`queryIndexTreeAsync?code=7` 顶层 → `&pid=<_id>` 逐层展开；70城节点 isLeaf=true，指标 ID 从 esData（indicatorIds=[]）响应导出。
- **苏州不在 70城**（东财名单核实 + 统计局 API 空值），在百城样本内。ADR-0001 已修正。
- 中指新闻稿页 SSR 含 `landDataInfo.{newHouse,esfHouse}TopInfo`（全国精确汇总，4位小数）；city 细节表仅 9 城且 newHouseTableData 服务端 500，**不构成城市级深历史**，ADR-0001 维持。
- 中指归档：market 栏目 `?pageNum=N`（10条/页，约209页），公开深度约 **2022-03** 起；last 栏目深分页同样止于 2022-05。2015-01–2022-02 全国汇总由搜索回补代理采集（data/search_backfill_*.csv，待验证合并）。
- 70城全量回补完成：70/70 城成功，各约 250 个月（2006-01→2026-10），个别城市二手缺 2 个月（如宜昌）。
- **中指旧归档失效**：2025-05 改版前的文章 ID（如 /news/2022-11-01/45557479.html）在 cih-index.com 返回房天下首页壳（无 SSR、无正文）；原始转载在 news.fang.com 等门户且 ID 不可推导。market 列表深分页在高频请求后亦出现无 SSR 响应（疑似限流）。→ 2015–2025 全国汇总改走搜索回补+验证合并。
- 新版新闻稿页 SSR 的 `landDataInfo.topInfo` 含当月全国精确值；`chartData` 滚动窗口新房比二手少一个月（当月值在 topInfo），快照须两者合并。
- **百城二手全国序列始于 2020-06**（此前月报仅"十大城市主城区二手住宅"样本，非百城口径）；2019-01–2020-05 的 esf 全国值不存在，留空是事实而非缺口。
- **2020-06 百城样本城市替换**（新建/二手一致，官方注明同环比为可比口径）：均价水平在断点跳变约 +100 元，环比链仅断点当月不闭合、同比链仅 2020-07–2021-05 不闭合，其余月份闭合——验证脚本按此已知断点豁免链式校验（SAMPLE_BREAK）。
- 搜索回补三段结果：2019-01–2022-02 全齐（esf 自 2020-06）；2022-03–2025-04 全齐（含官方 PDF 直链）；2015-01–2018-12 仅 24/48 月（2015 全年、2016-01→11、2018-12），**2016-12→2018-11 缺段**——本机代理下中文搜索引擎反爬封锁，WebSearch 摘要数字不可信（代理全程以 curl 原文核验）。缺段留空不插值，待用户决定是否另寻归档。
- 新闻稿页 SSR 的 `landDataInfo.topInfo` 是**实时当月**数据（任何历史文章页都返回当前月），历史月份须解析 `newsSummary`/`newscontent` 文本（正文含插入空格与"跌幅较上月收窄…"插入语，正则已适配）；`topInfo.date` 仅为月份数字，完整年月在 `topInfoDate`（"2026.11" 格式）。