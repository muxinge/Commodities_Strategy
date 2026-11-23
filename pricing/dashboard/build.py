"""Build a single self-contained HTML calendar-spread tool for the Waha-Henry basis.

Reads the published model outputs and the Bloomberg forward drops, bakes
everything into one JSON blob and writes `index.html` next to this file. No
server, no build step: double-click the file.

    /Users/andyge/Commodities_Strategy/.venv/bin/python pricing/dashboard/build.py

Every number on the page is pulled from a published artefact where one
exists. The handful that exist only in a docstring or a test are carried in
STATED_CONSTANTS, each with the file that states it, and the page prints that
provenance beside the number.
"""
from __future__ import annotations

import calendar
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
NETBACK = REPO / "pricing" / "waha_netback" / "runs" / "forecast"
PRICE = REPO / "pricing" / "waha_price" / "runs" / "forecast"
CURVE_SRC = REPO / "pricing" / "net-storage" / "src"
CURVE_DATA = REPO / "pricing" / "net-storage" / "data"
ADDITIONS = (
    REPO
    / "pricing"
    / "net_exports"
    / "reference_capacity_balance"
    / "data"
    / "permian_takeaway_additions.csv"
)
OUT = HERE / "index.html"

#: Numbers that are NOT in any published JSON. Each one names the file that
#: states it. The page prints the source next to the figure so a reader can
#: tell a pulled number from a typed one.
STATED_CONSTANTS = {
    "forward_benchmark": {
        "source": (
            "pricing/waha_netback/tests/test_compare.py"
            "::test_the_market_s_own_waha_forward_beats_the_model_on_every_metric"
        ),
        "market_mae": 0.805,
        "market_correlation": 0.904,
        "market_r2": 0.787,
        # Kept in step with summary.json/backtest_metrics, which is
        # generated. These two disagreed once -- 1.105 against 1.091 --
        # because the per-month capacity fix moved every month onto the
        # residual rung and the typed figures were not updated. The page
        # showed both on one screen. test_compare.py now asserts the
        # generated and typed figures agree.
        "model_mae": 1.091,
        "model_correlation": 0.877,
        "model_r2": 0.653,
        "persistence_mae": 0.830,
        "note": (
            "The Waha basis contract quotes a forward for the same delivery month, "
            "settling at the same moment as the Gulf Coast price the model reads. "
            "It wins on all three metrics, and so does plain persistence."
        ),
    },
    "band_coverage": {
        "source": "pricing/waha_netback/src/compare.py::band_backtest (docstring)",
        "inside": 4,
        "n": 39,
        "share": 4 / 39,
        "zero_width_months": 35,
        "width_for_80pc": 3.12,
        "misses_above": 11,
        "misses_below": 24,
        "note": (
            "The band carries capacity uncertainty and nothing else -- no part of "
            "the model's own error. It is exactly $0.00 wide in 35 of the 39 months."
        ),
    },
    "nowcast": {
        "source": (
            "pricing/waha_netback/tests/test_compare.py"
            "::test_the_high_prices_are_read_off_the_gulf_coast_not_forecast"
        ),
        "note": (
            "The backtest is a NOWCAST, not a forecast: the model reads the settled "
            "Gulf Coast price for the delivery month and subtracts a fitted spread. "
            "The level is an input it copies, so this is the easy version of the "
            "question and the scores above are the optimistic case."
        ),
    },
}


def _scenario_order(found: list[str]) -> list[str]:
    preferred = [
        "base",
        "p05",
        "p25",
        "p75",
        "p95",
        "warm",
        "cold",
        "high_production",
        "low_production",
    ]
    ordered = [s for s in preferred if s in found]
    return ordered + sorted(s for s in found if s not in ordered)


def _pivot(frame: pd.DataFrame, component: str) -> dict:
    sub = frame[frame["component"] == component]
    out: dict[str, dict[str, float]] = {}
    for (period, scenario), rows in sub.groupby(["period", "scenario"]):
        out.setdefault(str(period), {})[str(scenario)] = round(
            float(rows["value"].iloc[0]), 4
        )
    return out


def load_market_basis() -> dict:
    """Newest `waha_basis` print per delivery month, via net-storage's loader."""
    sys.path.insert(0, str(CURVE_SRC))
    try:
        import curve  # noqa: PLC0415
    finally:
        pass
    tidy = curve.load_curve(CURVE_DATA)
    basis = tidy[tidy["leg"] == "waha_basis"]
    newest = basis.sort_values("as_of").groupby("delivery_month").tail(1)
    out = {}
    for row in newest.itertuples():
        out[str(row.delivery_month)] = {
            "last": round(float(row.last), 4),
            "as_of": pd.Timestamp(row.as_of).strftime("%Y-%m-%d"),
            "stale": bool(row.stale),
            "security": str(row.security),
        }
    return out


def unmodelled_additions(months: list[str]) -> dict:
    """Low-confidence takeaway additions dated inside the published strip."""
    adds = pd.read_csv(ADDITIONS)
    first = min(months)
    inside = adds[
        (adds["approx_in_service"] >= first) & (adds["confidence"] == "low")
    ]
    inside = inside[inside["approx_in_service"] <= "2027-12"]
    return {
        "bcf_d": round(float(inside["capacity_added_bcfd"].sum()), 2),
        "pipelines": [
            f"{r.pipeline} {r.capacity_added_bcfd} Bcf/d ({r.approx_in_service})"
            for r in inside.itertuples()
        ],
        "source": "pricing/net_exports/reference_capacity_balance/data/"
        "permian_takeaway_additions.csv (confidence=low, in service inside the strip)",
    }


def collect() -> dict:
    netback = pd.read_csv(NETBACK / "waha_netback.csv")
    scen = pd.read_csv(NETBACK / "waha_netback_scenarios.csv")
    nb_summary = json.loads((NETBACK / "summary.json").read_text())
    price = pd.read_csv(PRICE / "waha_price.csv")
    pr_summary = json.loads((PRICE / "summary.json").read_text())

    months = sorted(str(m) for m in netback["period"].unique())
    scenarios = _scenario_order([str(s) for s in netback["scenario"].unique()])

    price_month = price[
        (price["period_type"] == "month") & (price["period"].isin(months))
    ]

    anchor = "2026-11-21"  # stack.py: capacity.ANCHOR_SURVEY_DATE

    must_leave: dict[str, dict[str, float]] = {}
    for row in scen.itertuples():
        must_leave.setdefault(str(row.period), {})[str(row.scenario)] = round(
            float(row.must_leave), 3
        )

    return {
        "generated_at": pd.Timestamp.now("UTC").strftime("%Y-%m-%d %H:%M UTC"),
        "issued_at": str(netback["issued_at"].iloc[0]),
        "source_vintage": str(netback["source_vintage"].iloc[0]),
        "months": months,
        "scenarios": scenarios,
        "days": {m: calendar.monthrange(int(m[:4]), int(m[5:7]))[1] for m in months},
        "netback_basis": _pivot(netback, "WahaNetbackBasis"),
        "netback_outright": _pivot(netback, "WahaNetback"),
        "price_basis": _pivot(price_month, "WahaBasis"),
        "price_outright": _pivot(price_month, "WahaPrice"),
        "must_leave": must_leave,
        "marginal_route": nb_summary.get("marginal_route", {}),
        "band_diagnosis": nb_summary.get("band_diagnosis", {}).get("months", {}),
        "band_notes": {
            k: v
            for k, v in nb_summary.get("band_diagnosis", {}).items()
            if k != "months"
        },
        "market_basis": load_market_basis(),
        "honesty": {
            "netback": {
                "validated": nb_summary.get("validated"),
                "validated_reason": nb_summary.get("validated_reason"),
                "backtest_metrics": nb_summary.get("backtest_metrics", {}),
                "limits": nb_summary.get("limits", []),
            },
            "price": {
                "validated": pr_summary.get("validated"),
                "validated_reason": pr_summary.get("validated_reason"),
                "coverage": pr_summary.get("coverage", {}).get("share"),
                "coverage_months": pr_summary.get("coverage", {}).get("months"),
                "coverage_in_sample": pr_summary.get("coverage", {}).get("in_sample"),
            },
            "stated": STATED_CONSTANTS,
            "capacity_anchor": {
                "anchor_survey_date": anchor,
                "source": "pricing/waha_netback/src/stack.py "
                "(capacity.ANCHOR_SURVEY_DATE)",
                "note": "Every published delivery month is after the anchor survey, "
                "so the capacity read is stale from 2026-12 onward.",
                "additions": unmodelled_additions(months),
            },
        },
    }


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Waha-Henry Basis Calendar Spread</title>
<style>
 body{font:13px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;
      margin:0;padding:18px 22px 60px;color:#111;background:#fff;max-width:1100px}
 h1{font-size:19px;margin:0 0 2px}
 h2{font-size:14px;margin:26px 0 8px;border-bottom:1px solid #ccc;padding-bottom:3px}
 .sub{color:#666;font-size:11px;margin-bottom:16px}
 table{border-collapse:collapse;font-size:12px;margin:6px 0}
 th,td{border:1px solid #ccc;padding:3px 7px;text-align:right}
 th{background:#f2f2f2;text-align:right;font-weight:600}
 td.l,th.l{text-align:left}
 tr.env td{background:#f7f7f7;font-weight:600}
 .ctl{display:flex;gap:18px;align-items:flex-end;flex-wrap:wrap;
      background:#f7f7f7;border:1px solid #ccc;padding:10px 12px}
 .ctl label{display:block;font-size:11px;color:#555;margin-bottom:3px}
 select,input{font:13px inherit;padding:3px 5px;border:1px solid #999}
 .cards{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}
 .card{border:1px solid #ccc;padding:8px 12px;min-width:150px}
 .card .k{font-size:10px;color:#666;text-transform:uppercase;letter-spacing:.4px}
 .card .v{font-size:20px;font-weight:600;margin-top:2px}
 .card .n{font-size:10px;color:#777;margin-top:2px}
 .warn{border:2px solid #b00;background:#fff4f4;padding:10px 14px;margin:14px 0}
 .warn h3{margin:0 0 6px;font-size:13px;color:#b00}
 .warn ul{margin:0;padding-left:18px}
 .warn li{margin-bottom:6px}
 .src{color:#777;font-size:10px}
 code{font-size:11px;background:#f0f0f0;padding:0 3px}
 .pos{color:#060}.neg{color:#b00}
 details{margin-top:8px;font-size:11px}
 .bars{margin:8px 0}
</style>
</head>
<body>
<h1>Waha-Henry basis: calendar spread tool</h1>
<div class="sub" id="stamp"></div>

<div class="warn">
<h3>READ THIS FIRST &mdash; NEITHER MODEL IS VALIDATED</h3>
<ul id="honesty"></ul>
</div>

<h2>1. Pick the spread</h2>
<div class="ctl">
  <div><label for="front">Front month (long)</label><select id="front"></select></div>
  <div><label for="back">Back month (short)</label><select id="back"></select></div>
  <div><label for="notional">Notional (MMBtu/d)</label>
       <input id="notional" type="number" value="10000" step="1000" min="0"></div>
  <div><label for="model">Model for the headline</label><select id="model">
       <option value="netback">waha_netback (LP dual)</option>
       <option value="price">waha_price (Monte Carlo)</option>
       </select></div>
</div>

<div class="cards" id="cards"></div>
<div class="sub" id="pnlnote"></div>

<h2>2. The two legs, both models, and the market</h2>
<table id="legs"></table>

<h2>3. The spread across all nine scenarios</h2>
<table id="scen"></table>
<div class="bars" id="bars"></div>

<h2>4. Month-by-month basis (base scenario)</h2>
<table id="strip"></table>

<h2>5. Everything we know is wrong with this</h2>
<div id="limits"></div>

<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
const D = JSON.parse(document.getElementById('payload').textContent);
const f2 = x => (x===null||x===undefined||isNaN(x)) ? '--' : x.toFixed(2);
const f3 = x => (x===null||x===undefined||isNaN(x)) ? '--' : x.toFixed(3);
const sgn = x => (x===null||x===undefined||isNaN(x)) ? '' : (x>=0?'pos':'neg');
const money = x => (x===null||x===undefined||isNaN(x)) ? '--'
  : (x<0?'-$':'$') + Math.abs(x).toLocaleString(undefined,{maximumFractionDigits:0});

document.getElementById('stamp').textContent =
  'Built ' + D.generated_at + ' | model issued_at ' + D.issued_at +
  ' | source vintage ' + D.source_vintage +
  ' | delivery months ' + D.months[0] + '..' + D.months[D.months.length-1] +
  ' | nine scenarios: ' + D.scenarios.join(', ');

/* ---------- honesty panel: nothing here is behind a toggle ---------- */
const H = D.honesty, S = H.stated;
const bt = H.netback.backtest_metrics;
const fb = S.forward_benchmark, bc = S.band_coverage;
const li = [];
li.push('<b>validated: false for BOTH models.</b> waha_netback: <code>validated=' +
  H.netback.validated + '</code>. waha_price: <code>validated=' + H.price.validated +
  '</code>. <span class="src">pulled from each run\\'s summary.json</span>');
li.push('<b>The netback backtest is a NOWCAST, not a forecast.</b> MAE $' +
  f2(bt.mae) + ', correlation ' + (bt.correlation>=0?'+':'') + f3(bt.correlation) +
  ', R2 ' + (bt.r2>=0?'+':'') + f2(bt.r2) + ' over ' + bt.n + ' months (mean error +$' +
  f2(bt.me) + ', direction ' + (100*bt.direction).toFixed(0) + '%). ' + S.nowcast.note +
  ' <span class="src">metrics pulled from summary.json/backtest_metrics; nowcast ' +
  'characterisation stated in ' + S.nowcast.source + '</span>');
li.push('<b>The market\\'s own Waha forward beats the model.</b> Forward MAE $' +
  f2(fb.market_mae) + ' vs model $' + f2(fb.model_mae) + '; correlation +' +
  f3(fb.market_correlation) + ' vs +' + f3(fb.model_correlation) + '; R2 +' +
  f2(fb.market_r2) + ' vs +' + f2(fb.model_r2) + '. Plain persistence also wins at $' +
  f2(fb.persistence_mae) + '. ' + fb.note +
  ' <span class="src">STATED CONSTANTS, source: ' + fb.source + '</span>');
li.push('<b>Band coverage is ' + (100*bc.share).toFixed(0) + '%</b> &mdash; the published band ' +
  'contains the realised monthly average ' + bc.inside + ' times in ' + bc.n + '. ' +
  bc.note + ' Misses go both ways (' + bc.misses_above + ' above, ' + bc.misses_below +
  ' below), so no shift fixes it. An ~$' + f2(bc.width_for_80pc) +
  ' band would be needed for 80% coverage. ' +
  '<span class="src">STATED CONSTANTS, source: ' + bc.source + '</span>');
li.push('<b>The capacity anchor is stale and the boundary is uncertain by ' +
  H.capacity_anchor.additions.bcf_d + ' Bcf/d of unmodelled additions.</b> Anchor survey ' +
  H.capacity_anchor.anchor_survey_date + '; ' + H.capacity_anchor.note +
  ' Low-confidence additions inside the strip: ' +
  H.capacity_anchor.additions.pipelines.join('; ') + '. <span class="src">anchor from ' +
  H.capacity_anchor.source + '; additions summed from ' +
  H.capacity_anchor.additions.source + '</span>');
li.push('<b>The two models disagree, and section 3 shows by how much.</b> They are ' +
  'different objects: waha_netback is the dual of a disposal LP (a step function of ' +
  'how much gas must leave) and waha_price is a 20,000-path Monte Carlo. waha_price\\'s ' +
  'own verdict on itself: <i>' + (H.price.validated_reason||'').slice(0,320) +
  '...</i> <span class="src">pulled from waha_price summary.json/validated_reason</span>');
document.getElementById('honesty').innerHTML = li.map(x=>'<li>'+x+'</li>').join('');

/* ---------- controls ---------- */
const front = document.getElementById('front'), back = document.getElementById('back');
D.months.forEach((m,i) => {
  front.add(new Option(m, m, i===0, i===0));
  back.add(new Option(m, m, i===1, i===1));
});
['front','back','notional','model'].forEach(id =>
  document.getElementById(id).addEventListener('input', render));

const nbB = (m,s) => (D.netback_basis[m]||{})[s];
const prB = (m,s) => (D.price_basis[m]||{})[s];
const mkt = m => (D.market_basis[m]||{}).last;

function spreads(get, fm, bm) {
  const out = {};
  D.scenarios.forEach(s => {
    const a = get(fm,s), b = get(bm,s);
    out[s] = (a===undefined||b===undefined) ? null : a-b;
  });
  return out;
}

function render() {
  const fm = front.value, bm = back.value;
  const notional = Math.max(0, Number(document.getElementById('notional').value)||0);
  const which = document.getElementById('model').value;
  const get = which==='netback' ? nbB : prB;

  const nbS = spreads(nbB, fm, bm), prS = spreads(prB, fm, bm);
  const chosen = which==='netback' ? nbS : prS;
  const marketSpread = (mkt(fm)===undefined||mkt(bm)===undefined) ? null : mkt(fm)-mkt(bm);
  const base = chosen['base'];
  const edge = (base===null||marketSpread===null) ? null : base - marketSpread;

  const vals = Object.values(chosen).filter(v=>v!==null);
  const lo = vals.length?Math.min(...vals):null, hi = vals.length?Math.max(...vals):null;

  /* P&L convention: one calendar spread held at `notional` MMBtu/d across the
     front month's delivery days; the short back leg is assumed the same daily
     volume, so a $1 move in the SPREAD is worth notional x days(front). */
  const days = D.days[fm];
  const perDollar = notional * days;

  document.getElementById('cards').innerHTML = [
    ['Model spread (' + which + ')', '$'+f3(base), fm+' basis minus '+bm+' basis, base scenario'],
    ['Market forward spread', '$'+f3(marketSpread), 'newest BWAHM prints, as of '+((D.market_basis[fm]||{}).as_of||'--')],
    ['EDGE (model &minus; market)', '$'+f3(edge), 'the reason to put the trade on'],
    ['Nine-scenario envelope', '$'+f3(lo)+' to $'+f3(hi), 'width $'+f3(hi-lo)+' -- capacity uncertainty only'],
    ['P&L per $1 of spread', money(perDollar), notional.toLocaleString()+' MMBtu/d x '+days+' days'],
    ['P&L at the edge', money(edge===null?NaN:edge*perDollar), 'if the model is right and the market converges'],
  ].map(c => '<div class="card"><div class="k">'+c[0]+'</div><div class="v '+
      (c[0].indexOf('EDGE')===0?sgn(edge):'')+'">'+c[1]+'</div><div class="n">'+c[2]+
      '</div></div>').join('');

  document.getElementById('pnlnote').innerHTML =
    'P&amp;L convention: long ' + fm + ' / short ' + bm + ' on the Waha-Henry basis, ' +
    notional.toLocaleString() + ' MMBtu/d on each leg, front-month days (' + days +
    ') used for the per-$1 figure. No margin, carry, bid-offer or roll cost. ' +
    'A positive edge means the model thinks the front month is cheaper relative to ' +
    'the back month than the forward curve does. Both model legs come from the SAME ' +
    'nine published scenarios, so the envelope is not an error bar on the forecast ' +
    '&mdash; the backtest MAE is $' + f2(bt.mae) + ' per leg, several times this spread.';

  /* legs table */
  const mf = D.market_basis[fm]||{}, mbk = D.market_basis[bm]||{};
  document.getElementById('legs').innerHTML =
    '<tr><th class="l">Leg</th><th>netback basis</th><th>netback outright</th>' +
    '<th>waha_price basis</th><th>market basis</th><th>market as_of</th>' +
    '<th class="l">netback marginal route</th><th>must leave (Bcf/d)</th></tr>' +
    [[fm,'FRONT (long)'],[bm,'BACK (short)']].map(([m,lab]) =>
      '<tr><td class="l">'+lab+' '+m+'</td><td>'+f3(nbB(m,'base'))+'</td><td>'+
      f3((D.netback_outright[m]||{})['base'])+'</td><td>'+f3(prB(m,'base'))+'</td><td>'+
      f3(mkt(m))+'</td><td>'+(((D.market_basis[m]||{}).as_of)||'--')+
      (((D.market_basis[m]||{}).stale)?' <span class="src">(stale print)</span>':'')+
      '</td><td class="l">'+((D.marginal_route||{})[m]||'--')+'</td><td>'+
      f3(((D.must_leave[m]||{})['base']))+'</td></tr>').join('') +
    '<tr class="env"><td class="l">SPREAD (front &minus; back)</td><td>'+f3(nbS['base'])+
    '</td><td>--</td><td>'+f3(prS['base'])+'</td><td>'+f3(marketSpread)+
    '</td><td colspan="3" class="l">edge vs market: netback $'+
    f3(nbS['base']===null||marketSpread===null?NaN:nbS['base']-marketSpread)+
    ', waha_price $'+
    f3(prS['base']===null||marketSpread===null?NaN:prS['base']-marketSpread)+
    '</td></tr>';

  /* scenario table */
  let rows = '<tr><th class="l">Scenario</th><th>nb '+fm+'</th><th>nb '+bm+
    '</th><th>nb SPREAD</th><th>nb edge</th><th>price SPREAD</th><th>price edge</th></tr>';
  D.scenarios.forEach(s => {
    const ns = nbS[s], ps = prS[s];
    rows += '<tr><td class="l">'+s+(s==='base'?' <b>(headline)</b>':'')+'</td><td>'+
      f3(nbB(fm,s))+'</td><td>'+f3(nbB(bm,s))+'</td><td>'+f3(ns)+'</td><td class="'+
      sgn(marketSpread===null?NaN:ns-marketSpread)+'">'+
      f3(ns===null||marketSpread===null?NaN:ns-marketSpread)+'</td><td>'+f3(ps)+
      '</td><td>'+f3(ps===null||marketSpread===null?NaN:ps-marketSpread)+'</td></tr>';
  });
  const pv = Object.values(prS).filter(v=>v!==null);
  rows += '<tr class="env"><td class="l">MIN / MAX envelope</td><td colspan="2">--</td>'+
    '<td>'+f3(lo)+' / '+f3(hi)+'</td><td>width $'+f3(hi-lo)+'</td><td>'+
    (pv.length?f3(Math.min(...pv))+' / '+f3(Math.max(...pv)):'--')+'</td><td>width $'+
    (pv.length?f3(Math.max(...pv)-Math.min(...pv)):'--')+'</td></tr>' +
    '<tr><td class="l" colspan="7"><span class="src">The envelope is the nine ' +
    'published scenarios only. It is a CAPACITY band: ' +
    (D.band_notes.the_band_it_could_have_is_a_capacity_band||'').slice(0,200) +
    '...</span></td></tr>';
  document.getElementById('scen').innerHTML = rows;

  /* bars: nb spread per scenario, shared scale with the market spread */
  const all = vals.concat(marketSpread===null?[]:[marketSpread]).concat([0]);
  const amax = Math.max(...all.map(Math.abs), 0.1), W=420, mid=W/2;
  let svg = '<svg width="'+(W+180)+'" height="'+(26*(D.scenarios.length+2)+10)+'">';
  const bar = (label,v,y,fill) => {
    if (v===null||isNaN(v)) return '';
    const w = Math.abs(v)/amax*(mid-10);
    return '<text x="0" y="'+(y+13)+'" font-size="11">'+label+'</text>' +
      '<rect x="'+(180+(v<0?mid-w:mid))+'" y="'+(y+3)+'" width="'+w+'" height="14" fill="'+fill+'"/>' +
      '<text x="'+(180+(v<0?mid-w-4:mid+w+4))+'" y="'+(y+14)+'" font-size="10" '+
      'text-anchor="'+(v<0?'end':'start')+'">'+f3(v)+'</text>';
  };
  D.scenarios.forEach((s,i) => { svg += bar(s, nbS[s], 26*i, '#36609a'); });
  svg += bar('MARKET forward', marketSpread, 26*D.scenarios.length, '#999');
  svg += '<line x1="'+(180+mid)+'" y1="0" x2="'+(180+mid)+'" y2="'+
    (26*(D.scenarios.length+1))+'" stroke="#333"/>';
  svg += '</svg><div class="src">Spread in $/MMBtu, zero at the centre line. ' +
    'Blue: waha_netback by scenario. Grey: the market forward for the same pair.</div>';
  document.getElementById('bars').innerHTML = svg;

  /* strip table */
  let st = '<tr><th class="l">Delivery month</th><th>netback basis</th>' +
    '<th>netback 9-scenario low</th><th>high</th><th>waha_price basis</th>' +
    '<th>market basis</th><th>netback &minus; market</th><th>days</th>' +
    '<th class="l">marginal route</th></tr>';
  D.months.forEach(m => {
    const v = D.scenarios.map(s=>nbB(m,s)).filter(x=>x!==undefined);
    st += '<tr><td class="l">'+m+'</td><td>'+f3(nbB(m,'base'))+'</td><td>'+
      f3(Math.min(...v))+'</td><td>'+f3(Math.max(...v))+'</td><td>'+f3(prB(m,'base'))+
      '</td><td>'+f3(mkt(m))+'</td><td class="'+sgn(nbB(m,'base')-mkt(m))+'">'+
      f3(nbB(m,'base')-mkt(m))+'</td><td>'+D.days[m]+'</td><td class="l">'+
      ((D.marginal_route||{})[m]||'--')+'</td></tr>';
  });
  document.getElementById('strip').innerHTML = st;
}

/* limits, verbatim from the published summaries */
document.getElementById('limits').innerHTML =
  '<p><b>waha_netback, <code>validated_reason</code>:</b> ' + H.netback.validated_reason +
  '</p><p><b>waha_price, <code>validated_reason</code>:</b> ' +
  H.price.validated_reason + '</p>' +
  '<p><b>waha_price band coverage:</b> ' +
  (H.price.coverage===null||H.price.coverage===undefined?'--':(100*H.price.coverage).toFixed(1)+'%') +
  ' over ' + H.price.coverage_months + ' months, and it is IN SAMPLE (' +
  H.price.coverage_in_sample + ') &mdash; the months the model was fitted on.</p>' +
  '<p><b>waha_netback published limits (verbatim, summary.json/limits):</b></p><ol>' +
  H.netback.limits.map(x=>'<li>'+x+'</li>').join('') + '</ol>' +
  '<p><b>Why the band is what it is (summary.json/band_diagnosis):</b></p><ul>' +
  Object.entries(D.band_notes).map(([k,v])=>'<li><code>'+k+'</code>: '+v+'</li>').join('') +
  '</ul>';

render();
</script>
</body>
</html>
"""


def build() -> Path:
    payload = json.dumps(collect(), separators=(",", ":"))
    # Nothing may close the host <script> tag early.
    payload = payload.replace("</", "<\\/")
    html = TEMPLATE.replace("__PAYLOAD__", payload)
    OUT.write_text(html, encoding="utf-8")
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"wrote {path} ({path.stat().st_size:,} bytes)")
