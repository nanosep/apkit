"""The same sheets as the workbook in one self-contained HTML page, for people without Excel and for visual checks.

    from core.preview_html import write_preview
    write_preview(results, "out.html", config, previous_results)

Open out.html#D to land on a sheet directly.
"""
import datetime as dt
from decimal import Decimal
from html import escape

from core.workbook import COLOURS, FROZEN, build_model, replace_file, summary_dict

CSS = """
:root{color-scheme:light dark;--bg:#f6f7f9;--panel:#fff;--text:#1f2937;--muted:#6b7280;--line:#dfe3e8;--head:#1f2937;--src:#6b7280;--tint:14%}
:root[data-theme=light]{color-scheme:light}
:root[data-theme=dark]{color-scheme:dark;--bg:#14171c;--panel:#1c2027;--text:#e5e7eb;--muted:#9aa3b0;--line:#343a45;--head:#0b0d11;--src:#454c58;--tint:34%}
@media(prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#14171c;--panel:#1c2027;--text:#e5e7eb;--muted:#9aa3b0;--line:#343a45;--head:#0b0d11;--src:#454c58;--tint:34%}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 Calibri,"Segoe UI",system-ui,sans-serif;height:100vh;display:flex;flex-direction:column}
nav{display:flex;flex-wrap:wrap;gap:6px;padding:12px 16px 8px;align-items:center}
button{font:inherit;color:var(--text);background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:5px 10px;cursor:pointer}
button[role=tab]{border-top:3px solid var(--who)}
button[aria-selected=true]{background:var(--who);color:#fff;font-weight:600}
button:focus-visible{outline:2px solid #4c8bf5;outline-offset:1px}
button b{font-weight:600;opacity:.75;margin-left:5px}
#theme{margin-left:auto}
section{flex:1;min-height:0;margin:0 16px 16px;background:var(--panel);border:1px solid var(--line);border-radius:8px;overflow:auto}
section[hidden]{display:none}
.summary{padding:20px 24px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:26px 0 8px}h3{font-size:14px;margin:18px 0 6px}
p{margin:4px 0;color:var(--muted)}
table{border-collapse:separate;border-spacing:0}
th,td{text-align:left;vertical-align:top;padding:5px 9px;border-bottom:1px solid var(--line)}
th{background:var(--head);color:#fff;font-weight:600;vertical-align:middle}
.sheet table{table-layout:fixed}
.sheet th{position:sticky;top:0;z-index:1}
.sheet th.common,.sheet th.own{background:var(--who)}.sheet th.source{background:var(--src)}
.sheet td{white-space:pre-line;overflow-wrap:anywhere}
.sheet td.first{background:color-mix(in srgb,var(--who) var(--tint),var(--panel))}
.sheet td.name{font-weight:600}
.n{text-align:right;font-variant-numeric:tabular-nums}.sheet td.n{white-space:nowrap}
td.alarm,.warn{color:#a61b1b;font-weight:700}.sheet td.alarm{background:#fbd5d5}
.warn{color:light-dark(#a61b1b,#ff9d9d)}
td.quiet,td.source{color:var(--muted)}
tr.person td{border-top:2px solid var(--muted)}
tr.total td{font-weight:700;border-top:2px solid var(--muted)}
td.empty{color:var(--muted);font-style:italic;white-space:nowrap}
.dot{display:inline-block;width:10px;height:10px;border-radius:3px;background:var(--who);margin-right:8px}
a{color:inherit}
"""

def _pixels(column):
    return round(column["width"] * 7.4)


def _frozen_css(columns):
    rules, left = [], 0
    for i, c in enumerate(columns[:FROZEN], 1):
        rules.append(f".sheet th:nth-child({i}),.sheet td:not(.empty):nth-child({i}){{position:sticky;left:{left}px}}")
        left += _pixels(c)
    return "".join(rules) + (f".sheet td:nth-child(-n+{FROZEN}){{background:var(--panel)}}.sheet th:nth-child(-n+{FROZEN}){{z-index:2}}"
                             f".sheet td:nth-child({FROZEN}){{border-right:1px solid var(--muted)}}")


JS = """
const tabs=[...document.querySelectorAll('[role=tab]')];
function show(code){const t=tabs.find(x=>x.dataset.code===code)||tabs[0];
 tabs.forEach(x=>{const on=x===t;x.setAttribute('aria-selected',on);x.tabIndex=on?0:-1;document.getElementById('p-'+x.dataset.code).hidden=!on})}
tabs.forEach((t,i)=>{t.onclick=()=>{location.hash=t.dataset.code};
 t.onkeydown=e=>{const d={ArrowRight:1,ArrowLeft:-1}[e.key];if(d){const n=tabs[(i+d+tabs.length)%tabs.length];n.focus();n.click()}}});
const fromHash=()=>show(location.hash.slice(1));
addEventListener('hashchange',fromHash);fromHash();
document.getElementById('theme').onclick=()=>{const r=document.documentElement;
 const dark=r.dataset.theme?r.dataset.theme==='dark':matchMedia('(prefers-color-scheme:dark)').matches;r.dataset.theme=dark?'light':'dark'};
"""


def _show(w, value, kind):
    if value is None:
        return ""
    if isinstance(value, dt.date):
        return w.date(value)
    if isinstance(value, Decimal):
        return w.quantity(value) if kind == "qty" else w.money(value)
    return escape(str(value))


def _cell(tag, content, *classes):
    names = " ".join(c for c in classes if c)
    return f"<{tag}{f' class=\"{names}\"' if names else ''}>{content}</{tag}>"


def _who(who):
    return f' style="--who:#{COLOURS[who][0]}"'


def _summary(model):
    w, s, out = model["words"], model["summary"], []
    labels = w["summary"]
    out.append(f"<h1>{escape(labels['title'])}</h1><p>{escape(labels['run_date'])}: <b>{w.date(model['run_date'])}</b> · "
               f"{escape(labels['documents_read'])}: <b>{s['overall']['count']}</b></p>")
    for table in s["tables"]:
        kinds = [k for _, k in table["columns"]]
        out.append(f"<h2>{escape(table['title'])}</h2><table><tr>" + "".join(
            _cell("th", escape(h or ""), k != "text" and "n") for h, k in table["columns"]) + "</tr>")
        for row in table["rows"]:
            cells = [_show(w, v, k) for v, k in zip(row["cells"], kinds)]
            name = f'<a href="#{row["code"]}">{cells[0]}</a>' if row["code"] else cells[0]
            cells[0] = f'<span class="dot"></span><b>{name}</b>'
            out.append(f"<tr{_who(row['who'])}>" + "".join(
                _cell("td", c, k != "text" and "n", v == 0 and "quiet") for c, v, k in zip(cells, row["cells"], kinds)) + "</tr>")
        out.append('<tr class="total">' + "".join(
            _cell("td", _show(w, v, k), k != "text" and "n") for v, k in zip(table["total"], kinds)) + "</tr></table>")
    out.extend(f"<p><i>{escape(n)}</i></p>" for n in s["notes"])
    for block in s["blocks"]:
        warn = ' class="warn"' if block["warn"] else ""
        out.append(f"<h2{warn}>{escape(block['title'])}</h2>" + (f"<p><b>{escape(block['line'])}</b></p>" if block["line"] else "") + "<table>" + "".join(
            f'<tr><td><a href="#{x["code"]}">{escape(x["title"])}</a></td><td{warn}><b>{escape(x["text"])}</b></td></tr>' for x in block["rows"]) + "</table>")
    out.append(f"<h2>{escape(labels['changes'])}</h2>")
    if s["change_message"]:
        out.append(f"<p>{escape(s['change_message'])}</p>")
    else:
        for g in s["change_groups"]:
            out.append(f"<h3>{escape(g['title'])}: {g['count']}</h3>")
            if g["rows"]:
                out.append("<table><tr>" + "".join(_cell("th", escape(h), i == 3 and "n") for i, h in enumerate(g["columns"])) + "</tr>")
                out.extend("<tr>" + "".join(_cell("td", _show(w, v, "money"), i == 3 and "n") for i, v in enumerate(row)) + "</tr>"
                           for row in g["rows"])
                out.append("</table>")
            if g["more"]:
                out.append(f"<p>{escape(g['more'])}</p>")
    return "".join(out)


def _sheet(model, sheet):
    w, columns, no = model["words"], sheet["columns"], model["words"]["no"]
    widths = [_pixels(c) for c in columns]
    out = [f'<table style="width:{sum(widths)}px"><colgroup>' + "".join(f'<col style="width:{x}px">' for x in widths) + "</colgroup><thead><tr>"]
    number = [c["kind"] in ("money", "qty", "int") for c in columns]
    out.append("".join(_cell("th", escape(c["header"]), c["group"], n and "n") for c, n in zip(columns, number)) + "</tr></thead><tbody>")
    for i, row in enumerate(sheet["rows"]):
        person = i > 0 and sheet["names"][i] != sheet["names"][i - 1]
        out.append('<tr class="person">' if person else "<tr>")
        for value, c, n in zip(row, columns, number):
            alarm = c["key"] == "bank_account_check" and value == w.code("bank_account_check", "differs")
            quiet = value == no and c["key"] in ("freight", "is_credit_note")
            out.append(_cell("td", _show(w, value, c["kind"]), c["group"] in ("first", "source") and c["group"],
                             c["key"] in ("who_acts", "who_name", "reason_short") and "name", n and not isinstance(value, str) and "n", quiet and "quiet", alarm and "alarm"))
        out.append("</tr>")
    if not sheet["rows"]:
        out.append(f'<tr><td class="empty" colspan="{len(columns)}">{escape(w.t("empty_sheet"))}</td></tr>')
    return "".join(out) + "</tbody></table>"


def write_preview(results, path, config=None, previous_results=None):
    """Write the page and return the same summary as write_workbook."""
    model = build_model(results, config, previous_results)
    w = model["words"]
    tabs = [("summary", w["sheets"]["summary"], None, ' style="--who:#4b5563"', _summary(model), "summary")]
    tabs += [(s["code"], s["title"], len(s["rows"]), _who(s["who"]), _sheet(model, s), "sheet") for s in model["sheets"]]
    nav = "".join(f'<button role="tab" id="t-{c}" data-code="{c}" aria-controls="p-{c}" aria-selected="{str(i == 0).lower()}"{style}>'
                  f'{escape(title)}{"" if count is None else f"<b>{count}</b>"}</button>'
                  for i, (c, title, count, style, _, _) in enumerate(tabs))
    panels = "".join(f'<section role="tabpanel" id="p-{c}" aria-labelledby="t-{c}" class="{kind}"{style}{" hidden" if i else ""}>{body}</section>'
                     for i, (c, _, _, style, body, kind) in enumerate(tabs))
    page = (f'<!DOCTYPE html><html lang="{w.language}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(w["summary"]["title"])}</title><style>{CSS}{_frozen_css(model["sheets"][0]["columns"])}</style></head><body>'
            f'<nav role="tablist" aria-label="{escape(w["ui"]["sheets"])}">{nav}<button id="theme" type="button">{escape(w["ui"]["theme"])}</button></nav>'
            f'{panels}<script>{JS}</script></body></html>')
    replace_file(path, page.encode("utf-8"))
    return summary_dict(model)
