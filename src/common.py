"""公共工具：HTTP（带重试）、月份换算、CSV 读写。stdlib only。"""
import csv
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
CST = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")


def http(url, payload=None, tries=4, timeout=60, raw=False):
    """GET 或 POST(JSON)，指数退避重试。返回 json 或原始文本。"""
    headers = dict(UA)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    last = None
    for a in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read().decode("utf-8", "replace")
                return body if raw else json.loads(body)
        except Exception as e:  # noqa: BLE001
            last = e
            if a < tries - 1:
                time.sleep(1.5 * (a + 1))
    raise RuntimeError(f"HTTP 失败 {url}: {last}")


def now_iso():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def month_code(m):
    """'2026-10' -> '202610MM'"""
    return m.replace("-", "") + "MM"


def month_str(code):
    """'202610MM' -> '2026-10'"""
    c = code.replace("MM", "")
    return f"{c[:4]}-{c[4:6]}"


def prev_month(m):
    y, mo = map(int, m.split("-"))
    mo -= 1
    if mo == 0:
        y, mo = y - 1, 12
    return f"{y:04d}-{mo:02d}"


def month_range(start, end):
    """含端点的 'YYYY-MM' 序列。"""
    out = []
    cur = start
    while cur <= end:
        out.append(cur)
        y, mo = map(int, cur.split("-"))
        mo += 1
        if mo == 13:
            y, mo = y + 1, 1
        cur = f"{y:04d}-{mo:02d}"
    return out


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fieldnames):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fieldnames})


def load_meta():
    p = os.path.join(DATA_DIR, "meta.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_meta(meta):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)