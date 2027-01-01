"""Shared page layout for the local HTML reports."""

from html import escape

LOGO = """<svg viewBox="0 0 256 256" aria-hidden="true"><path fill="#E95420" fill-rule="evenodd" d="M128 16C148 16 155 36 184 51C201 60 225 66 246 69Q254 70 248 77C227 106 189 105 167 129Q152 148 133 150C135 184 196 168 196 207C196 240 140 254 94 226Q91 223 96 224C139 238 181 228 181 207C181 185 119 193 119 150Q102 147 89 129C67 105 29 106 8 77Q2 70 10 69C31 66 55 60 72 51C101 36 108 16 128 16ZM91 65L100 55L131 82L100 109L91 99L111 82ZM130 96H165V109H130Z"/><path fill="#5E2750" d="M8 77Q56 91 89 129C67 105 29 106 8 77ZM248 77Q200 91 167 129C189 105 227 106 248 77Z"/></svg>"""

STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#2c001e;font:16px/1.55 Ubuntu,"Segoe UI",system-ui,sans-serif}
header{background:linear-gradient(#d6c9d355 1px,transparent 1px) 0 -1px/34px 34px,
linear-gradient(90deg,#d6c9d355 1px,transparent 1px) -1px 0/34px 34px;border-bottom:1px solid #e3d9e0}
header div,main{max-width:1080px;margin:0 auto;padding:22px 32px}
.brand{display:flex;align-items:center;gap:12px;margin:0;font:bold 23px Georgia,serif;letter-spacing:-.6px}
.brand svg{width:46px;height:46px}
h1{margin:22px 0 4px;font:bold 38px/1.2 Georgia,serif;letter-spacing:-1px}
p{margin:0;color:#5b4753}
.result{display:inline-block;margin:16px 0 6px;padding:4px 14px;border-radius:4px;
background:#5e2750;color:#fff;font-weight:600}
.result.bad{background:#b53c0e}
.scroll{overflow-x:auto;margin:22px 0}
table{width:100%;border-collapse:collapse;text-align:left}
th{padding:12px 18px;background:#5e2750;color:#fff;font-weight:600}
td{padding:13px 18px;border-bottom:1px solid #e3d9e0}
td:first-child{border-left:5px solid #e3d9e0;font-family:"Ubuntu Mono",Consolas,monospace}
tr.bad td{background:#fdf1ec}tr.bad td:first-child{border-left-color:#e95420}
td:last-child{font-weight:600}tr.bad td:last-child{color:#a8360b}
.number{text-align:right;font-variant-numeric:tabular-nums}
@media print{header,th,.result,tr.bad td{print-color-adjust:exact}}
"""


def page(title, summary, result, passed, columns, rows, note):
    """Render a report. Rows are (cells, passed); every value is escaped here."""
    numeric = {
        index
        for index in range(1, len(columns) - 1)
        if all(isinstance(cells[index], int) for cells, _ in rows)
    }

    def cell(tag, index, value):
        number = ' class="number"' if index in numeric else ""
        text = f"{value:,}" if isinstance(value, int) else str(value)
        return f"<{tag}{number}>{escape(text)}</{tag}>"

    head = "".join(cell("th", i, name) for i, name in enumerate(columns))
    body = "".join(
        ("<tr>" if ok else '<tr class="bad">')
        + "".join(cell("td", i, value) for i, value in enumerate(cells))
        + "</tr>"
        for cells, ok in rows
    )
    state = "result" if passed else "result bad"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} | ServerKit-Infra</title><style>{STYLE}</style></head><body>
<header><div><p class="brand">{LOGO}ServerKit-Infra</p></div></header>
<main><h1>{escape(title)}</h1><p>{escape(summary)}</p>
<p class="{state}">{escape(result)}</p>
<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>
<p>{escape(note)}</p></main></body></html>
"""
