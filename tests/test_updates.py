
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import build_panel, common, fetch_cih, fetch_eastmoney, fetch_nbs, signals, store, update
from src.config import CIH_SSR_ESF, CIH_SSR_NEW, IND


class TemporaryData(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.data = Path(folder)
        self.enterContext(patch.object(store, "DATA_DIR", folder))
        self.enterContext(patch.object(common, "DATA_DIR", folder))


class StoreTests(TemporaryData):
    def test_overlapping_sources_preserve_values_and_use_source_priority(self):
        key = {"city": "全国", "month": "2026-11"}
        self.assertEqual(store.upsert("cih100", "national_esf", [{
            **key, "mom_pct": -0.5899, "prov": "cih_ssr", "fetched_at": "first",
        }]), (1, 0, 1))
        store.upsert("cih100", "national_esf", [{
            **key, "mom_pct": -0.59, "yoy_pct": -6.39,
            "prov": "cih_news", "fetched_at": "second",
        }])
        store.upsert("cih100", "national_esf", [{
            **key, "mom_pct": -0.5899, "yoy_pct": None,
            "prov": "cih_ssr", "fetched_at": "third",
        }])
        row = store.load("cih100", "national_esf")[("全国", "2026-11")]
        self.assertEqual((float(row["mom_pct"]), float(row["yoy_pct"])), (-0.5899, -6.39))
        file = self.data / "cih100_national_esf.csv"
        before = file.read_bytes()
        self.assertEqual(store.upsert("cih100", "national_esf", [{
            **key, "mom_pct": "-0.58990", "prov": "cih_ssr", "fetched_at": "fourth",
        }]), (0, 0, 1))
        self.assertEqual(file.read_bytes(), before)

    def test_invalid_batch_preserves_the_existing_file(self):
        key = {"city": "全国", "month": "2026-11", "prov": "cih_ssr"}
        store.upsert("cih100", "national_esf", [{**key, "avg_price": 12303}])
        path = self.data / "cih100_national_esf.csv"
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            store.upsert("cih100", "national_esf", [
                {**key, "avg_price": 12304}, {**key, "month": "2026-13", "avg_price": 1},
            ])
        self.assertEqual(path.read_bytes(), before)


class NbsUpdateTests(TemporaryData):
    cities = {"北京": "11", "南京": "32"}

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(fetch_nbs, "CITIES70", self.cities))
        self.enterContext(patch.object(update, "CITIES70", self.cities, create=True))
        self.enterContext(patch.object(fetch_nbs.time, "sleep"))

    def seed(self, month, cities=("北京", "南京"), markets=("new", "esf")):
        for market in markets:
            store.upsert("nbs70", market, [
                {"city": city, "month": month, "mom_pct": -0.2, "yoy_pct": -1,
                 "prov": "nbs_api"} for city in cities
            ])

    def api(self, url, payload, **_):
        start, end = (common.month_str(part) for part in payload["dts"][0].split("-"))
        return {"data": [
            {"code": common.month_code(month), "values": [
                {"_id": value, "value": 99} for key, value in IND.items() if not key.endswith("fix")
            ]} for month in common.month_range(max(start, "2026-09"), min(end, "2026-11"))
        ]}

    def test_update_repairs_missed_month_and_partial_latest_month(self):
        self.seed("2026-09")
        self.seed("2026-11", ("北京",))
        self.seed("2026-11", ("南京",), ("esf",))
        with patch.object(fetch_nbs, "http", side_effect=self.api), \
             patch.object(fetch_eastmoney, "http", return_value={"result": {"data": []}}):
            update.update_nbs({})
        for market in ("new", "esf"):
            rows = store.load("nbs70", market)
            for city in self.cities:
                for month in ("2026-10", "2026-11"):
                    self.assertNotEqual(rows.get((city, month), {}).get("yoy_pct", ""), "")

    def test_eastmoney_only_fills_missing_fields_then_nbs_can_replace_it(self):
        key = {"city": "南京", "month": "2026-11"}
        store.upsert("nbs70", "esf", [{**key, "mom_pct": -0.2, "prov": "nbs_api"}])
        raw = {"CITY": "南京", "REPORT_DATE": "2026-11-01 00:00:00",
               "SECOND_HOUSE_SEQUENTIAL": 99.7, "SECOND_HOUSE_SAME": 98}
        with patch.object(fetch_eastmoney, "http", return_value={"result": {"data": [raw]}}):
            fetch_eastmoney.fallback_upsert("2026-11")
            checked, mismatches = fetch_eastmoney.cross_check("2026-11")
        row = store.load("nbs70", "esf")[("南京", "2026-11")]
        self.assertEqual((float(row["mom_pct"]), float(row["yoy_pct"])), (-0.2, -2))
        self.assertEqual(checked, 1)
        self.assertEqual(len(mismatches), 1)
        store.upsert("nbs70", "esf", [{**key, "yoy_pct": -1.5, "prov": "nbs_api"}])
        row = store.load("nbs70", "esf")[("南京", "2026-11")]
        self.assertEqual(float(row["yoy_pct"]), -1.5)
        self.assertEqual(row["prov"], "nbs_api")


class CihFixtures:

    article_url = "https://www.cih-index.com/news/2026-12-01/42.html"
    index_url = fetch_cih.MARKET_LIST + "?pageNum=1"
    summary = ("2026年11月，百城二手住宅均价为12303元/平方米，环比下跌0.59%、同比下跌6.39%。"
               "百城新建住宅均价为17338元/平方米，环比上涨0.13%、同比上涨1.77%。")
    cities = [{"city": f"城市 {index}", "date": "11", "average": 10000,
               "averageHuanBi": 0, "averageTongBi": -1} for index in range(100)]

    def ssr(self, url, **_):
        if url in fetch_cih.SSR_URLS.values():
            month = "2026.11" if url == CIH_SSR_NEW else "2026-11"
            data = {"topInfoDate": month, "topInfo": {"date": "11"}, "cityIndexInfo": self.cities}
            if url != CIH_SSR_NEW:
                data["chartData"] = [{"city": "全国", "date": "2026-11",
                                      "average": 12303, "averageHuanBi": -0.5899}]
        elif url == self.index_url:
            data = {"newsData": {"result": [
                {"dataId": "42", "newsDay": "2026-12-01 08:15:00",
                 "normalColumnData": {"summary": self.summary}},
            ]}}
        elif url == self.article_url:
            data = {"newsDetail": {"newsSummary": self.summary},
                    "landDataInfo": {"esfHouseTopInfoDate": "2026.11",
                                     "esfHouseTopInfo": {"date": "11", "average": 12303,
                                                        "averageHuanBi": -0.5899,
                                                        "averageTongBi": -6.3912}}}
        else:
            raise AssertionError(f"Unexpected fetch: {url}")
        return "__INITIAL_STATE__=" + json.dumps({"data": data}, ensure_ascii=False)

class CihUpdateTests(CihFixtures, TemporaryData):
    def test_latest_report_is_discovered_and_fills_missing_snapshot_yoy(self):
        meta = {"cih100": {"snapshot_error": "旧错误"}}
        with patch.object(fetch_cih, "http", side_effect=self.ssr), \
             patch.object(fetch_cih.time, "sleep"):
            update.update_cih(meta)
            before = {path.name: path.read_bytes() for path in self.data.glob("*.csv")}
            previous = copy.deepcopy(meta)
            update.update_cih(meta)
        self.assertEqual(meta, previous)
        self.assertEqual({path.name: path.read_bytes() for path in self.data.glob("*.csv")}, before)
        self.assertEqual(meta["cih100"]["status"], "ok")
        self.assertNotIn("snapshot_error", meta["cih100"])
        self.assertEqual(len(store.load("cih100", "city_esf")), 100)
        self.assertEqual(float(store.load("cih100", "national_esf")[("全国", "2026-11")]["yoy_pct"]),
                         -6.3912)

    def test_one_broken_snapshot_does_not_prevent_other_market_and_news(self):
        def fetch(url, **kwargs):
            if url == CIH_SSR_ESF:
                raise RuntimeError("二手房接口不可达")
            return self.ssr(url, **kwargs)

        with patch.object(fetch_cih, "http", side_effect=fetch), \
             patch.object(fetch_cih.time, "sleep"):
            result = update.update_cih({})
        self.assertEqual(result["status"], "partial")
        self.assertIn("二手房接口不可达", result["markets"]["esf"]["error"])
        self.assertEqual(len(store.load("cih100", "city_new")), 100)
        self.assertIn(("全国", "2026-11"), store.load("cih100", "national_esf"))


class SignalTests(TemporaryData):
    def test_unconfirmed_positive_momentum_with_missing_yoy_is_insufficient(self):
        months = {month: 0.2 for month in common.month_range("2026-09", "2026-11")}
        self.assertEqual(signals.classify(months, {}, "2026-11"), "数据不足")

    def test_comparison_city_cannot_publish_a_purchase_window(self):
        for source, market, city, prov in (
            ("nbs70", "esf", "南京", "nbs_api"),
            ("cih100", "city_esf", "苏州", "cih_ssr"),
        ):
            store.upsert(source, market, [
                {"city": city, "month": month, "mom_pct": 0.2, "yoy_pct": 1, "prov": prov}
                for month in common.month_range("2026-09", "2026-11")
            ])
        rows = {row["city"]: row for row in signals.compute_all() if row["month"] == "2026-11"}
        self.assertEqual(rows["南京"]["window"], "出手窗口")
        self.assertEqual(rows["苏州"]["state"], "回暖确认")
        self.assertEqual(rows["苏州"]["window"], "—")


class PipelineTests(CihFixtures, TemporaryData):
    def test_nbs_failure_is_recorded_while_cih_builds_and_a_repeat_is_noop(self):
        panel = self.data / "panel" / "index.html"
        common.save_meta({"nbs70": {"latest": "2026-10", "last_success_at": "2026-11-16T09:00:00+08:00"}})
        with patch.object(fetch_nbs, "http", side_effect=RuntimeError("统计局暂不可达")), \
             patch.object(update.fetch_nanjing, "refresh", side_effect=lambda meta: meta.setdefault("nanjing", {})), \
             patch.object(fetch_cih, "http", side_effect=self.ssr), \
             patch.object(fetch_cih.time, "sleep"), patch.object(build_panel, "OUT", panel), \
             patch.object(update, "now_iso", side_effect=["2026-12-01T10:00:00+08:00",
                                                          "2026-12-01T12:00:00+08:00"]):
            first = update.main()
            before = {path.relative_to(self.data): path.read_bytes()
                      for path in self.data.rglob("*") if path.is_file()}
            update.main()
        after = {path.relative_to(self.data): path.read_bytes()
                 for path in self.data.rglob("*") if path.is_file()}
        self.assertEqual(after, before)
        self.assertEqual(first["nbs"]["status"], "error")
        self.assertEqual(first["cih"]["status"], "ok")
        self.assertIn("统计局暂不可达", panel.read_text(encoding="utf-8"))
        self.assertIsNotNone(common.load_meta()["nbs70"]["last_success_at"])
