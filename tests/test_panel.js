
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {test} = require("node:test");
const vm = require("node:vm");

const source = execFileSync(process.env.PYTHON || "python3", [
    "-c", "from src.build_panel import JS; print(JS)",
], {encoding: "utf8", env: {...process.env, PYTHONIOENCODING: "utf-8"}});

function options(chart, fixtures, setup) {
    const charts = {};
    const ctx = {
        document: {addEventListener() {}, getElementById() { return null; }},
        fixtures,
        charts,
    };
    vm.createContext(ctx);
    vm.runInContext(source.replace("__DATA__", "fixtures"), ctx);
    ctx.tok = () => "";
    ctx.pal = () => ({});
    ctx.mk = (id, option) => { charts[id] = option; };
    vm.runInContext(setup, ctx);
    return charts[chart];
}

test("price chart leaves the missing natural month empty", () => {
    const data = {price: {cih_new: {"2016-11": 100, "2017-01": 103}, cih_esf: {}}};
    const chart = options("chart-price", data, "state.range='all'; renderPrice()");
    assert.deepEqual(Array.from(chart.xAxis.data), ["2016-11", "2016-12", "2017-01"]);
    assert.deepEqual(Array.from(chart.series[0].data), [100, null, 103]);
    assert.equal(chart.series[0].connectNulls, false);
});

test("zero improvement sorts above a negative value and a missing value is omitted", () => {
    const data = {rank: [
        {city: "零", mom: 0, narrow: 0},
        {city: "负", mom: 0, narrow: -0.2},
        {city: "缺失", mom: 0, narrow: null},
        {city: "正", mom: 0, narrow: 0.2},
    ]};
    const chart = options("chart-rank", data, "state.rankSort='narrow'; renderRank()");
    assert.deepEqual(Array.from(chart.yAxis.data), ["正", "零", "负"]);
    assert.equal(chart.series[0].data[1], null);
    assert.deepEqual(Array.from(chart.series[1].data[1].value), [0, "零"]);
    assert.equal(chart.series[1].data[1].label.formatter, "0.0 个百分点");
});

test("Nanjing chart leaves an unpublished trade month empty", () => {
    const data = {nanjing: {
        markets: {new: {areas: {"2026-01": 200000, "2026-03": 300000}},
                  esf: {areas: {"2026-01": 500000, "2026-02": 600000, "2026-03": 800000}}},
        size_labels: {up_to_90: "90㎡及以下", "90_to_144": "＞90 至 144㎡", over_144: "144㎡以上"},
        size: {mom: {up_to_90: {}, "90_to_144": {}, over_144: {}}},
    }};
    const chart = options("chart-nj-trades", data, "renderNanjing()");
    assert.deepEqual(Array.from(chart.xAxis.data), ["2026-01", "2026-02", "2026-03"]);
    assert.deepEqual(Array.from(chart.series[0].data), [20, null, 30]);
});
