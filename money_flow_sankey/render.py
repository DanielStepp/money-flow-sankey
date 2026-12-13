"""Render a Summary as one self-contained HTML file (works offline)."""
from __future__ import annotations

import html
from datetime import datetime

from .report import HUB, SAVINGS_NODE, Summary

COL_IN = "#2e7d5b"
COL_OUT = "#c0504d"
COL_SPAR = "#2f6fb5"
COL_HUB = "#555555"
COL_REST = "#9a9a9a"


# Site mode: shared plotly.min.js next to the pages + a navigation bar.
PLOTLY_JS: bool | str = True  # True = embed, "directory" = <script src="plotly.min.js">
NAV: list[tuple[str, str]] = []  # (label, href)
ACTIVE: str = ""


def eur(v: float) -> str:
    return f"{v:,.0f} €"


def _node_color(nid: str) -> str:
    if nid == HUB:
        return COL_HUB
    if nid.startswith("in:") or nid.startswith("withdrawal:"):
        return COL_IN
    if nid == SAVINGS_NODE or nid.startswith("save:"):
        return COL_SPAR
    if nid in ("remainder", "unplanned"):
        return COL_REST
    if nid == "gap":
        return "#d98c1f"
    return COL_OUT


def _rgba(hex_: str, a: float) -> str:
    h = hex_.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"


def sankey_html(a: Summary, flows=None, labels=None, div_id: str = "sankey", js: bool = True) -> str:
    import plotly.graph_objects as go

    flows = a.flows if flows is None else flows
    labels = a.labels if labels is None else labels
    ids = list(labels)
    idx = {n: i for i, n in enumerate(ids)}
    fig = go.Figure(go.Sankey(
        arrangement="snap",
        valueformat=",.0f",
        valuesuffix=" €",
        node=dict(
            label=[labels[n] for n in ids],
            color=[_node_color(n) for n in ids],
            pad=14, thickness=16, line=dict(width=0),
        ),
        link=dict(
            source=[idx[f.source] for f in flows],
            target=[idx[f.target] for f in flows],
            value=[round(f.value, 2) for f in flows],
            color=[_rgba(_node_color(f.source if f.target == HUB else f.target), 0.35) for f in flows],
        ),
    ))
    height = max(520, 26 * len(ids))
    fig.update_layout(font=dict(size=13, color="#222"), height=height, margin=dict(l=10, r=10, t=10, b=10),
                      separators=".,", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig.to_html(full_html=False, include_plotlyjs=PLOTLY_JS if js else False, div_id=div_id, config={"displaylogo": False})


def _shell(title: str, body: str) -> str:
    """Common page frame: CSS variables, light/dark toggle, Plotly re-theming."""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<script>
 // theme: saved choice, else system setting (runs before paint, no flash)
 (function(){{var t=localStorage.getItem("fs-theme")||(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");
 document.documentElement.dataset.theme=t;}})();
</script>
<style>
 :root{{--bg:#f6f6f4;--card:#fff;--fg:#222;--muted:#777;--line:#eee;--th:#fafafa;--k:#666;--shadow:rgba(0,0,0,.06);--good:#2e7d5b;--bad:#c0504d}}
 [data-theme=dark]{{--bg:#16181c;--card:#1f2228;--fg:#e6e6e6;--muted:#9aa0a6;--line:#2c3038;--th:#262a31;--k:#a0a6ad;--shadow:rgba(0,0,0,.4);--good:#4caf82;--bad:#e06b67}}
 body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:var(--bg);color:var(--fg)}}
 #theme{{position:fixed;top:14px;right:16px;border:1px solid var(--line);background:var(--card);color:var(--fg);
   border-radius:8px;padding:6px 10px;cursor:pointer;font-size:13px;z-index:10}}
 main{{max-width:1300px;margin:0 auto;padding:24px}}
 h1{{margin:0 0 4px;font-size:24px}} h2{{font-size:18px;margin:32px 0 10px}}
 .muted{{color:var(--muted)}} .kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:18px 0}}
 .kpi,.card,.box{{background:var(--card);border-radius:10px;padding:12px 14px;box-shadow:0 1px 2px var(--shadow)}}
 .k{{font-size:12px;color:var(--k)}} .v{{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums}}
 table{{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}}
 th,td{{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line)}} th{{background:var(--th)}}
 td.n,th.n{{text-align:right}} .good{{color:var(--good)}} .bad{{color:var(--bad)}}
 .bar{{height:8px;border-radius:4px;background:var(--line);overflow:hidden;min-width:120px}} .bar i{{display:block;height:100%}}
 .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:10px}}
 .card h4{{margin:0 0 6px}} .card ol{{margin:0;padding-left:18px;font-size:13px}}
 .card li span{{display:inline-block;max-width:70%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:bottom}}
 .card li b{{float:right;font-weight:500}}
 .seg{{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden;margin:6px 0 10px}}
 .seg button{{border:0;background:var(--card);color:var(--fg);padding:6px 16px;cursor:pointer;font-size:14px}}
 .seg button.on{{background:#2f6fb5;color:#fff}}
 .view[hidden]{{display:none}}
 .stack{{display:grid;gap:10px;margin-bottom:8px}} .warn{{border-left:4px solid var(--bad)}} .box h4{{margin:0 0 6px}} .box ul{{margin:0;padding-left:18px;font-size:14px;line-height:1.6}}
 nav.site{{position:sticky;top:0;z-index:9;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 24px;
   display:flex;gap:6px;flex-wrap:wrap;align-items:center}}
 nav.site b{{margin-right:10px}}
 nav.site a{{color:var(--fg);text-decoration:none;padding:5px 10px;border-radius:7px;font-size:14px;border:1px solid transparent}}
 nav.site a:hover{{border-color:var(--line)}} nav.site a.on{{background:#2f6fb5;color:#fff}}
 nav.site + main #theme{{}}
</style></head><body><button id="theme" type="button" aria-label="Toggle light/dark"></button>{_nav()}<main>
{body}
</main>
<script>
 (function(){{
  var btn=document.getElementById("theme");
  function apply(t){{
   document.documentElement.dataset.theme=t;
   btn.textContent=t==="dark"?"☀️ Light":"🌙 Dark";
   var fg=t==="dark"?"#e6e6e6":"#222", grid=t==="dark"?"#2c3038":"#e5e5e5";
   if(!window.Plotly) return;
   document.querySelectorAll(".js-plotly-plot").forEach(function(el){{
    if(!el.data) return;
    if(el.data[0].type==="sankey"){{
     var a=t==="dark"?"0.6":"0.35";
     var cols=el.data[0].link.color.map(function(c){{return c.replace(/,[0-9.]+\\)$/,","+a+")");}});
     Plotly.restyle(el,{{"link.color":[cols]}});
    }}
    Plotly.relayout(el,{{"font.color":fg,"xaxis.gridcolor":grid,"yaxis.gridcolor":grid}});
   }});
  }}
  btn.onclick=function(){{var t=document.documentElement.dataset.theme==="dark"?"light":"dark";
   localStorage.setItem("fs-theme",t);apply(t);}};
  apply(document.documentElement.dataset.theme);
 }})();
</script>
</body></html>"""


def _nav() -> str:
    if not NAV:
        return ""
    links = "".join(f'<a href="{html.escape(h)}"{" class=on" if h == ACTIVE else ""}>{html.escape(l)}</a>'
                    for l, h in NAV)
    return f'<nav class="site"><b>💶 Money flow</b>{links}</nav>'


def _kpis(kpis) -> str:
    return "".join(
        f'<div class="kpi"><div class="k">{html.escape(k)}</div><div class="v" style="color:{c}">{v}</div></div>'
        for k, v, c in kpis)


def budget_html(a: Summary, budget: dict) -> str:
    """Budget vs actual (per month). budget = {savings_target, buffer, categories: {name: €}}."""
    from .report import monthly_value, categories
    if not budget:
        return ""
    actual = {k: monthly_value(a, v) for k, v in categories(a).items()}
    plan = budget.get("categories", {})
    rows = ""
    for cat in sorted(set(plan) | set(actual), key=lambda k: -max(plan.get(k, 0), actual.get(k, 0))):
        s_, i_ = plan.get(cat), actual.get(cat, 0.0)
        if s_ is None:
            rows += (f"<tr><td>{html.escape(cat)}</td><td class='n muted'>–</td><td class='n'>{eur(i_)}</td>"
                     f"<td class='n muted'>no budget</td><td></td></tr>")
            continue
        diff = s_ - i_
        pct = min(i_ / s_, 1.5) if s_ else 1.5
        col = "var(--good)" if i_ <= s_ else "var(--bad)"
        rows += (f"<tr><td>{html.escape(cat)}</td><td class='n'>{eur(s_)}</td><td class='n'>{eur(i_)}</td>"
                 f"<td class='n {'good' if diff >= 0 else 'bad'}'>{'+' if diff >= 0 else '−'}{eur(abs(diff))}</td>"
                 f"<td><div class='bar'><i style='width:{pct / 1.5 * 100:.0f}%;background:{col}'></i></div></td></tr>")
    sav_actual = monthly_value(a, a.savings)
    sav_target = budget.get("savings_target")
    exp_budget = sum(plan.values())
    kp = [("Expense budget / actual", f"{eur(exp_budget)} / {eur(monthly_value(a, a.expenses))}", COL_OUT)]
    if sav_target:
        kp.append(("Savings target / actual (invested)", f"{eur(sav_target)} / {eur(sav_actual)}", COL_SPAR))
    return f"""<h2>Budget (per month)</h2>
<div class="kpis">{_kpis(kp)}</div>
<div class="box"><table><tr><th>Category</th><th class="n">Budget</th><th class="n">Actual Ø</th><th class="n">Left</th><th>Used</th></tr>{rows}</table></div>
<p class="muted">Budgets come from <code>[budget]</code> in <code>config.toml</code>. Bars: green = within budget, red = over (scale up to 150 %).</p>"""


def page(a: Summary, title: str = "Money flow", budget: dict | None = None, contracts=None) -> str:
    period = f"{a.start:%Y-%m-%d} – {a.end:%Y-%m-%d} ({a.months} months)"
    mode = "monthly average" if a.divisor > 1 else "total over the period"
    kpis = [
        ("Income", eur(a.income), COL_IN),
        ("Expenses", eur(a.expenses), COL_OUT),
        ("Saved (transfers)", eur(a.savings), COL_SPAR),
        ("Savings rate", f"{a.savings_rate:.0%}", COL_SPAR),
        ("Left on accounts", eur(a.remainder), COL_REST),
        ("Savings rate incl. leftover", f"{a.savings_rate_incl_remainder:.0%}", COL_SPAR),
    ]
    if a.bonus:
        kpis += [
            ("Plannable net (excl. bonus)", eur(a.plannable), COL_IN),
            ("thereof bonus", eur(a.bonus), COL_IN),
            ("Savings rate excl. bonus", f"{a.savings_rate_excl_bonus:.0%}", COL_SPAR),
        ]
    if a.bonus_earned is not None or a.bonus_earned_info:
        v = eur(a.bonus_earned) if a.bonus_earned is not None else "open"
        kpis.append((f"Bonus for this fiscal year ({a.bonus_earned_info})", v, COL_IN))
    if contracts:
        k_, v_, c_ = fixed_costs_kpi(contracts)
        kpis.append((k_, f'<a href="contracts.html" style="color:inherit">{v_}</a>', c_))

    rows = "".join(
        f"<tr><td>{r['month']}</td><td class='n'>{eur(r['income'])}</td><td class='n'>{eur(r['expenses'])}</td>"
        f"<td class='n'>{eur(r['savings'])}</td><td class='n'>{eur(r['remainder'])}</td><td class='n'>{r['savings_rate']:.0%}</td></tr>"
        for r in a.monthly)

    top_html = ""
    cats = sorted(a.top_counterparties.items(), key=lambda x: -sum(v for _, v in x[1]))
    for cat, lst in cats:
        items = "".join(f"<li><span>{html.escape(g)}</span><b>{eur(v)}</b></li>" for g, v in lst)
        top_html += f'<div class="card"><h4>{html.escape(cat)}</h4><ol>{items}</ol></div>'

    pr = "".join(
        f"<tr><td>{k.t.booking_date:%Y-%m-%d}</td><td class='n'>{eur(k.t.amount)}</td><td>{html.escape(k.t.counterparty)}</td>"
        f"<td>{html.escape(k.t.purpose[:80])}</td><td>{html.escape(k.category)}</td>"
        f"<td>{html.escape(k.hint or k.reason)}</td></tr>"
        for k in a.review[:300])
    pr_more = f"<p class='muted'>… and {len(a.review) - 300} more (see the CSV).</p>" if len(a.review) > 300 else ""

    actual_view = f"""<div class="kpis">{_kpis(kpis)}</div>
<div class="box">{sankey_html(a)}</div>"""
    if budget and budget.get("categories"):
        from .report import plan
        sf, sl, si = plan(a, budget)
        unplanned_lbl = "Unplanned" if si["unplanned"] >= 0 else "Gap (paid from balance)"
        skpis = [("Net (plan)", eur(si["net"]), COL_IN), ("Expense budget", eur(si["expenses"]), COL_OUT),
                 ("Savings target", eur(si["savings"]), COL_SPAR), ("≈ per week", eur(si["savings"] * 12 / 52), COL_SPAR),
                 ("Savings rate (plan)", f"{si['savings'] / si['net']:.0%}" if si["net"] else "–", COL_SPAR),
                 ("Buffer", eur(si["buffer"]), COL_REST)]
        if abs(si["unplanned"]) >= 1:
            skpis.append((unplanned_lbl, eur(abs(si["unplanned"])), COL_REST))
        if si["savings_plans"]:
            skpis.append(("Savings plans", f"{eur(si['savings_plans'])} ({eur(si['savings_plans'] * 12 / 52)}/week)", COL_SPAR))
        unit_note = "" if a.divisor > 1 else " <b>Note:</b> actual shows totals over the period here, the plan is per month."
        views = f"""<div class="seg" role="tablist"><button type="button" data-view="actual" class="on">Actual</button><button type="button" data-view="plan">Plan</button></div>
<div class="view" id="view-actual">{actual_view}</div>
<div class="view" id="view-plan" hidden><div class="kpis">{_kpis(skpis)}</div>
<div class="box">{sankey_html(a, sf, sl, div_id="sankey-plan", js=False)}</div>
<p class="muted">Plan = your monthly plan from <code>[budget]</code> in config.toml (net income without bonus, budgets, savings target, buffer).{unit_note}</p></div>
<script>
 document.querySelectorAll(".seg button").forEach(function(b){{b.onclick=function(){{
  document.querySelectorAll(".seg button").forEach(function(x){{x.classList.toggle("on",x===b);}});
  ["actual","plan"].forEach(function(v){{document.getElementById("view-"+v).hidden=(v!==b.dataset.view);}});
  var el=document.getElementById(b.dataset.view==="actual"?"sankey":"sankey-plan");
  if(window.Plotly&&el) Plotly.Plots.resize(el);
 }};}});
</script>"""
    else:
        views = actual_view
    body = f"""<h1>{html.escape(title)}</h1>
<div class="muted">{period} · {mode} · generated {datetime.now():%Y-%m-%d %H:%M}</div>
{views}
<p class="muted">Green = money coming in, red = expenses, blue = saving (transfers to savings/brokerage accounts).
“Left on accounts” = income − expenses − saved, i.e. what stayed on the spending accounts (negative = paid from reserves).
“Savings rate excl. bonus” = what you save from the regular salary if the bonus is saved completely (for planning).</p>
{budget_html(a, budget or {})}
<h2>Months</h2>
<div class="box"><table><tr><th>Month</th><th class="n">Income</th><th class="n">Expenses</th><th class="n">Saved</th><th class="n">Left</th><th class="n">Savings rate</th></tr>{rows}</table></div>
<h2>Top payees per category</h2>
<div class="grid">{top_html}</div>
<h2 id="review">Please review ({len(a.review)})</h2>
<p class="muted">Uncategorized bookings, unclear transfers and possible double counts. Fix them with rules in config.toml.</p>
<div class="box"><table><tr><th>Date</th><th class="n">Amount</th><th>Counterparty</th><th>Purpose</th><th>Category</th><th>Hint</th></tr>{pr}</table>{pr_more}</div>"""
    return _shell(title, body)


def comparison_page(years: list, title: str = "Fiscal years compared", budget: dict | None = None,
                    bonus_next_year: bool = False) -> str:
    """Fiscal years side by side: KPIs table + category trend chart + table (all per month)."""
    import plotly.graph_objects as go
    from .report import categories
    labels = [l for l, _ in years]
    kpi_rows = [
        ("Income", lambda a: eur(a.income)),
        ("Plannable net (excl. bonus)", lambda a: eur(a.plannable)),
        ("Bonus (paid, pro rata)", lambda a: eur(a.bonus)),
        ("Bonus earned in this fiscal year", lambda a: eur(a.bonus_earned) if a.bonus_earned is not None else "open"),
        ("Expenses", lambda a: eur(a.expenses)),
        ("Invested", lambda a: eur(a.savings)),
        ("Left on accounts", lambda a: eur(a.remainder)),
        ("Savings rate total", lambda a: f"{a.savings_rate_incl_remainder:.0%}"),
        ("Savings rate excl. bonus", lambda a: f"{a.savings_rate_excl_bonus:.0%}"),
    ]
    if not bonus_next_year:
        kpi_rows = [r for r in kpi_rows if not r[0].startswith("Bonus earned")]
    th = "".join(f"<th class='n'>{html.escape(l)}</th>" for l in labels)
    kt = "".join(f"<tr><td>{n}</td>" + "".join(f"<td class='n'>{f(a)}</td>" for _, a in years) + "</tr>"
                 for n, f in kpi_rows)

    per = [categories(a) for _, a in years]
    allk = sorted({k for d in per for k in d}, key=lambda k: -sum(d.get(k, 0) for d in per))
    plan = (budget or {}).get("categories", {})
    ct = ""
    for k in allk:
        vals = [d.get(k, 0.0) for d in per]
        trend = ""
        if len(vals) >= 2 and vals[-2]:
            ch = vals[-1] / vals[-2] - 1
            trend = f"<span class='{'bad' if ch > 0.1 else 'good' if ch < -0.1 else 'muted'}'>{ch:+.0%}</span>"
        b = f"<td class='n'>{eur(plan[k])}</td>" if k in plan else "<td class='n muted'>–</td>"
        ct += (f"<tr><td>{html.escape(k)}</td>" + "".join(f"<td class='n'>{eur(v)}</td>" for v in vals)
               + f"<td class='n'>{trend}</td>{b}</tr>")

    top = allk[:9]
    palette = ["#2f6fb5", "#c0504d", "#2e7d5b", "#d98c1f", "#7b5ea7", "#3a9aa6", "#a0522d", "#6b8e23", "#b05a8c"]
    fig = go.Figure([go.Bar(name=k, x=labels, y=[round(d.get(k, 0), 0) for d in per], marker_color=palette[i % 9])
                     for i, k in enumerate(top)])
    fig.update_layout(barmode="group", height=460, margin=dict(l=10, r=10, t=10, b=10), separators=".,",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font=dict(size=13, color="#222"),
                      yaxis=dict(ticksuffix=" €", gridcolor="#e5e5e5"), legend=dict(orientation="h", y=-0.15))
    chart = fig.to_html(full_html=False, include_plotlyjs=False, div_id="chart", config={"displaylogo": False})

    fig2 = go.Figure([
        go.Scatter(name="Plannable net", x=labels, y=[round(a.plannable) for _, a in years], mode="lines+markers", line=dict(color=COL_IN)),
        go.Scatter(name="Expenses", x=labels, y=[round(a.expenses) for _, a in years], mode="lines+markers", line=dict(color=COL_OUT)),
        go.Scatter(name="Invested + left over", x=labels, y=[round(a.savings + a.remainder) for _, a in years], mode="lines+markers", line=dict(color=COL_SPAR)),
    ])
    fig2.update_layout(height=360, margin=dict(l=10, r=10, t=10, b=10), separators=".,",
                       paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font=dict(size=13, color="#222"),
                       yaxis=dict(ticksuffix=" €", gridcolor="#e5e5e5"), legend=dict(orientation="h", y=-0.2))
    chart2 = fig2.to_html(full_html=False, include_plotlyjs=PLOTLY_JS, div_id="chart2", config={"displaylogo": False})

    body = f"""<h1>{html.escape(title)}</h1>
<div class="muted">all values are monthly averages · generated {datetime.now():%Y-%m-%d %H:%M}</div>
<h2>Overview</h2>
<div class="box"><table><tr><th></th>{th}</tr>{kt}</table></div>
<h2>Income, expenses, saving</h2>
<div class="box">{chart2}</div>
<h2>Largest expense categories</h2>
<div class="box">{chart}</div>
<h2>All categories</h2>
<div class="box"><table><tr><th>Category</th>{th}<th class="n">Trend</th><th class="n">Budget</th></tr>{ct}</table></div>
<p class="muted">Trend = last vs. previous fiscal year (red = more than 10 % more spent). The running fiscal year only counts up to the last complete month.</p>"""
    return _shell(title, body)


def eur2(v: float) -> str:
    return f"{v:,.2f} €"


def fixed_costs_kpi(vs) -> tuple[str, str, str]:
    return ("Fixed costs / month (contracts)", eur2(sum(v.per_month for v in vs)), COL_OUT)


DEADLINE_WARN_DAYS = 90


def contracts_page(vs, today, title: str = "Contracts & fixed costs") -> str:
    """Recurring payments found in the bookings, with price changes and cancellation deadlines."""
    month_total = sum(v.per_month for v in vs)
    raised = [v for v in vs if v.increased_since and (today - v.increased_since).days <= 365]
    extra_per_year = sum((v.amount - v.previous) * v.per_year / v.amount for v in raised if v.amount)
    deadlines = sorted((v for v in vs if v.cancel_by), key=lambda v: v.cancel_by)
    kpis = [fixed_costs_kpi(vs), ("Fixed costs / year", eur2(month_total * 12), COL_OUT), ("Contracts", str(len(vs)), COL_REST),
            ("Price increases (12 months)", f"{len(raised)} · +{eur2(extra_per_year)}/year" if raised else "none",
             COL_OUT if raised else COL_IN)]
    if deadlines:
        f = deadlines[0]
        kpis.append((f"Next cancellation deadline ({f.name})", f"{f.cancel_by:%Y-%m-%d}",
                     COL_OUT if f.days_to_deadline <= DEADLINE_WARN_DAYS else COL_REST))

    notices = ""
    soon = [v for v in deadlines if v.days_to_deadline <= DEADLINE_WARN_DAYS]
    if soon:
        li = "".join(f"<li><b>{html.escape(v.name)}</b>: cancel by <b>{v.cancel_by:%Y-%m-%d}</b> "
                     f"(in {v.days_to_deadline} days), term ends {v.term_end:%Y-%m-%d}</li>" for v in soon)
        notices += f'<div class="box warn"><h4>⏰ Deadlines in the next {DEADLINE_WARN_DAYS} days</h4><ul>{li}</ul></div>'
    if raised:
        li = "".join(f"<li><b>{html.escape(v.name)}</b>: {eur2(v.previous)} → {eur2(v.amount)} "
                     f"(+{(v.amount / v.previous - 1):.0%}) since {v.increased_since:%Y-%m-%d}</li>"
                     for v in sorted(raised, key=lambda v: v.increased_since, reverse=True))
        notices += f'<div class="box warn"><h4>📈 Got more expensive (last 12 months)</h4><ul>{li}</ul></div>'
    missing = [v for v in vs if v.missing]
    if missing:
        li = "".join(f"<li><b>{html.escape(v.name)}</b>: expected on {v.next_due:%Y-%m-%d}, not debited yet</li>"
                     for v in missing)
        notices += f'<div class="box"><h4>❔ Missing (cancelled or changed?)</h4><ul>{li}</ul></div>'

    top = max((v.per_month for v in vs), default=1) or 1
    rows = ""
    for v in vs:
        price = (f"<span class='bad'>↑ from {eur2(v.previous)} ({v.increased_since:%Y-%m})</span>" if v.increased_since
                 else (f"<span class='good'>↓ from {eur2(v.previous)}</span>" if v.previous else ""))
        if v.cancel_by:
            cls = "bad" if v.days_to_deadline <= DEADLINE_WARN_DAYS else ""
            deadline = f"<span class='{cls}'>by {v.cancel_by:%Y-%m-%d}</span> <span class='muted'>(ends {v.term_end:%Y-%m-%d})</span>"
        elif v.term_end:
            deadline = "<span class='muted'>minimum term over</span>"
        else:
            deadline = ""
        next_html = f"<span class='bad'>{v.next_due:%Y-%m-%d}?</span>" if v.missing else f"{v.next_due:%Y-%m-%d}"
        rows += (f"<tr><td><b>{html.escape(v.name)}</b></td><td>{html.escape(v.category)}</td><td>{v.interval}</td>"
                 f"<td class='n'>{eur2(v.amount)}</td><td class='n'>{eur2(v.per_month)}</td>"
                 f"<td><div class='bar'><i style='width:{v.per_month / top:.0%};background:{COL_OUT}'></i></div></td>"
                 f"<td>{v.last_paid:%Y-%m-%d}</td><td>{next_html}</td><td>{price}</td><td>{deadline}</td>"
                 f"<td class='muted'>{html.escape(v.note)}</td></tr>")

    body = f"""<h1>{html.escape(title)}</h1>
<div class="muted">Detected automatically from regular debits (monthly, quarterly, half-yearly, yearly) · as of {today:%Y-%m-%d}</div>
<div class="kpis">{_kpis(kpis)}</div>
<div class="stack">{notices}</div>
<h2>All contracts</h2>
<div class="box" style="overflow-x:auto"><table><tr><th>Contract</th><th>Category</th><th>Interval</th><th class="n">Amount</th>
<th class="n">per month</th><th></th><th>last</th><th>next</th><th>Price</th><th>Cancellation</th><th>Note</th></tr>{rows}</table></div>
<p class="muted">Deadlines, names and notes come from <code>[[contract]]</code> in config.toml, e.g.
<code>match = "isp"</code>, <code>name = "Home internet"</code>, <code>term_end = "2027-04-15"</code>,
<code>notice_months = 1</code>, <code>note = "…"</code>. Hide false positives with <code>ignore = true</code>.
The Telegram bot reports each price increase and each deadline (30 days ahead) once.</p>"""
    return _shell(title, body)
