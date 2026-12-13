"""Render an Auswertung as one self-contained HTML file (works offline)."""
from __future__ import annotations

import html
from datetime import datetime

from .report import HUB, SPAR_NODE, Auswertung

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
    s = f"{v:,.0f}".replace(",", ".")
    return f"{s} €"


def _node_color(nid: str) -> str:
    if nid == HUB:
        return COL_HUB
    if nid.startswith("in:") or nid.startswith("entnahme:"):
        return COL_IN
    if nid == SPAR_NODE or nid.startswith("spar:"):
        return COL_SPAR
    if nid in ("rest", "frei"):
        return COL_REST
    if nid == "luecke":
        return "#d98c1f"
    return COL_OUT


def _rgba(hex_: str, a: float) -> str:
    h = hex_.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"


def sankey_html(a: Auswertung, flows=None, labels=None, div_id: str = "sankey", js: bool = True) -> str:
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
                      separators=",.", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig.to_html(full_html=False, include_plotlyjs=PLOTLY_JS if js else False, div_id=div_id, config={"displaylogo": False})


def _shell(titel: str, body: str) -> str:
    """Common page frame: CSS variables, light/dark toggle, Plotly re-theming."""
    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(titel)}</title>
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
</style></head><body><button id="theme" type="button" aria-label="Hell/Dunkel umschalten"></button>{_nav()}<main>
{body}
</main>
<script>
 (function(){{
  var btn=document.getElementById("theme");
  function apply(t){{
   document.documentElement.dataset.theme=t;
   btn.textContent=t==="dark"?"☀️ Hell":"🌙 Dunkel";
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
    return f'<nav class="site"><b>💶 Geldfluss</b>{links}</nav>'


def _kpis(kpis) -> str:
    return "".join(
        f'<div class="kpi"><div class="k">{html.escape(k)}</div><div class="v" style="color:{c}">{v}</div></div>'
        for k, v, c in kpis)


def budget_html(a: Auswertung, budget: dict) -> str:
    """Budget vs actual (per month). budget = {sparziel, puffer, kategorien: {name: €}}."""
    from .report import je_monat, kategorien
    if not budget:
        return ""
    ist = {k: je_monat(a, v) for k, v in kategorien(a).items()}
    soll = budget.get("kategorien", {})
    rows = ""
    for kat in sorted(set(soll) | set(ist), key=lambda k: -max(soll.get(k, 0), ist.get(k, 0))):
        s_, i_ = soll.get(kat), ist.get(kat, 0.0)
        if s_ is None:
            rows += (f"<tr><td>{html.escape(kat)}</td><td class='n muted'>–</td><td class='n'>{eur(i_)}</td>"
                     f"<td class='n muted'>kein Budget</td><td></td></tr>")
            continue
        diff = s_ - i_
        pct = min(i_ / s_, 1.5) if s_ else 1.5
        col = "var(--good)" if i_ <= s_ else "var(--bad)"
        rows += (f"<tr><td>{html.escape(kat)}</td><td class='n'>{eur(s_)}</td><td class='n'>{eur(i_)}</td>"
                 f"<td class='n {'good' if diff >= 0 else 'bad'}'>{'+' if diff >= 0 else '−'}{eur(abs(diff))}</td>"
                 f"<td><div class='bar'><i style='width:{pct / 1.5 * 100:.0f}%;background:{col}'></i></div></td></tr>")
    sp_ist = je_monat(a, a.sparen)
    sp_soll = budget.get("sparziel")
    ausg_soll = sum(soll.values())
    kp = [("Ausgaben-Budget / Ist", f"{eur(ausg_soll)} / {eur(je_monat(a, a.ausgaben))}", COL_OUT)]
    if sp_soll:
        kp.append(("Sparziel / Ist (angelegt)", f"{eur(sp_soll)} / {eur(sp_ist)}", COL_SPAR))
    return f"""<h2>Budget (pro Monat)</h2>
<div class="kpis">{_kpis(kp)}</div>
<div class="box"><table><tr><th>Kategorie</th><th class="n">Budget</th><th class="n">Ist Ø</th><th class="n">übrig</th><th>Auslastung</th></tr>{rows}</table></div>
<p class="muted">Budgets in <code>config.toml</code> unter <code>[budget]</code>. Balken: grün = im Budget, rot = drüber (Skala bis 150 %).</p>"""


def page(a: Auswertung, titel: str = "Geldfluss", budget: dict | None = None, vertraege=None) -> str:
    zeitraum = f"{a.von:%d.%m.%Y} – {a.bis:%d.%m.%Y} ({a.monate} Monate)"
    modus = "Durchschnitt pro Monat" if a.teiler > 1 else "Summe über den Zeitraum"
    kpis = [
        ("Einnahmen", eur(a.einnahmen), COL_IN),
        ("Ausgaben", eur(a.ausgaben), COL_OUT),
        ("Gespart (Überweisungen)", eur(a.sparen), COL_SPAR),
        ("Sparquote", f"{a.sparquote:.0%}", COL_SPAR),
        ("Rest auf Konten", eur(a.rest), COL_REST),
        ("Sparquote inkl. Rest", f"{a.sparquote_inkl_rest:.0%}", COL_SPAR),
    ]
    if a.bonus:
        kpis += [
            ("Planbares Netto (ohne Bonus)", eur(a.planbar), COL_IN),
            ("davon Bonus", eur(a.bonus), COL_IN),
            ("Sparquote ohne Bonus", f"{a.sparquote_ohne_bonus:.0%}", COL_SPAR),
        ]
    if a.bonus_verdient is not None or a.bonus_verdient_info:
        v = eur(a.bonus_verdient) if a.bonus_verdient is not None else "offen"
        kpis.append((f"Bonus für dieses GJ ({a.bonus_verdient_info})", v, COL_IN))
    if vertraege:
        k_, v_, c_ = fixkosten_kpi(vertraege)
        kpis.append((k_, f'<a href="vertraege.html" style="color:inherit">{v_}</a>', c_))

    rows = "".join(
        f"<tr><td>{r['monat']}</td><td class='n'>{eur(r['einnahmen'])}</td><td class='n'>{eur(r['ausgaben'])}</td>"
        f"<td class='n'>{eur(r['sparen'])}</td><td class='n'>{eur(r['rest'])}</td><td class='n'>{r['sparquote']:.0%}</td></tr>"
        for r in a.monatlich)

    top_html = ""
    kats = sorted(a.top_gegenparteien.items(), key=lambda x: -sum(v for _, v in x[1]))
    for kat, lst in kats:
        items = "".join(f"<li><span>{html.escape(g)}</span><b>{eur(v)}</b></li>" for g, v in lst)
        top_html += f'<div class="card"><h4>{html.escape(kat)}</h4><ol>{items}</ol></div>'

    pr = "".join(
        f"<tr><td>{k.t.datum:%d.%m.%Y}</td><td class='n'>{eur(k.t.betrag)}</td><td>{html.escape(k.t.gegenpartei)}</td>"
        f"<td>{html.escape(k.t.zweck[:80])}</td><td>{html.escape(k.kategorie)}</td>"
        f"<td>{html.escape(k.hinweis or k.grund)}</td></tr>"
        for k in a.pruefen[:300])
    pr_more = f"<p class='muted'>… und {len(a.pruefen) - 300} weitere (siehe CSV).</p>" if len(a.pruefen) > 300 else ""

    ist_view = f"""<div class="kpis">{_kpis(kpis)}</div>
<div class="box">{sankey_html(a)}</div>"""
    if budget and budget.get("kategorien"):
        from .report import soll
        sf, sl, si = soll(a, budget)
        frei_lbl = "Nicht verplant" if si["frei"] >= 0 else "Lücke (aus Guthaben)"
        skpis = [("Netto (Plan)", eur(si["netto"]), COL_IN), ("Ausgaben-Budget", eur(si["ausgaben"]), COL_OUT),
                 ("Sparziel", eur(si["sparen"]), COL_SPAR), ("≈ pro Woche", eur(si["sparen"] * 12 / 52), COL_SPAR),
                 ("Sparquote (Plan)", f"{si['sparen'] / si['netto']:.0%}" if si["netto"] else "–", COL_SPAR),
                 ("Puffer", eur(si["puffer"]), COL_REST)]
        if abs(si["frei"]) >= 1:
            skpis.append((frei_lbl, eur(abs(si["frei"])), COL_REST))
        if si["sparplaene"]:
            skpis.append(("Sparpläne", f"{eur(si['sparplaene'])} ({eur(si['sparplaene'] * 12 / 52)}/Wo.)", COL_SPAR))
        einheit = "" if a.teiler > 1 else " <b>Achtung:</b> Ist zeigt hier Summen über den Zeitraum, Soll ist pro Monat."
        views = f"""<div class="seg" role="tablist"><button type="button" data-view="ist" class="on">Ist</button><button type="button" data-view="soll">Soll</button></div>
<div class="view" id="view-ist">{ist_view}</div>
<div class="view" id="view-soll" hidden><div class="kpis">{_kpis(skpis)}</div>
<div class="box">{sankey_html(a, sf, sl, div_id="sankey-soll", js=False)}</div>
<p class="muted">Soll = dein Plan pro Monat aus <code>[budget]</code> in config.toml (Netto ohne Bonus, Budgets, Sparziel, Puffer).{einheit}</p></div>
<script>
 document.querySelectorAll(".seg button").forEach(function(b){{b.onclick=function(){{
  document.querySelectorAll(".seg button").forEach(function(x){{x.classList.toggle("on",x===b);}});
  ["ist","soll"].forEach(function(v){{document.getElementById("view-"+v).hidden=(v!==b.dataset.view);}});
  var el=document.getElementById(b.dataset.view==="ist"?"sankey":"sankey-soll");
  if(window.Plotly&&el) Plotly.Plots.resize(el);
 }};}});
</script>"""
    else:
        views = ist_view
    body = f"""<h1>{html.escape(titel)}</h1>
<div class="muted">{zeitraum} · {modus} · erstellt {datetime.now():%d.%m.%Y %H:%M}</div>
{views}
<p class="muted">Grün = Geld kommt rein, rot = Ausgaben, blau = Sparen (Überweisungen auf Spar-/Depotkonten).
„Rest auf Konten“ = Einnahmen − Ausgaben − Sparen, also was auf den Konsumkonten liegen blieb (negativ = aus Rücklagen bezahlt).
„Sparquote ohne Bonus“ = was du aus dem regulären Gehalt sparst, wenn der Bonus komplett gespart wird (Planungsgröße).</p>
{budget_html(a, budget or {})}
<h2>Monate</h2>
<div class="box"><table><tr><th>Monat</th><th class="n">Einnahmen</th><th class="n">Ausgaben</th><th class="n">Sparen</th><th class="n">Rest</th><th class="n">Sparquote</th></tr>{rows}</table></div>
<h2>Größte Empfänger je Kategorie</h2>
<div class="grid">{top_html}</div>
<h2 id="pruefen">Bitte prüfen ({len(a.pruefen)})</h2>
<p class="muted">Unkategorisierte Buchungen, unklare Umbuchungen und mögliche Doppelzählungen. Mit Regeln in config.toml korrigieren.</p>
<div class="box"><table><tr><th>Datum</th><th class="n">Betrag</th><th>Gegenpartei</th><th>Zweck</th><th>Kategorie</th><th>Hinweis</th></tr>{pr}</table>{pr_more}</div>"""
    return _shell(titel, body)


def vergleich_page(jahre: list, titel: str = "Geschäftsjahre im Vergleich", budget: dict | None = None) -> str:
    """Fiscal years side by side: KPIs table + category trend chart + table (all per month)."""
    import plotly.graph_objects as go
    from .report import kategorien
    labels = [l for l, _ in jahre]
    kpi_rows = [
        ("Einnahmen", lambda a: eur(a.einnahmen)),
        ("Planbares Netto (ohne Bonus)", lambda a: eur(a.planbar)),
        ("Bonus anteilig (ausgezahlt)", lambda a: eur(a.bonus)),
        ("Bonus verdient in diesem GJ", lambda a: eur(a.bonus_verdient) if a.bonus_verdient is not None else "offen"),
        ("Ausgaben", lambda a: eur(a.ausgaben)),
        ("Angelegt", lambda a: eur(a.sparen)),
        ("Rest auf Konten", lambda a: eur(a.rest)),
        ("Sparquote gesamt", lambda a: f"{a.sparquote_inkl_rest:.0%}"),
        ("Sparquote ohne Bonus", lambda a: f"{a.sparquote_ohne_bonus:.0%}"),
    ]
    th = "".join(f"<th class='n'>{html.escape(l)}</th>" for l in labels)
    kt = "".join(f"<tr><td>{n}</td>" + "".join(f"<td class='n'>{f(a)}</td>" for _, a in jahre) + "</tr>"
                 for n, f in kpi_rows)

    per = [kategorien(a) for _, a in jahre]
    allk = sorted({k for d in per for k in d}, key=lambda k: -sum(d.get(k, 0) for d in per))
    soll = (budget or {}).get("kategorien", {})
    ct = ""
    for k in allk:
        vals = [d.get(k, 0.0) for d in per]
        trend = ""
        if len(vals) >= 2 and vals[-2]:
            ch = vals[-1] / vals[-2] - 1
            trend = f"<span class='{'bad' if ch > 0.1 else 'good' if ch < -0.1 else 'muted'}'>{ch:+.0%}</span>"
        b = f"<td class='n'>{eur(soll[k])}</td>" if k in soll else "<td class='n muted'>–</td>"
        ct += (f"<tr><td>{html.escape(k)}</td>" + "".join(f"<td class='n'>{eur(v)}</td>" for v in vals)
               + f"<td class='n'>{trend}</td>{b}</tr>")

    top = allk[:9]
    palette = ["#2f6fb5", "#c0504d", "#2e7d5b", "#d98c1f", "#7b5ea7", "#3a9aa6", "#a0522d", "#6b8e23", "#b05a8c"]
    fig = go.Figure([go.Bar(name=k, x=labels, y=[round(d.get(k, 0), 0) for d in per], marker_color=palette[i % 9])
                     for i, k in enumerate(top)])
    fig.update_layout(barmode="group", height=460, margin=dict(l=10, r=10, t=10, b=10), separators=",.",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font=dict(size=13, color="#222"),
                      yaxis=dict(ticksuffix=" €", gridcolor="#e5e5e5"), legend=dict(orientation="h", y=-0.15))
    chart = fig.to_html(full_html=False, include_plotlyjs=False, div_id="chart", config={"displaylogo": False})

    fig2 = go.Figure([
        go.Scatter(name="Planbares Netto", x=labels, y=[round(a.planbar) for _, a in jahre], mode="lines+markers", line=dict(color=COL_IN)),
        go.Scatter(name="Ausgaben", x=labels, y=[round(a.ausgaben) for _, a in jahre], mode="lines+markers", line=dict(color=COL_OUT)),
        go.Scatter(name="Angelegt + Rest", x=labels, y=[round(a.sparen + a.rest) for _, a in jahre], mode="lines+markers", line=dict(color=COL_SPAR)),
    ])
    fig2.update_layout(height=360, margin=dict(l=10, r=10, t=10, b=10), separators=",.",
                       paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font=dict(size=13, color="#222"),
                       yaxis=dict(ticksuffix=" €", gridcolor="#e5e5e5"), legend=dict(orientation="h", y=-0.2))
    chart2 = fig2.to_html(full_html=False, include_plotlyjs=PLOTLY_JS, div_id="chart2", config={"displaylogo": False})

    body = f"""<h1>{html.escape(titel)}</h1>
<div class="muted">Geschäftsjahr Juli–Juni · alle Werte Ø pro Monat · erstellt {datetime.now():%d.%m.%Y %H:%M}</div>
<h2>Überblick</h2>
<div class="box"><table><tr><th></th>{th}</tr>{kt}</table></div>
<h2>Einkommen, Ausgaben, Sparen</h2>
<div class="box">{chart2}</div>
<h2>Größte Ausgaben-Kategorien</h2>
<div class="box">{chart}</div>
<h2>Alle Kategorien</h2>
<div class="box"><table><tr><th>Kategorie</th>{th}<th class="n">Trend</th><th class="n">Budget</th></tr>{ct}</table></div>
<p class="muted">Trend = letztes gegen vorletztes Geschäftsjahr (rot = mehr als 10 % mehr ausgegeben). Das laufende GJ ist nur bis zum letzten vollen Monat drin.</p>"""
    return _shell(titel, body)


def eur2(v: float) -> str:
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} €"


def fixkosten_kpi(vs) -> tuple[str, str, str]:
    return ("Fixkosten / Monat (Verträge)", eur2(sum(v.pro_monat for v in vs)), COL_OUT)


FRIST_WARN_TAGE = 90


def vertraege_page(vs, heute, titel: str = "Verträge & Fixkosten") -> str:
    """Recurring payments found in the bookings, with price changes and cancellation deadlines."""
    monat = sum(v.pro_monat for v in vs)
    erh = [v for v in vs if v.erhoeht_seit and (heute - v.erhoeht_seit).days <= 365]
    mehr_jahr = sum((v.betrag - v.vorher) * v.pro_jahr / v.betrag for v in erh if v.betrag)
    fristen = sorted((v for v in vs if v.kuendigen_bis), key=lambda v: v.kuendigen_bis)
    kpis = [fixkosten_kpi(vs), ("Fixkosten / Jahr", eur2(monat * 12), COL_OUT), ("Verträge", str(len(vs)), COL_REST),
            ("Preiserhöhungen (12 Monate)", f"{len(erh)} · +{eur2(mehr_jahr)}/Jahr" if erh else "keine",
             COL_OUT if erh else COL_IN)]
    if fristen:
        f = fristen[0]
        kpis.append((f"Nächste Kündigungsfrist ({f.name})", f"{f.kuendigen_bis:%d.%m.%Y}",
                     COL_OUT if f.tage_bis_frist <= FRIST_WARN_TAGE else COL_REST))

    hinweise = ""
    bald = [v for v in fristen if v.tage_bis_frist <= FRIST_WARN_TAGE]
    if bald:
        li = "".join(f"<li><b>{html.escape(v.name)}</b>: kündigen bis <b>{v.kuendigen_bis:%d.%m.%Y}</b> "
                     f"(in {v.tage_bis_frist} Tagen), Laufzeit endet {v.laufzeit_ende:%d.%m.%Y}</li>" for v in bald)
        hinweise += f'<div class="box warn"><h4>⏰ Fristen in den nächsten {FRIST_WARN_TAGE} Tagen</h4><ul>{li}</ul></div>'
    if erh:
        li = "".join(f"<li><b>{html.escape(v.name)}</b>: {eur2(v.vorher)} → {eur2(v.betrag)} "
                     f"(+{(v.betrag / v.vorher - 1):.0%}) seit {v.erhoeht_seit:%d.%m.%Y}</li>"
                     for v in sorted(erh, key=lambda v: v.erhoeht_seit, reverse=True))
        hinweise += f'<div class="box warn"><h4>📈 Teurer geworden (letzte 12 Monate)</h4><ul>{li}</ul></div>'
    fehlt = [v for v in vs if v.fehlt]
    if fehlt:
        li = "".join(f"<li><b>{html.escape(v.name)}</b>: erwartet am {v.naechstes:%d.%m.%Y}, noch nicht abgebucht</li>"
                     for v in fehlt)
        hinweise += f'<div class="box"><h4>❔ Ausgeblieben (gekündigt oder umgestellt?)</h4><ul>{li}</ul></div>'

    top = max((v.pro_monat for v in vs), default=1) or 1
    rows = ""
    for v in vs:
        preis = (f"<span class='bad'>↑ von {eur2(v.vorher)} ({v.erhoeht_seit:%m/%Y})</span>" if v.erhoeht_seit
                 else (f"<span class='good'>↓ von {eur2(v.vorher)}</span>" if v.vorher else ""))
        if v.kuendigen_bis:
            cls = "bad" if v.tage_bis_frist <= FRIST_WARN_TAGE else ""
            frist = f"<span class='{cls}'>bis {v.kuendigen_bis:%d.%m.%Y}</span> <span class='muted'>(Ende {v.laufzeit_ende:%d.%m.%Y})</span>"
        elif v.laufzeit_ende:
            frist = "<span class='muted'>Mindestlaufzeit vorbei</span>"
        else:
            frist = ""
        naechst = f"<span class='bad'>{v.naechstes:%d.%m.%Y}?</span>" if v.fehlt else f"{v.naechstes:%d.%m.%Y}"
        rows += (f"<tr><td><b>{html.escape(v.name)}</b></td><td>{html.escape(v.kategorie)}</td><td>{v.intervall}</td>"
                 f"<td class='n'>{eur2(v.betrag)}</td><td class='n'>{eur2(v.pro_monat)}</td>"
                 f"<td><div class='bar'><i style='width:{v.pro_monat / top:.0%};background:{COL_OUT}'></i></div></td>"
                 f"<td>{v.letztes:%d.%m.%Y}</td><td>{naechst}</td><td>{preis}</td><td>{frist}</td>"
                 f"<td class='muted'>{html.escape(v.notiz)}</td></tr>")

    body = f"""<h1>{html.escape(titel)}</h1>
<div class="muted">Automatisch erkannt aus regelmäßigen Abbuchungen (monatlich, vierteljährlich, halbjährlich, jährlich) · Stand {heute:%d.%m.%Y}</div>
<div class="kpis">{_kpis(kpis)}</div>
<div class="stack">{hinweise}</div>
<h2>Alle Verträge</h2>
<div class="box" style="overflow-x:auto"><table><tr><th>Vertrag</th><th>Kategorie</th><th>Rhythmus</th><th class="n">Betrag</th>
<th class="n">pro Monat</th><th></th><th>zuletzt</th><th>nächste</th><th>Preis</th><th>Kündigung</th><th>Notiz</th></tr>{rows}</table></div>
<p class="muted">Fristen, Namen und Notizen kommen aus <code>[[vertrag]]</code> in config.toml, z. B.
<code>match = "netzanbieter"</code>, <code>name = "Internet Zuhause"</code>, <code>laufzeit_ende = "2027-04-15"</code>,
<code>kuendigungsfrist_monate = 1</code>, <code>notiz = "…"</code>. Fehlerkennungen mit <code>ignorieren = true</code> ausblenden.
Preiserhöhungen und Fristen (30 Tage vorher) meldet der Telegram-Bot je einmal.</p>"""
    return _shell(titel, body)
