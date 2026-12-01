
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import common, fetch_nanjing, nanjing


def new_data():
    return {
        "cityName": "南京",
        "monthInfo": {
            "resultCode": 200,
            "indexs": [{"value": "dealArea", "unit": "万㎡"}, {"value": "dealNum", "unit": "套"}],
            "showList": [{"row_0": "2026-10", "0": 23.34, "1": 1834}],
        },
        "dealMonth": {
            "schema": [{"name": "dealArea", "index": 0, "unit": "万㎡"}, {"name": "date", "index": 1}],
            "data": [["24.07", "26-09"], ["23.61", "26-10"], ["19.1", "26-11"]],
        },
    }


class NanjingMarketTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.data = Path(folder)
        self.enterContext(patch.object(common, "DATA_DIR", folder))

    def test_official_report_uses_residential_area_and_marks_rounded_units(self):
        article = {
            "title": "2026年10月南京房地产市场分析", "releaseTime": "2026-11-13 00:00:00",
            "content": ("<p>二、商品房成交 50万m²。</p><p>三、二手房成交</p>"
                        "<p>全市二手房网签面积97.94 万m<sup>2</sup>，"
                        "其中二手住宅交易成交面积 93.00 万㎡（1. 01 万套）。</p>"),
        }
        row = fetch_nanjing.parse_esf_report(article, "2026-10", "https://example.test/october")
        self.assertEqual((row["area_m2"], row["units"], row["units_rounded"]), (930000, 10100, "1"))
        self.assertEqual(row["published_date"], "2026-11-13")
        article["title"] = "2026年1—2月南京房地产市场分析"
        with self.assertRaises(ValueError):
            fetch_nanjing.parse_esf_report(article, "2026-02", "https://example.test/january-february")

    def test_official_public_endpoint_accepts_string_success_code(self):
        article_id = "a" * 32
        title = "2026年10月南京房地产市场分析"
        with patch.object(fetch_nanjing, "http", side_effect=[
            {"code": "0", "data": [{"title": title, "id": article_id}]},
            {"code": "0", "data": {"title": title, "releaseTime": "2026-11-13",
                                   "content": "三、二手房成交。二手住宅交易成交面积93万平方米(1.01万套)。"}},
        ]):
            rows, latest, errors = fetch_nanjing.fetch_esf({})
        self.assertEqual((latest, errors, rows[0]["area_m2"]), ("2026-10", {}, 930000))

    def test_release_snapshot_wins_and_months_after_it_are_excluded(self):
        rows, latest, _ = fetch_nanjing.parse_new_data(new_data())
        actual = {row["month"]: (row["area_m2"], row.get("units")) for row in rows}
        self.assertEqual(latest, "2026-10")
        self.assertEqual(actual, {"2026-09": (240700, None), "2026-10": (233400, 1834)})

    def test_size_index_uses_stationary_100_as_zero(self):
        values = [{"_id": identifier, "da": "320100000000", "value": number}
                  for identifiers, numbers in zip(fetch_nanjing.SIZE_IDS.values(),
                                                  ((99.8, 95.9), (100.1, 96.9), (100.0, 96.7)))
                  for identifier, number in zip(identifiers, numbers)]
        rows = fetch_nanjing.parse_sizes({"success": True, "data": [{"code": "202610MM", "values": values}]},
                                        "2024-01", "2026-10")
        self.assertEqual({r["band"]: (r["mom_pct"], r["yoy_pct"]) for r in rows},
                         {"up_to_90": (-0.2, -4.1), "90_to_144": (0.1, -3.1), "over_144": (0.0, -3.3)})

    def test_missing_month_and_publication_lag_do_not_create_joint_signal(self):
        rows = {("esf", month): {"month": month, "market": "esf", "area_m2": area,
                                "source_url": "https://example.test/"} for month, area in (
            ("2025-08", 100), ("2025-09", 100), ("2025-10", 100),
            ("2026-08", 90), ("2026-10", 120),
        )}
        nanjing.save(nanjing.TRADE_FILE, rows, nanjing.TRADE_FIELDS)
        tables = {("nbs70", "new"): {}, ("nbs70", "esf"): {("南京", "2026-10"): {"mom_pct": "-0.1"}}}
        result = nanjing.collect(tables)["markets"]["esf"]["latest"]
        self.assertIsNone(result["volume_mom"])
        self.assertIsNone(result["trailing_yoy"])
        self.assertEqual(result["volume_yoy"], 20)
        self.assertIsNone(result["state"])

        rows["esf", "2026-09"] = {**rows["esf", "2026-08"], "month": "2026-09", "area_m2": 110}
        nanjing.save(nanjing.TRADE_FILE, rows, nanjing.TRADE_FIELDS)
        result = nanjing.collect(tables)["markets"]["esf"]["latest"]
        self.assertEqual((result["state"], result["volume_mom"], result["trailing_yoy"]), ("量升价跌", 9.1, 6.7))
        tables["nbs70", "esf"]["南京", "2026-11"] = {"mom_pct": "0.2"}
        self.assertIsNone(nanjing.collect(tables)["markets"]["esf"]["latest"]["state"])

    def test_source_error_keeps_data_and_following_success_is_idempotent(self):
        meta = {"nbs70": {"latest": "2026-10"}}
        data = new_data()
        with patch.object(fetch_nanjing.fetch_cih, "_ssr", return_value={"data": data}), \
             patch.object(fetch_nanjing, "fetch_esf", side_effect=RuntimeError("城市月报暂不可达")), \
             patch.object(fetch_nanjing, "fetch_sizes", return_value=([], "2026-10", {})):
            first = fetch_nanjing.refresh(meta)
            before = (self.data / nanjing.TRADE_FILE).read_bytes()
            again = fetch_nanjing.refresh(meta)
        self.assertEqual(first, again)
        self.assertEqual(again["new"]["status"], "ok")
        self.assertEqual(again["esf"]["status"], "error")
        self.assertEqual((self.data / nanjing.TRADE_FILE).read_bytes(), before)
