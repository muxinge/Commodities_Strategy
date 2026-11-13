"""Visual, plain-language HTML page for the backtest + Monte Carlo results."""
import numpy as np, pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from plotly.offline import get_plotlyjs
from . import config as C, montecarlo as mc

BM = "Benchmark (repeat recent years)"
COMP = {"Residential": "#2a78d6", "Commercial": "#eb6834", "Industrial": "#1baf7a", "Field Use": "#eda100", "Total": "#6250d6"}
MODEL, BENCH, INK = "#2a78d6", "#a8a79d", "#8a8982"
PLAIN = {"Residential": "Homes", "Commercial": "Shops, offices, schools", "Industrial": "Factories and processing",
         "Field Use": "Gas used in the oil and gas fields themselves"}
LV = {0.5: "50%", 0.8: "80%", 0.9: "90%"}

CSS = """
:root{--bg:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--line:#e1e0d9;--card:#fff;--good:#1baf7a;--ok:#eda100;--bad:#d64545;--mod:#2a78d6}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--ink:#f3f2ee;--ink2:#b5b3aa;--line:#33322f;--card:#1d1d1b}}
*{box-sizing:border-box}body{font:16px/1.5 system-ui,Segoe UI,sans-serif;max-width:1000px;margin:0 auto;padding:28px 16px 60px;color:var(--ink);background:var(--bg)}
h1{font-size:26px;margin:0 0 6px}h2{font-size:20px;margin:42px 0 4px}.sub{color:var(--ink2);margin:0 0 10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
.big{font-size:17px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:12px}
.grade{display:inline-block;font-weight:700;border-radius:8px;padding:2px 10px;color:#fff;font-size:15px}
.A{background:var(--good)}.B{background:var(--mod)}.C{background:var(--ok)}.D{background:var(--bad)}
.lab{font-size:13px;color:var(--ink2)}.read{font-size:14px;color:var(--ink2);margin:2px 0 0}.read b{color:var(--ink)}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:7px 9px;border-bottom:1px solid var(--line);text-align:right}th:first-child,td:first-child{text-align:left}th{color:var(--ink2);font-weight:600}
.warn{background:rgba(237,161,0,.12);border-left:4px solid var(--ok);padding:10px 16px;border-radius:6px}
dt{font-weight:600;margin-top:10px}dd{margin:2px 0 0;color:var(--ink2)}
"""


def _style(fig, h=380, **kw):
    kw.setdefault("margin", dict(l=55, r=20, t=40, b=45)); kw.setdefault("legend", dict(orientation="h", y=-0.2, x=0))
    fig.update_layout(height=h, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(family="system-ui,Segoe UI,sans-serif", size=13, color=INK), hoverlabel=dict(font_size=13), **kw)
    fig.update_xaxes(gridcolor="rgba(128,128,128,.2)", zeroline=False, linecolor="rgba(128,128,128,.4)")
    fig.update_yaxes(gridcolor="rgba(128,128,128,.2)", zeroline=False)
    return fig


_first = [True]
def _div(fig):
    cfg = {"displaylogo": False, "responsive": True, "modeBarButtonsToRemove": ["lasso2d", "select2d"]}
    return fig.to_html(full_html=False, include_plotlyjs=False, config=cfg)


def _grade(skill, mape):
    if skill >= 30 and mape <= 5: return "A", "Strong"
    if skill >= 10: return "B", "Good"
    if skill >= -10: return "C", "No better than the benchmark"
    return "D", "Worse than the benchmark"


def _tbl(df, fmt="{:.1f}"):
    h = "<table><tr><th></th>" + "".join(f"<th>{c}</th>" for c in df.columns) + "</tr>"
    for i, r in df.iterrows():
        h += f"<tr><td>{i}</td>" + "".join(f"<td>{fmt.format(v) if isinstance(v, (int, float, np.floating)) and not pd.isna(v) else ('' if pd.isna(v) else v)}</td>" for v in r) + "</tr>"
    return h + "</table>"


# ---- figures ------------------------------------------------------------------------------------
def fig_scoreboard(bt):
    h = bt[bt.holdout]; names = C.COMPONENTS + ["Total"]; m, b = [], []
    for c in names:
        if c == "Total":
            t = h.groupby(["origin", "horizon"])[["actual", "ens", "naive"]].sum(); a, e, n = t.actual, t.ens, t.naive
        else:
            g = h[h.component == c]; a, e, n = g.actual, g.ens, g.naive
        m.append((np.abs(e - a) / a).mean() * 100); b.append((np.abs(n - a) / a).mean() * 100)
    fig = go.Figure()
    fig.add_bar(y=names, x=b, orientation="h", name="Benchmark: repeat recent years", marker_color=BENCH, text=[f"{v:.1f}%" for v in b], textposition="outside",
                hovertemplate="%{y}<br>benchmark misses by <b>%{x:.1f}%</b><extra></extra>")
    fig.add_bar(y=names, x=m, orientation="h", name="Our model", marker_color=MODEL, text=[f"{v:.1f}%" for v in m], textposition="outside",
                hovertemplate="%{y}<br>model misses by <b>%{x:.1f}%</b><extra></extra>")
    _style(fig, 400, barmode="group", xaxis_title="Typical miss, % of actual demand (shorter is better)", yaxis=dict(autorange="reversed"),
           title=dict(text="How far off are the forecasts?", x=0))
    fig.update_xaxes(range=[0, max(b + m) * 1.2]); fig.update_traces(cliponaxis=False)
    return fig, dict(zip(names, m)), dict(zip(names, b))


def fig_bootstrap(skill):
    names = list(skill); fig = go.Figure(); notes = {}
    for i, c in enumerate(names):
        s = skill[c] * 100; lo, md, hi = np.percentile(s, [10, 50, 90]); p = (s > 0).mean() * 100; notes[c] = (md, p)
        fig.add_trace(go.Scatter(x=[lo, hi], y=[c, c], mode="lines", line=dict(color=COMP[c], width=7), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=[md], y=[c], mode="markers", marker=dict(size=14, color=COMP[c], line=dict(color="#fff", width=2)), showlegend=False,
                                 hovertemplate=f"{c}<br>typical gain vs benchmark <b>{md:+.0f}%</b><br>80% of the 5,000 reshuffles fall between {lo:+.0f}% and {hi:+.0f}%<br>model wins in <b>{p:.0f}%</b> of reshuffles<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=INK, width=2, dash="dash"))
    fig.add_annotation(x=0, y=1.08, yref="paper", text="no gain", showarrow=False, font=dict(color=INK))
    _style(fig, 340, xaxis_title="Model's gain over the benchmark, % (right of the dashed line = model wins)", yaxis=dict(autorange="reversed"),
           title=dict(text="Is the model really better, or just lucky? (5,000 reshuffles of the test dates)", x=0))
    return fig, notes


def fig_fan(sim, scales):
    """Forecast vs actual for horizon 1/3/6, with Monte Carlo bands. Dropdown picks component and how far ahead."""
    fig = go.Figure(); combos = []
    for c in C.COMPONENTS:
        for hz in (1, 3, 6):
            g = sim[(sim.component == c) & (sim.horizon == hz)].sort_values("target")
            lo9, hi9 = mc.band(g, scales[c], 0.9); lo5, hi5 = mc.band(g, scales[c], 0.5)
            k = 1000; x = g.target; col = COMP[c]; first = not combos
            def rgba(a): h = col.lstrip("#"); return f"rgba({int(h[0:2],16)},{int(h[2:4],16)},{int(h[4:6],16)},{a})"
            fig.add_trace(go.Scatter(x=x, y=hi9 * k, line=dict(width=0), hoverinfo="skip", showlegend=False, visible=first))
            fig.add_trace(go.Scatter(x=x, y=lo9 * k, fill="tonexty", fillcolor=rgba(.15), line=dict(width=0), name="90% range", hoverinfo="skip", visible=first))
            fig.add_trace(go.Scatter(x=x, y=hi5 * k, line=dict(width=0), hoverinfo="skip", showlegend=False, visible=first))
            fig.add_trace(go.Scatter(x=x, y=lo5 * k, fill="tonexty", fillcolor=rgba(.3), line=dict(width=0), name="50% range", hoverinfo="skip", visible=first))
            fig.add_trace(go.Scatter(x=x, y=g.ens * k, name="Forecast", line=dict(color=col, width=2.5, dash="dash"), visible=first,
                                     hovertemplate="%{x|%b %Y}<br>forecast <b>%{y:,.0f}</b> MMcf/d<extra></extra>"))
            fig.add_trace(go.Scatter(x=x, y=g.actual * k, name="What actually happened", mode="lines+markers", line=dict(color="#9a988f", width=2.5),
                                     marker=dict(size=8, color=np.where(g.holdout, "#9a988f", "rgba(0,0,0,0)"), line=dict(color="#9a988f", width=1.5)), visible=first,
                                     hovertemplate="%{x|%b %Y}<br>actual <b>%{y:,.0f}</b> MMcf/d<extra></extra>"))
            combos.append(f"{c}: forecast made {hz} month{'s' if hz > 1 else ''} ahead")
    n = 6; btn = []
    for i, lab in enumerate(combos):
        vis = [False] * len(fig.data)
        for j in range(i * n, i * n + n): vis[j] = True
        btn.append(dict(label=lab, method="update", args=[{"visible": vis}]))
    _style(fig, 430, yaxis_title="MMcf/d", title=dict(text="Forecast vs. reality, with Monte Carlo ranges", x=0, y=0.98, yanchor="top"), margin=dict(l=65, r=20, t=120, b=50),
           updatemenus=[dict(buttons=btn, x=0, xanchor="left", y=1.1, yanchor="top", bgcolor="rgba(255,255,255,.9)", font=dict(color="#0b0b0b"))])
    return fig


def fig_reliability(rel):
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Raw simulation", "After calibration"), shared_yaxes=True)
    for j, key in enumerate(("raw", "calibrated"), 1):
        fig.add_trace(go.Scatter(x=[40, 95], y=[40, 95], mode="lines", line=dict(color=INK, dash="dash", width=1.5), name="perfect", showlegend=(j == 1), hoverinfo="skip"), 1, j)
        for c in C.COMPONENTS:
            g = rel[rel.component == c]
            fig.add_trace(go.Scatter(x=g.level * 100, y=g[key] * 100, mode="lines+markers", name=c, legendgroup=c, showlegend=(j == 1),
                                     line=dict(color=COMP[c], width=2.5), marker=dict(size=9),
                                     hovertemplate=f"{c}<br>range meant to hold %{{x:.0f}}% of outcomes<br>actually held <b>%{{y:.0f}}%</b><extra></extra>"), 1, j)
    _style(fig, 380, title=dict(text="Do the ranges hold as often as they claim? (on 12 unseen dates)", x=0), margin=dict(l=55, r=20, t=80, b=60))
    fig.update_xaxes(title_text="Range was meant to hold this % of outcomes", range=[40, 95], tickvals=[50, 80, 90]); fig.update_yaxes(title_text="Actually held, %", range=[0, 100], col=1)
    return fig


def fig_pit(sim, scales):
    fig = make_subplots(rows=2, cols=2, subplot_titles=C.COMPONENTS, vertical_spacing=0.18)
    for k, c in enumerate(C.COMPONENTS):
        g = sim[sim.component == c]; u = mc.pit(g, scales[c]); cnt, _ = np.histogram(u, bins=np.linspace(0, 1, 11)); r, cc = k // 2 + 1, k % 2 + 1
        fig.add_bar(x=[f"{i*10}-{i*10+10}%" for i in range(10)], y=cnt / len(u) * 100, marker_color=COMP[c], showlegend=False,
                    hovertemplate="Real outcome fell in the %{x} slice of the forecast<br><b>%{y:.0f}%</b> of the time<extra></extra>", row=r, col=cc)
        fig.add_hline(y=10, line=dict(color=INK, dash="dash", width=1.2), row=r, col=cc)
    _style(fig, 520, title=dict(text="Where does reality land inside the forecast? (flat bars at the dashed 10% line = ideal)", x=0), margin=dict(l=55, r=20, t=90, b=40))
    fig.update_yaxes(title_text="% of outcomes", range=[0, 35]); fig.update_xaxes(tickangle=-60, tickfont=dict(size=10))
    return fig


def fig_horizon(hz):
    t = hz["MAPE % (all)"].unstack(); fig = go.Figure()
    for c in C.COMPONENTS:
        fig.add_trace(go.Scatter(x=[f"Month {i}" for i in t.columns], y=t.loc[c], name=c, mode="lines+markers", line=dict(color=COMP[c], width=2.5), marker=dict(size=9),
                                 hovertemplate=f"{c}<br>%{{x}} ahead: off by <b>%{{y:.1f}}%</b><extra></extra>"))
    _style(fig, 340, yaxis_title="Typical miss, %", title=dict(text="Does accuracy fade the further ahead we look?", x=0))
    return fig


def fig_season(sea):
    t = sea["MAPE %"].unstack().reindex(C.COMPONENTS); fig = go.Figure(go.Heatmap(
        z=t.to_numpy(), x=list(t.columns), y=list(t.index), colorscale=[[0, "#dbe9fb"], [.5, "#5c9be6"], [1, "#0d366b"]], xgap=3, ygap=3,
        text=np.round(t.to_numpy(), 1), texttemplate="%{text}%", hovertemplate="%{y}, %{x}<br>off by <b>%{z:.1f}%</b><extra></extra>", colorbar=dict(title="% miss", thickness=12)))
    _style(fig, 300, yaxis=dict(autorange="reversed"), title=dict(text="Which seasons are hardest? (darker = bigger miss)", x=0), margin=dict(l=100, r=20, t=50, b=40))
    return fig


def fig_sens(sens):
    s = sens["vs current %"]; fig = go.Figure(go.Bar(y=s.index, x=s.values, orientation="h", marker_color=np.where(s.values >= 0, "#1baf7a", "#eb6834"),
                                                      text=[f"{v:+.1f}%" for v in s.values], textposition="outside", hovertemplate="%{y}<br>total demand changes <b>%{x:+.1f}%</b><extra></extra>"))
    _style(fig, 340, xaxis_title="Change in total Permian demand, %", yaxis=dict(autorange="reversed"), title=dict(text="If an assumption is wrong, how much does the total move?", x=0), margin=dict(l=250, r=40, t=50, b=45))
    fig.update_xaxes(range=[-max(abs(s)) * 1.5, max(abs(s)) * 1.5]); fig.update_traces(cliponaxis=False)
    return fig


# ---- page ---------------------------------------------------------------------------------------
def build_page(head, hz, sea, bt, meta, stress, sens, gaps, sim, scales, rel, skill):
    sc, m, b = fig_scoreboard(bt)
    bs, notes = fig_bootstrap(skill)
    t_avg = bt[bt.holdout].groupby(["origin", "horizon"]).actual.sum().mean()
    p_tot = notes["Total"][1]

    cards = ""
    for c in C.COMPONENTS:
        r = head.loc[c]; g, word = _grade(r["Skill vs naive %"], r["ENSEMBLE (live) MAPE %"])
        cards += (f"<div class=card><div style='display:flex;justify-content:space-between;align-items:center'><b style='color:{COMP[c]}'>{c}</b><span class='grade {g}'>{g}</span></div>"
                  f"<div class=lab>{PLAIN[c]}<br>about {r['Avg demand MMcf/d']:,.0f} MMcf/d</div>"
                  f"<p style='margin:8px 0 2px'><b>{word}.</b></p><div class=lab>Typically off by <b>{r['ENSEMBLE (live) MAPE %']:.1f}%</b> (benchmark: {r[BM + ' MAPE %']:.1f}%). "
                  f"Model wins in <b>{notes[c][1]:.0f}%</b> of reshuffles.</div></div>")

    gp = gaps.rename(columns={"Last_obs": "Latest data", "Months_stale": "Months old", "History_months": "Months of history"}).set_index("Series")
    hold_cov = rel[rel.level == 0.8].set_index("component")
    cov_txt = ", ".join(f"{c} {hold_cov.loc[c,'calibrated']*100:.0f}%" for c in C.COMPONENTS)

    return f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Permian Model Accuracy</title>
<style>{CSS}</style><script>{get_plotlyjs()}</script>
<h1>How accurate is the Permian demand forecast?</h1>
<p class=sub>A test of the model's 6-month-ahead forecasts for Residential, Commercial, Industrial and Field Use gas demand, plus a Monte Carlo stress test of how much to trust them.</p>

<div class="card big"><b>The short version:</b> total Permian demand (about {t_avg:.2f} Bcf/d) is typically forecast to within <b>{m['Total']:.1f}%</b>, versus <b>{b['Total']:.1f}%</b> for simply repeating recent years.
The model beat that benchmark in <b>{p_tot:.0f}%</b> of 5,000 reshuffled test sets. Field Use and Industrial (98% of demand) are forecast well; Residential and Commercial are not better than the benchmark, but they are tiny.</div>

<h2>How the test works</h2>
<p class=sub>We stood at 12 past dates the model never saw during tuning. At each, it forecast the next 6 months using only data available then, and we compared with what really happened.
<b>The benchmark</b> is the simplest sensible forecast: for any month, use the average of that same month over the last 3 years (recent years count more) &mdash; no weather, no model.
If we can't beat it, the model adds nothing.</p>

<h2>1. Scorecard</h2>
<div class=grid>{cards}</div>
<div class=card>{_div(sc)}<p class=read><b>Reading it:</b> blue is our model, gray is the benchmark; shorter is better. Grades: A strong, B good, C no better than the benchmark, D worse.</p></div>

<h2>2. Is the model really better, or lucky? (Monte Carlo)</h2>
<div class=card>{_div(bs)}<p class=read><b>Reading it:</b> with only 12 test dates, luck matters. We reshuffled the test dates (drawing 12 at random, with repeats) 5,000 times and re-scored each.
Each dot is the typical gain over the benchmark; the bar spans the middle 80% of outcomes. Bars fully to the right of the dashed line mean the model wins even when the test dates are unlucky; bars crossing the line mean it is a toss-up.</p></div>

<h2>3. Forecast vs. reality, with Monte Carlo ranges</h2>
<div class=card>{_div(fig_fan(sim, scales))}<p class=read><b>Reading it:</b> use the dropdown to pick a component and how far ahead the forecast was made. The dashed line is the forecast, the gray line is what happened (filled dots = the 12 unseen test dates, hollow = earlier dates).
Shaded bands show where we expected reality to land, from 4,500 simulated futures per forecast (past weather years replayed through the model, plus random model noise). The gray line staying inside the shading = the forecast was reasonable.</p></div>

<h2>4. Can we trust the ranges?</h2>
<div class=card>{_div(fig_reliability(rel))}<p class=read><b>Reading it:</b> a "90% range" should contain reality 90% of the time. Lines on the dashed diagonal mean the ranges are honest; lines below it mean they are too narrow (overconfident).
The raw simulation is overconfident because it only knows about weather and noise, not the model's own mistakes. We then rescaled each component's ranges using the earlier dates only and tested on the 12 unseen ones: the 80% range held {cov_txt} of the time (80% is the goal). Where that falls short, the recent months were harder to forecast than the earlier ones, so treat the ranges as somewhat optimistic.</p></div>

<div class=card>{_div(fig_pit(sim, scales))}<p class=read><b>Reading it:</b> each bar is a 10% slice of the forecast distribution, from "low end" (left) to "high end" (right). If the forecast is fair, reality lands in each slice about 10% of the time (dashed line).
Piles on the left or right mean the model leans too high or too low; a tall middle means ranges are too wide; tall ends mean too narrow. Uses all backtest dates.</p></div>

<h2>5. When is it hardest?</h2>
<div class=grid style='grid-template-columns:1fr 1fr'><div class=card>{_div(fig_horizon(hz))}</div><div class=card>{_div(fig_season(sea))}</div></div>
<p class=read><b>Reading it:</b> left, flat lines mean looking 6 months ahead is no harder than 1 month. Right, Residential and Commercial are worst in winter and spring/fall, when weather swings matter most.</p>

<h2>6. What the test cannot see</h2>
<div class=warn><ol>
<li><b>Guessed shares.</b> Residential, Commercial and Industrial are state totals times an estimated Permian share. The test uses the same scaled numbers as "actual," so a wrong share is invisible here (chart below).</li>
<li><b>Borrowed fuel rates.</b> New Mexico fuel use uses Texas rates. The gas volumes are measured.</li>
<li><b>No drilling or price information.</b> A sudden slowdown or a new gas plant would not be anticipated.</li>
<li><b>Small sample.</b> Only 12 unseen dates, so small differences are noise (chart 2 shows how much).</li>
<li><b>Stale inputs.</b> EIA New Mexico Residential and Industrial end in Dec-2025.</li></ol></div>
<div class=card>{_div(fig_sens(sens))}<p class=read><b>Reading it:</b> bars show how much total demand would move if that one assumption were 50% too low or too high.</p></div>
<div class=card><b>New Mexico data 8 months staler</b> (typical % miss of the regression)<br>{_tbl(stress)}</div>
<div class=card><b>How fresh is the data?</b>{_tbl(gp, "{}")}</div>

<h2>Glossary</h2>
<dl>
<dt>Bcf/d, MMcf/d</dt><dd>Billion / million cubic feet of gas per day. 1 Bcf/d = 1,000 MMcf/d.</dd>
<dt>Off by X% (typical miss)</dt><dd>Average size of the miss as a percent of the real number, ignoring whether it was too high or low.</dd>
<dt>Benchmark</dt><dd>The "repeat what usually happens this time of year" forecast.</dd>
<dt>Unseen dates (holdout)</dt><dd>The 12 most recent test dates, not used when choosing the model's settings, so they give an honest score.</dd>
<dt>Monte Carlo</dt><dd>Running many random "what if" versions (different weather years, random noise) to see the spread of possible outcomes instead of a single number.</dd>
<dt>Field Use</dt><dd>Gas burned or lost in producing and processing oil and gas (lease and plant fuel); about 80% of demand here.</dd>
</dl>
<p class=lab>Raw numbers: output/permian_backtest.xlsx</p>"""
