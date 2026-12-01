#!/usr/bin/env python3
"""探测房价数据公开源可达性（stdlib only，本机与 GHA 通用）。

用法: python3 scripts/probe_sources.py [--dump-tree]
全部 PASS 退出 0，任一 FAIL 退出 1。在 GHA 中自动写 $GITHUB_STEP_SUMMARY。
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
NBS_TREE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external/new/queryIndexTreeAsync?code=7"
NBS_DATA = "https://data.stats.gov.cn/dg/website/publicrelease/web/external/stream/esData"
NBS_CID = "3eb43764c74741469b745c396cf002d1"
NBS_ROOT = "327ecbb2e6b14c669da1e99e39faa24c"
NBS_IND = "732f9cca00c84facb9bb8dd8365bc0e7"  # 新建商品住宅环比(上月=100)，调研实测
EM_URL = (
    "https://datacenter-web.eastmoney.com/api/data/v1/get?"
    + urllib.parse.urlencode({
        "reportName": "RPT_ECONOMY_HOUSE_PRICE",
        "columns": "REPORT_DATE,CITY,FIRST_COMHOUSE_SAME,FIRST_COMHOUSE_SEQUENTIAL,SECOND_HOUSE_SAME,SECOND_HOUSE_SEQUENTIAL",
        "filter": "(REPORT_DATE='2026-10-01')",
        "pageSize": "5",
        "source": "WEB",
        "client": "WEB",
    })
)
CIH_SSR = "https://www.cih-index.com/data/index/esfHouse.html"
CIH_NEWS = "https://www.cih-index.com/news/2026-12-01/55278208.html"
NBS_PRESS = "https://www.stats.gov.cn/sj/zxfb/202611/t20261116_1965836.html"


def fetch(url, payload=None, timeout=30):
    headers = dict(UA)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
            return r.status, body, time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:500], time.time() - t0
    except Exception as e:  # noqa: BLE001
        return -1, f"{type(e).__name__}: {e}", time.time() - t0


def main():
    dump_tree = "--dump-tree" in sys.argv
    results = []

    def record(name, ok, detail, elapsed):
        results.append((name, ok, detail, elapsed))
        print(f"[{'PASS' if ok else 'FAIL'}] {name} ({elapsed:.1f}s): {detail[:200]}")

    # 1. 统计局指标树（懒加载：code=7 顶层 → pid 逐层展开到70城节点）
    t0 = time.time()
    ok, detail = False, ""
    try:
        st, body, _ = fetch(NBS_TREE)
        root = json.loads(body)["data"][0]["_id"]
        st, body, _ = fetch(NBS_TREE + f"&pid={root}")
        price = next(x for x in json.loads(body)["data"] if x["_name"] == "价格")
        st, body, _ = fetch(NBS_TREE + f"&pid={price['_id']}")
        node = next(x for x in json.loads(body)["data"] if x["_id"] == NBS_CID)
        ok = True
        detail = f"找到70城指标节点「{node['_name']}」isLeaf={node['isLeaf']}"
        if dump_tree:
            print("--- 70城节点 ---")
            print(json.dumps(node, ensure_ascii=False, indent=1)[:2000])
    except Exception as e:  # noqa: BLE001
        detail = f"展开失败 {type(e).__name__}: {e}"
    record("nbs_tree", ok, detail, time.time() - t0)

    # 2. 统计局 esData
    payload = {
        "cid": NBS_CID, "rootId": NBS_ROOT, "indicatorIds": [NBS_IND],
        "das": [{"text": "北京", "value": "110000000000"}],
        "dts": ["202608MM-202610MM"], "showType": 1,
    }
    st, body, el = fetch(NBS_DATA, payload)
    ok = st == 200 and "values" in body and "北京" in body
    record("nbs_esdata", ok, f"HTTP {st}, body[:300]={body[:300]}", el)

    # 3. 东财
    st, body, el = fetch(EM_URL)
    try:
        em = json.loads(body)
        rows = (em.get("result") or {}).get("data") or []
        ok = st == 200 and len(rows) > 0
        detail = f"HTTP {st}, {len(rows)} 行, 示例={json.dumps(rows[0], ensure_ascii=False)[:150]}" if ok else f"HTTP {st}, body[:300]={body[:300]}"
    except Exception as e:  # noqa: BLE001
        ok, detail = False, f"HTTP {st}, 解析失败 {e}, body[:300]={body[:300]}"
    record("eastmoney", ok, detail, el)

    # 4. 中指 SSR 数据页
    st, body, el = fetch(CIH_SSR)
    ok = st == 200 and "__INITIAL_STATE__" in body and "averageHuanBi" in body
    record("cih_ssr", ok, f"HTTP {st}, len={len(body)}, 含SSR数据={ok}", el)

    # 5. 中指新闻稿
    st, body, el = fetch(CIH_NEWS)
    ok = st == 200 and "百城" in body
    record("cih_news", ok, f"HTTP {st}, len={len(body)}, 含百城={ok}", el)

    # 6. 统计局新闻稿
    st, body, el = fetch(NBS_PRESS)
    ok = st == 200 and "70个大中城市" in body
    record("nbs_press", ok, f"HTTP {st}, len={len(body)}, 含70城={ok}", el)

    n_pass = sum(1 for _, ok, _, _ in results if ok)
    print(f"\n== {n_pass}/{len(results)} PASS ==")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## 数据源探测结果\n\n| 源 | 结果 | 耗时 | 详情 |\n|---|---|---|---|\n")
            for name, ok, detail, el in results:
                d = detail.replace("|", "\\|").replace("\n", " ")[:160]
                f.write(f"| {name} | {'✅ PASS' if ok else '❌ FAIL'} | {el:.1f}s | {d} |\n")

    sys.exit(0 if n_pass == len(results) else 1)


if __name__ == "__main__":
    main()