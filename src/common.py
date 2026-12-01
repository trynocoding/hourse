"""公共工具：HTTP（带重试）、月份换算、CSV 读写。stdlib only。"""
import csv
import io
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode
from pathlib import Path
from datetime import datetime, timezone, timedelta

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
CST = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")


def http(url, payload=None, tries=4, timeout=60, raw=False, *, form=None):
    """GET、表单 POST 或 JSON POST，指数退避重试。返回 json 或原始文本。"""
    headers = dict(UA)
    data = None
    if form is not None:
        if payload is not None:
            raise ValueError("payload 和 form 只能使用一个")
        data = urlencode(form).encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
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


def valid_month(value):
    return isinstance(value, str) and re.fullmatch(r"(?!0000)\d{4}-(0[1-9]|1[0-2])", value) is not None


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


def write_if_changed(path, content):
    target = Path(path)
    if target.exists() and target.read_bytes() == content:
        return False

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temporary:
        try:
            temporary.write(content)
            temporary.close()
            os.chmod(temporary.name, 0o644)
            os.replace(temporary.name, target)
        finally:
            if os.path.exists(temporary.name):
                os.unlink(temporary.name)
    return True


def write_csv(path, rows, fieldnames):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key) for key in fieldnames})
    return write_if_changed(path, output.getvalue().encode("utf-8"))


def load_meta():
    p = os.path.join(DATA_DIR, "meta.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_meta(meta):
    content = json.dumps(meta, ensure_ascii=False, indent=1) + "\n"
    return write_if_changed(os.path.join(DATA_DIR, "meta.json"), content.encode("utf-8"))
