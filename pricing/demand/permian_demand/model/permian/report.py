"""Builds output/permian_report.html: a self-contained, interactive (Plotly) forecast + regression report."""
import datetime as dt
import numpy as np, pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import statsmodels.api as sm
from statsmodels.stats.stattools import durbin_watson
from scipy import stats
from . import config as C, history, model
from .sources import weather

SURF, INK, INK2, MUTED, GRID, BASE = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
COL = {"Residential": "#2a78d6", "Commercial": "#eb6834", "Industrial": "#1baf7a", "Field Use": "#eda100"}
BLUES = ["#9ec5f4", "#3987e5", "#184f95"]
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"
CONFIG = {"displaylogo": False, "responsive": True, "modeBarButtonsToRemove": ["lasso2d", "select2d"]}

def _rgba(hex_, a):
    h = hex_.lstrip("#"); return f"rgba({int(h[0:2],16)},{int(h[2:4],16)},{int(h[4:6],16)},{a})"

def _style(fig, h=460, **kw):
    kw.setdefault("legend", dict(orientation="h", y=-.14, x=0))
    kw.setdefault("margin", dict(l=60, r=24, t=56, b=48))
    fig.update_layout(height=h, paper_bgcolor=SURF, plot_bgcolor=SURF, font=dict(family=FONT, color=INK2, size=13),
                      hoverlabel=dict(bgcolor="#ffffff", font=dict(color=INK, family=FONT), bordercolor=BASE),
                      title=dict(font=dict(size=15, color=INK), x=0, xanchor="left"), **kw)
    fig.update_xaxes(gridcolor=GRID, linecolor=BASE, zeroline=False, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor=GRID, linecolor="rgba(0,0,0,0)", zeroline=False, tickfont=dict(color=MUTED))
    return fig

def _menu(labels, n_traces_per, extra=None, x=1, y=1.16):
    """Dropdown that shows only the traces of the chosen entry. n_traces_per: trace count per entry."""
    total = sum(n_traces_per); btns = []; start = 0
    for i, lab in enumerate(labels):
        vis = [False] * total
        for j in range(start, start + n_traces_per[i]): vis[j] = True
        args = [{"visible": vis}] + ([extra[i]] if extra else [])
        btns.append(dict(label=lab, method="update", args=args)); start += n_traces_per[i]
    return dict(buttons=btns, direction="down", x=x, xanchor="right", y=y, yanchor="top", bgcolor="#fff", bordercolor=BASE, font=dict(color=INK))

def _X(idx, hdd, t0, mu):
    """Simple diagnostic design matrix: month-of-year dummies + HDD anomaly vs weather normal + linear trend."""
    dummies = (idx.month.to_numpy()[:, None] == np.arange(1, 13)[None, :]).astype(float)
    anom = hdd.reindex(idx).to_numpy() - mu.reindex(idx.month).to_numpy()
    return np.column_stack([dummies, anom, (idx.year - t0.year) + (idx.month - t0.month) / 12])

FIT_MONTHS = 60   # window for the diagnostic regression shown in the report

def combined(hist, comp):
    return sum(hist[(comp, s)] for s in history.STATES if (comp, s) in hist).dropna()

def regress(hist, m_hdd, comp):
    y = combined(hist, comp).iloc[-FIT_MONTHS:]
    y = y[m_hdd.reindex(y.index).notna()]
    mu = weather.normals(m_hdd, y.index)[0]
    X = _X(y.index, m_hdd, y.index[0], mu)
    r = sm.OLS(y.to_numpy(), X).fit()
    sst = float(((y - y.mean()) ** 2).sum()); k = X.shape[1]; r2 = 1 - r.ssr / sst; b = r.params[12]
    return dict(y=y, resid=pd.Series(r.resid, index=y.index), anom=pd.Series(X[:, 12], index=y.index),
                partial=pd.Series(r.resid + b * X[:, 12], index=y.index), b=b, se=r.bse[12], t=r.tvalues[12], p=r.pvalues[12],
                trend=r.params[13], trend_p=r.pvalues[13], r2=r2, adj=1 - (1 - r2) * (len(y) - 1) / (len(y) - k),
                sigma=float(np.sqrt(r.ssr / (len(y) - k))), dw=durbin_watson(r.resid), n=len(y))

# ---- interactive figures -----------------------------------------------------------------------
def fig_forecast(hist, F):
    fig = go.Figure(); n = []
    for comp in C.COMPONENTS:
        h = combined(hist, comp); f = F[comp]; c = COL[comp]
        fig.add_trace(go.Scatter(x=f.index, y=f["high"], line=dict(width=0), hoverinfo="skip", showlegend=False, name="high"))
        fig.add_trace(go.Scatter(x=f.index, y=f["low"], fill="tonexty", fillcolor=_rgba(c, .22), line=dict(width=0), hoverinfo="skip", name="range (weather + model noise)"))
        fig.add_trace(go.Scatter(x=h.index, y=h, name="History", line=dict(color=c, width=2.4), hovertemplate="%{x|%b %Y}<br><b>%{y:.4f}</b> Bcf/d<extra>history</extra>"))
        fig.add_trace(go.Scatter(x=f.index, y=f["base"], name="Base forecast", line=dict(color=c, width=2.4, dash="dash"), marker=dict(size=9, color=SURF, line=dict(color=c, width=2.4)),
                                 mode="lines+markers", customdata=np.c_[f["low"], f["high"]],
                                 hovertemplate="%{x|%b %Y}<br><b>%{y:.4f}</b> Bcf/d base<br>range %{customdata[0]:.4f} – %{customdata[1]:.4f}<extra>forecast</extra>"))
        n.append(4)
    for i, tr in enumerate(fig.data): tr.visible = i < 4
    _style(fig, 520, hovermode="x unified", yaxis_title="Bcf/d", title_text="Permian demand: history and 6-month forecast",
           updatemenus=[_menu(C.COMPONENTS, n)], margin=dict(l=60, r=24, t=80, b=48))
    last = max(F["Residential"].index)
    fig.update_xaxes(rangeslider=dict(visible=True, thickness=.06), rangeselector=dict(buttons=[
        dict(count=1, label="1y", step="year", stepmode="backward"), dict(count=3, label="3y", step="year", stepmode="backward"), dict(step="all", label="All")]),
        range=[last - pd.DateOffset(years=3), last + pd.Timedelta(days=20)])
    return fig

def fig_mix(F):
    fig = go.Figure(); x = F["Residential"].index
    for c in C.COMPONENTS:
        fig.add_trace(go.Bar(x=x, y=F[c]["base"], name=c, marker=dict(color=COL[c], line=dict(color=SURF, width=1.5)),
                             hovertemplate="%{x|%b %Y}<br>" + c + ": <b>%{y:.3f}</b> Bcf/d<extra></extra>"))
    fig.update_layout(barmode="stack", updatemenus=[dict(buttons=[dict(label="All components", method="update", args=[{"visible": [True] * 4}]),
        dict(label="Excluding field use", method="update", args=[{"visible": [True, True, True, False]}])], x=1, xanchor="right", y=1.16, bgcolor="#fff", bordercolor=BASE)])
    _style(fig, 440, hovermode="x unified", yaxis_title="Bcf/d (base case)", title_text="Demand mix by month", margin=dict(l=60, r=24, t=80, b=48))
    return fig

def fig_regression(regs):
    fig = go.Figure(); n = []; notes = []
    for comp in C.COMPONENTS:
        r = regs[comp]; c = COL[comp]; k = 1000
        xs = np.linspace(r["anom"].min(), r["anom"].max(), 20); icpt = (r["partial"] - r["b"] * r["anom"]).mean() * k
        fig.add_trace(go.Scatter(x=r["anom"], y=r["partial"] * k, mode="markers", name=comp, marker=dict(size=10, color=c, opacity=.85, line=dict(color=SURF, width=1.5)),
                                 customdata=r["anom"].index.strftime("%b %Y"), hovertemplate="%{customdata}<br>weather anomaly <b>%{x:+.1f}</b> HDD/day<br>demand effect <b>%{y:+.1f}</b> MMcf/d<extra></extra>"))
        fig.add_trace(go.Scatter(x=xs, y=r["b"] * xs * k + icpt, mode="lines", name="OLS fit", line=dict(color=INK, width=2), hoverinfo="skip"))
        n.append(2)
        notes.append(dict(text=f"<b>{r['b']*k:+.2f}</b> MMcf/d per HDD/day · t = {r['t']:.1f} · p = {r['p']:.3g} · R² (full model) = {r['r2']:.2f}",
                          x=0, y=1.08, xref="paper", yref="paper", showarrow=False, xanchor="left", font=dict(color=INK2, size=13)))
    for i, tr in enumerate(fig.data): tr.visible = i < 2
    fig.update_layout(annotations=[notes[0]], updatemenus=[_menu(C.COMPONENTS, n, extra=[{"annotations": [a]} for a in notes], y=1.2)])
    _style(fig, 480, xaxis_title="Heating degree days per day vs. normal (colder →)", yaxis_title="MMcf/d, seasonal pattern & trend removed",
           title_text="How weather moves demand (partial regression)", margin=dict(l=60, r=24, t=100, b=60))
    return fig

def fig_heat(hist):
    opts = {"Res + Com": (combined(hist, "Residential") + combined(hist, "Commercial")).dropna()}
    for c in C.COMPONENTS: opts[c] = combined(hist, c)
    fig = go.Figure(); n = []; first = True
    for nm, s in opts.items():
        s = s * 1000; s = s[s.index >= s.index.max() - pd.DateOffset(years=7)]
        t = s.groupby([s.index.year, s.index.month]).mean().unstack().reindex(columns=range(1, 13))
        t = t[t.notna().sum(axis=1) >= 6]
        fig.add_trace(go.Heatmap(z=t.to_numpy(), x=[dt.date(2000, m, 1).strftime("%b") for m in range(1, 13)], y=[str(i) for i in t.index],
                                 colorscale=[[0, "#cde2fb"], [.5, "#3987e5"], [1, "#0d366b"]], xgap=2, ygap=2, visible=first,
                                 text=np.round(t.to_numpy(), 0), texttemplate="%{text:.0f}", hovertemplate="%{y} %{x}<br><b>%{z:.1f}</b> MMcf/d<extra></extra>",
                                 colorbar=dict(title="MMcf/d", thickness=12)))
        n.append(1); first = False
    fig.update_layout(updatemenus=[_menu(list(opts), n)])
    _style(fig, 400, title_text="Seasonality: demand by month and year (MMcf/d)", yaxis=dict(autorange="reversed", type="category"), margin=dict(l=60, r=24, t=80, b=40))
    return fig

def fig_weather(m_hdd, idx, F):
    mu, sd = weather.normals(m_hdd, idx)
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Midland heating degree days per day", "Residential + commercial by weather scenario (MMcf/d)"), horizontal_spacing=.1)
    mo = list(range(1, 13)); names = [dt.date(2000, m, 1).strftime("%b") for m in mo]
    fig.add_trace(go.Scatter(x=names, y=(mu + sd).to_numpy(), line=dict(width=0), hoverinfo="skip", showlegend=False), 1, 1)
    fig.add_trace(go.Scatter(x=names, y=(mu - sd).clip(lower=0).to_numpy(), fill="tonexty", fillcolor=_rgba(BLUES[1], .22), line=dict(width=0), name="normal ±1σ", hoverinfo="skip"), 1, 1)
    fig.add_trace(go.Scatter(x=names, y=mu.to_numpy(), name=f"{C.NORMAL_YEARS}-yr normal", line=dict(color=BLUES[2], width=3), hovertemplate="%{x}<br>normal <b>%{y:.1f}</b> HDD/day<extra></extra>"), 1, 1)
    yr = dt.date.today().year
    for y_, col in ((yr - 1, COL["Commercial"]), (yr - 2, MUTED)):
        h = m_hdd[m_hdd.index.year == y_]
        if len(h): fig.add_trace(go.Scatter(x=[names[m - 1] for m in h.index.month], y=h.to_numpy(), name=str(y_), line=dict(color=col, width=2), hovertemplate=f"{y_} " + "%{x}<br><b>%{y:.1f}</b> HDD/day<extra></extra>"), 1, 1)
    x = [d.strftime("%b %y") for d in idx]
    for k, nm, col in (("warm", "warm winter (10th pct)", BLUES[0]), ("base", "base", BLUES[1]), ("cold", "cold winter (90th pct)", BLUES[2])):
        v = (F["Residential"][k] + F["Commercial"][k]) * 1000
        fig.add_trace(go.Bar(x=x, y=v, name=nm, marker=dict(color=col, line=dict(color=SURF, width=1)), hovertemplate="%{x}<br>" + nm + ": <b>%{y:.1f}</b> MMcf/d<extra></extra>"), 1, 2)
    _style(fig, 440, barmode="group", legend=dict(orientation="h", y=-.16, x=0))
    for a in fig.layout.annotations: a.update(font=dict(size=13, color=INK))
    return fig

def fig_diag(regs):
    fig = make_subplots(rows=2, cols=1, subplot_titles=("Residuals over time (MMcf/d)", "Normal Q–Q plot"), vertical_spacing=.16); n = []; notes = []
    for comp in C.COMPONENTS:
        r = regs[comp]; c = COL[comp]; e = r["resid"] * 1000
        (osm, osr), (sl, ic, _) = stats.probplot(e.to_numpy(), dist="norm")
        fig.add_trace(go.Bar(x=e.index, y=e, marker_color=c, name="Residual", hovertemplate="%{x|%b %Y}<br><b>%{y:+.2f}</b> MMcf/d<extra></extra>"), 1, 1)
        fig.add_trace(go.Scatter(x=osm, y=osr, mode="markers", marker=dict(size=9, color=c, line=dict(color=SURF, width=1)), name="Q–Q", hovertemplate="theoretical %{x:.2f}<br>sample %{y:.2f}<extra></extra>"), 2, 1)
        fig.add_trace(go.Scatter(x=[osm[0], osm[-1]], y=[sl * osm[0] + ic, sl * osm[-1] + ic], mode="lines", line=dict(color=INK, width=1.5), hoverinfo="skip", name="Normal"), 2, 1)
        n.append(3)
        notes.append(f"{comp}: Durbin–Watson {r['dw']:.2f} (≈2 means no autocorrelation) · residual σ {r['sigma']*1000:.1f} MMcf/d")
    for i, tr in enumerate(fig.data): tr.visible = i < 3
    _style(fig, 620, showlegend=False, margin=dict(l=60, r=24, t=110, b=48), updatemenus=[_menu(C.COMPONENTS, n, extra=[{"title.text": t} for t in notes], y=1.17)],
           title_text=notes[0])
    for a in fig.layout.annotations: a.update(font=dict(size=13, color=INK))
    return fig

def fig_backtest(bt):
    h = bt[bt.holdout]
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Error on 12 unseen forecast dates (MAE ÷ average demand)", "Error by months ahead (solid new model, dashed naive)"), horizontal_spacing=.1, column_widths=[.55, .45])
    def nmae(x, col): return np.abs(x[col] - x.actual).sum() / x.actual.sum() * 100
    for col, nm, c in (("naive", "Seasonal-naive baseline", MUTED), ("v1", "Old model (v1)", BLUES[0]), ("ens", "New model (ensemble)", BLUES[2])):
        y = [nmae(h[h.component == k], col) for k in C.COMPONENTS]; mae = [np.abs(h[h.component == k][col] - h[h.component == k].actual).mean() * 1000 for k in C.COMPONENTS]
        fig.add_trace(go.Bar(x=C.COMPONENTS, y=y, name=nm, marker=dict(color=c, line=dict(color=SURF, width=1)), text=[f"{v:.1f}%" for v in y], textposition="outside",
                             customdata=mae, hovertemplate="%{x}<br>" + nm + ": <b>%{y:.1f}%</b> (%{customdata:.1f} MMcf/d)<extra></extra>"), 1, 1)
    for comp in C.COMPONENTS:
        d = bt[bt.component == comp]
        g = d.groupby("horizon").apply(lambda x: pd.Series({"ens": nmae(x, "ens_all"), "naive": nmae(x, "naive")}), include_groups=False)
        fig.add_trace(go.Scatter(x=g.index, y=g["ens"], name=comp, legendgroup=comp, mode="lines+markers", line=dict(color=COL[comp], width=2.4),
                                 marker=dict(size=8, color=SURF, line=dict(color=COL[comp], width=2)), hovertemplate=comp + " new, %{x} mo ahead: <b>%{y:.1f}%</b><extra></extra>"), 1, 2)
        fig.add_trace(go.Scatter(x=g.index, y=g["naive"], name=comp + " naive", legendgroup=comp, showlegend=False, mode="lines", line=dict(color=COL[comp], width=1.6, dash="dash"),
                                 hovertemplate=comp + " naive, %{x} mo ahead: <b>%{y:.1f}%</b><extra></extra>"), 1, 2)
    _style(fig, 460, barmode="group", legend=dict(orientation="h", y=-.2, x=0)); fig.update_xaxes(title_text="Months ahead", row=1, col=2)
    for an in fig.layout.annotations: an.update(font=dict(size=13, color=INK))
    return fig

# ---- html -----------------------------------------------------------------------------------------
CSS = """
:root{--bg:#f4f3ef;--ink:#0b0b0b;--ink2:#52514e;--mute:#898781;--line:#e1e0d9}
@media (prefers-color-scheme:dark){:root{--bg:#0d0d0d;--line:#2c2c2a;--ink:#f0efec;--ink2:#c3c2b7}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding:40px 24px 80px}
header h1{font-size:30px;margin:0 0 6px;letter-spacing:-.02em}header p{margin:0;color:var(--ink2)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:28px 0 8px}
.kpi{background:#fcfcfb;color:#0b0b0b;border:1px solid var(--line);border-radius:14px;padding:16px 18px}
.kpi .v{font-size:30px;font-weight:650;letter-spacing:-.02em}.kpi .l{color:#52514e;font-size:13px}
h2{font-size:20px;margin:44px 0 4px;letter-spacing:-.01em}.sub{color:var(--ink2);margin:0 0 14px;max-width:820px}
.card{background:#fcfcfb;color:#0b0b0b;border:1px solid var(--line);border-radius:16px;padding:14px;margin:10px 0;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13.5px}th,td{padding:8px 10px;text-align:right;border-bottom:1px solid #e1e0d9}
th:first-child,td:first-child{text-align:left}th{color:#52514e;font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
td{font-variant-numeric:tabular-nums}tr.tot td{font-weight:650;border-top:2px solid #c3c2b7}
.sw{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:7px}
.note{color:#52514e;font-size:13px;margin:10px 4px 2px}.warn{border-left:4px solid #eda100;background:#fcfcfb;color:#0b0b0b;padding:12px 16px;border-radius:8px;margin:14px 0;font-size:13.5px}
.hint{color:var(--mute);font-size:13px}footer{color:var(--mute);font-size:12.5px;margin-top:48px}
"""

def _fmt_p(p): return "<0.001" if p < .001 else f"{p:.3f}"

def build(hist, m_hdd, idx, F, long, bt, abl, chosen, meta, score):
    regs = {c: regress(hist, m_hdd, c) for c in C.COMPONENTS}
    first = [True]
    def div(fig):
        d = fig.to_html(full_html=False, include_plotlyjs=True if first[0] else False, config=CONFIG); first[0] = False; return d
    sections = {
        "forecast": ("Six-month outlook", "Pick a component from the menu. Hover for values and the range, drag to zoom, or use the 1y / 3y / All buttons and the slider.", div(fig_forecast(hist, F))),
        "mix": ("What the total is made of", "Field use is most of Permian demand. Switch to 'Excluding field use' to see the weather-sensitive and industrial pieces.", div(fig_mix(F))),
        "reg": ("The regression: how weather moves demand", "Each dot is a month, after removing seasonal pattern and trend. The line is the fitted heating-degree-day coefficient. Use the menu to switch component.", div(fig_regression(regs))),
        "heat": ("Seasonality", "Winter peaks and shoulder-month troughs repeat every year. Menu switches component.", div(fig_heat(hist))),
        "wx": ("Weather assumptions and scenarios", "Left: the weather normal used for the forecast against the last two years. Right: residential + commercial demand in a warm, normal or cold winter. Click legend entries to hide series.", div(fig_weather(m_hdd, idx, F))),
        "diag": ("Model diagnostics", "Residuals should look like noise; Q–Q points should sit on the line. Industrial and field use show serial correlation (Durbin–Watson near 1), so their standard errors are optimistic.", div(fig_diag(regs))),
    }
    sections["bt"] = ("Backtest: how accurate is it, honestly?", "Each forecast date is replayed using only data available then. The left chart uses the 12 most recent dates, which were never used to choose the model's settings. Lower is better.", div(fig_backtest(bt)))

    tot = long[long.component == "Total"].set_index("month")
    rc = F["Residential"]["base"] + F["Commercial"]["base"]
    kpi = [(f"{tot['base'].mean():.2f}", "Bcf/d", "average base-case demand, next 6 months"),
           (f"{tot['base'].max():.2f}", "Bcf/d", f"peak month · {tot['base'].idxmax():%b %Y}"),
           (f"{rc.max()*1000:.0f}", "MMcf/d", f"peak residential + commercial · {rc.idxmax():%b %Y}"),
           (f"{F['Field Use']['base'].mean() / tot['base'].mean() * 100:.0f}%", "", "share of demand from field use")]
    h = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Permian Demand Forecast</title><style>", CSS,
         "</style></head><body><div class='wrap'><header><h1>Permian Basin gas demand outlook</h1>",
         f"<p>Residential · Commercial · Industrial · Field use &nbsp;|&nbsp; daily average, Bcf/d &nbsp;|&nbsp; {idx[0]:%b %Y} – {idx[-1]:%b %Y} &nbsp;|&nbsp; built {dt.date.today():%d %b %Y}</p></header><div class='kpis'>"]
    for v, u, l in kpi: h.append(f"<div class='kpi'><div class='v'>{v} <span style='font-size:15px;font-weight:500;color:#52514e'>{u}</span></div><div class='l'>{l}</div></div>")
    h.append("</div><div class='warn'><b>Read with care.</b> Field use is built from measured gas production (Texas: Railroad Commission; New Mexico: OCD Eddy + Lea) times a lease-fuel rate measured in Texas, plus a plant-fuel rate taken from EIA's statewide ratio. "
             "The Permian shares for residential, commercial and industrial demand, and the fuel rates applied to New Mexico, are still estimates (see <code>permian/config.py</code>). "
             "The 80% bands come from past forecast errors, widened so they cover about 75-80% of outcomes on the most recent unseen test dates.</div>"
             ""
             "<p class='hint'>Charts are interactive: hover for values, drag to zoom, double-click to reset, click legend entries to hide series.</p>")
    h.append("<h2>Forecast table</h2><p class='sub'>Base case with an 80% range taken from the model's past forecast errors, Bcf/d.</p><div class='card'><table><tr><th>Month</th>")
    for c in C.COMPONENTS: h.append(f"<th><span class='sw' style='background:{COL[c]}'></span>{c}</th>")
    h.append("<th>Total</th><th>Total low (10%)</th><th>Total high (90%)</th></tr>")
    for m in idx:
        h.append(f"<tr><td>{m:%b %Y}</td>" + "".join(f"<td>{F[c]['base'][m]:.3f}</td>" for c in C.COMPONENTS) + f"<td><b>{tot['base'][m]:.3f}</b></td><td>{tot['low'][m]:.3f}</td><td>{tot['high'][m]:.3f}</td></tr>")
    h.append("<tr class='tot'><td>6-mo avg</td>" + "".join(f"<td>{F[c]['base'].mean():.3f}</td>" for c in C.COMPONENTS) + f"<td>{tot['base'].mean():.3f}</td><td>{tot['low'].mean():.3f}</td><td>{tot['high'].mean():.3f}</td></tr></table></div>")
    for key, (title, sub, d) in sections.items():
        h.append(f"<h2>{title}</h2><p class='sub'>{sub}</p><div class='card'>{d}</div>")
        if key == "bt":
            nm = {"naive": "Same as last year", "v1": "Old model (v1)", "reg": "Regression only", "ets": "Exp. smoothing", "ens": "New ensemble"}
            h.append("<div class='card'><table><tr><th>MAE, MMcf/d (12 unseen dates)</th>" + "".join(f"<th>{v}</th>" for v in nm.values()) + "<th>New vs old</th><th>80% band hit rate</th><th>Ensemble weights (reg / smooth / naive)</th></tr>")
            for c in C.COMPONENTS:
                r = score.loc[c]; w_ = meta[c]["weights"]
                best = min(nm, key=lambda k: r[k])
                h.append(f"<tr><td><span class='sw' style='background:{COL[c]}'></span>{c}</td>" + "".join(f"<td{' style=\"font-weight:700\"' if k == best else ''}>{r[k]:.1f}</td>" for k in nm)
                         + f"<td>{r['improve_vs_v1_pct']:+.0f}%</td><td>{r['coverage_80_holdout']:.0f}%</td><td>{w_[0]:.2f} / {w_[1]:.2f} / {w_[2]:.2f}</td></tr>")
            h.append("</table><p class='note'>Bold = best on the unseen dates. 'New vs old' is the error reduction of the ensemble against the earlier model. A band that works should hit about 80%; these hit less, so real misses are bigger than the bands suggest. "
                     "Only 12 overlapping dates were available, so differences of a few percent are noise. Weights shown are the ones used for the live forecast (set from all backtest dates).</p></div>")
            h.append("<h2>How the settings were chosen</h2><p class='sub'>Each idea was tried in turn on the earlier backtest dates and kept only if it cut error by at least 5%. Most were dropped, which is the right outcome with this little data.</p>")
            for c in C.COMPONENTS:
                t = abl[c]
                rows = "".join(f"<tr><td>{r.step}</td><td>{r.mae_before*1000:.2f}</td><td>{r.mae_after*1000:.2f}</td><td>{r.decision}</td></tr>" for r in t.itertuples())
                h.append(f"<details class='card'><summary><b><span class='sw' style='background:{COL[c]}'></span>{c}</b> &nbsp;<span class='hint'>{model.label(chosen[c])}</span></summary><table><tr><th>Step</th><th>MAE before</th><th>MAE after</th><th>Decision</th></tr>{rows}</table></details>")
        if key == "reg":
            h.append("<div class='card'><table><tr><th>Component</th><th>HDD coeff<br>(MMcf/d per HDD/day)</th><th>Std err</th><th>t</th><th>p</th><th>Trend<br>(MMcf/d per year)</th><th>Trend p</th><th>R²</th><th>Adj R²</th><th>Resid σ<br>(MMcf/d)</th><th>Durbin–Watson</th><th>n</th></tr>")
            for c in C.COMPONENTS:
                r = regs[c]
                h.append(f"<tr><td><span class='sw' style='background:{COL[c]}'></span>{c}</td><td>{r['b']*1000:+.2f}</td><td>{r['se']*1000:.2f}</td><td>{r['t']:.1f}</td><td>{_fmt_p(r['p'])}</td>"
                         f"<td>{r['trend']*1000:+.1f}</td><td>{_fmt_p(r['trend_p'])}</td><td>{r['r2']:.3f}</td><td>{r['adj']:.3f}</td><td>{r['sigma']*1000:.1f}</td><td>{r['dw']:.2f}</td><td>{r['n']}</td></tr>")
            h.append(f"</table><p class='note'>Per component: demand = month-of-year effect + β·(HDD/day − normal) + γ·years + ε, OLS on the last {FIT_MONTHS} months of the Permian-scaled series (TX + NM combined). "
                     "R² is centered and, for field use, mostly reflects the trend. Standard errors are conventional OLS.</p></div>")
    h.append("<footer>Sources: EIA monthly state deliveries and production (TX, NM) and annual plant fuel; Texas Railroad Commission production and gas disposition (lease fuel, Permian counties); NM Oil Conservation Division county production (Eddy, Lea); Open-Meteo daily temperature and apparent temperature for Midland. "
             "Method: regression with seasonality, weather and trend, blended with exponential smoothing and a seasonal-naive forecast; weather scenarios replay past weather years.</footer></div></body></html>")
    out = C.OUTPUT / "permian_report.html"
    out.write_text("".join(h), encoding="utf-8")
    return out, regs
