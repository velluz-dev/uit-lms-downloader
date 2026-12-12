"""Builds index.html in the download folder."""

import html
import json
import time
from pathlib import Path
from urllib.parse import quote

from .constants import APP_VERSION, PUBLISHER, PUBLISHER_ROLE
from .naming import fmt_size, fmt_time


def write_index(root: Path, db) -> Path:
    e = html.escape
    now = int(time.time())
    files = db.execute("SELECT * FROM files ORDER BY course, category, week, filename").fetchall()
    assigns = db.execute("SELECT * FROM assignments ORDER BY due=0, due, course").fetchall()
    tests = db.execute("SELECT * FROM tests ORDER BY closes=0, closes, course").fetchall()
    links = db.execute("SELECT * FROM links ORDER BY category!='Reference Books', course, week").fetchall()
    asks = {(r["site"], r["key"]): r for r in db.execute("SELECT * FROM asks")}
    last = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()

    def link(rel, text):
        return f'<a href="{e(quote(rel))}">{e(text)}</a>' if rel else e(text)

    rows = []
    for r in files:
        if r["status"] == "duplicate":
            note = f"Duplicate: same as {link(r['dup_of'], r['dup_of'])}"
            name = e(r["filename"])
        elif r["status"] in ("pending", "too_large"):
            a = asks.get((r["site"], r["key"]))
            why = a["reason"] if a else "large file"
            note, name = f"<b>Waiting for your OK</b>: {e(why)}", e(r["filename"])
        elif r["status"] == "declined":
            note, name = "Skipped (you chose not to download)", e(r["filename"])
        else:
            note = "Updated by teacher" if r["status"] == "updated" else ""
            name = link(r["rel_path"], r["filename"])
            if r["rel_path"] and not (root / r["rel_path"]).exists():
                note = "Missing locally (re-downloads on next sync)"
        up = r["time_created"] or r["time_modified"]
        rows.append(
            f'<tr data-site="{e(r["site"])}"><td>{e(r["course"])}</td>'
            f'<td><span class="tag {e(r["category"].lower().replace(" ", "-"))}">{e(r["category"])}</span></td>'
            f'<td>{e(r["week"])}<div class="mut">{e(r["module"] or "")}</div></td><td>{name}</td>'
            f'<td data-v="{up or 0}">{fmt_time(up)}</td>'
            f'<td data-v="{r["time_modified"] or 0}">{fmt_time(r["time_modified"])}</td>'
            f'<td data-v="{r["size"] or 0}">{fmt_size(r["size"])}</td>'
            f'<td>{note}</td></tr>')

    arows = []
    for a in assigns:
        if a["due"] and a["due"] < now:
            state, cls = "Closed", "closed"
        elif a["due"] and a["due"] - now < 3 * 86400:
            state, cls = "Due soon", "soon"
        elif a["opens"] and a["opens"] > now:
            state, cls = "Not open yet", "later"
        else:
            state, cls = "Open", "open"
        arows.append(
            f'<tr><td>{e(a["course"])}</td><td><a href="{e(a["url"])}">{e(a["name"])}</a></td>'
            f'<td data-v="{a["opens"] or 0}">{fmt_time(a["opens"])}</td>'
            f'<td data-v="{a["due"] or 0}">{fmt_time(a["due"]) or "No due date"}</td>'
            f'<td><span class="st {cls}">{state}</span></td></tr>')

    trows = []
    for t in tests:
        if t["closes"] and t["closes"] < now:
            state, cls = "Closed", "closed"
        elif t["opens"] and t["opens"] > now:
            state, cls = ("Opens soon", "soon") if t["opens"] - now < 3 * 86400 else ("Not open yet", "later")
        elif t["closes"] and t["closes"] - now < 3 * 86400:
            state, cls = "Closes soon", "soon"
        else:
            state, cls = "Open", "open"
        limit = f'{t["timelimit"] // 60} min' if t["timelimit"] else ""
        trows.append(
            f'<tr><td>{e(t["course"])}</td><td><a href="{e(t["url"])}">{e(t["name"])}</a></td>'
            f'<td data-v="{t["opens"] or 0}">{fmt_time(t["opens"])}</td>'
            f'<td data-v="{t["closes"] or 0}">{fmt_time(t["closes"]) or "No close date"}</td>'
            f'<td>{limit}</td><td><span class="st {cls}">{state}</span></td></tr>')

    lrows = []
    for l in links:
        lrows.append(
            f'<tr><td>{e(l["course"])}</td><td>{e(l["week"])}</td>'
            f'<td><span class="tag {e(l["category"].lower().replace(" ", "-"))}">{e(l["category"])}</span></td>'
            f'<td><a href="{e(l["url"])}">{e(l["name"])}</a><div class="mut">{e(l["url"])}</div></td></tr>')

    wrows = []
    for r in files:
        if r["status"] in ("pending", "too_large"):
            a = asks.get((r["site"], r["key"]))
            wrows.append(
                f'<tr><td>{e(r["filename"])}</td><td>{e(a["reason"] if a else "large file")}</td>'
                f'<td>{e(r["course"])} › {e(r["week"])} › {e(r["module"] or "")}</td>'
                f'<td data-v="{r["time_created"] or r["time_modified"] or 0}">'
                f'{fmt_time(r["time_created"] or r["time_modified"])}</td>'
                f'<td data-v="{r["size"] or 0}">{fmt_size(r["size"])}</td></tr>')
    waiting = ""
    if wrows:
        waiting = ("<h2 class='warn'>Waiting for your OK</h2><p class='mut'>Open UIT LMS Downloader "
                   "and open the <b>Queue</b> tab to download or skip these.</p>"
                   "<table><thead><tr><th>File</th><th>Why it asks</th><th>Source (course › week › activity)</th>"
                   "<th>Uploaded</th><th>Size</th></tr></thead><tbody>" + "".join(wrows) + "</tbody></table>")

    latest = ""
    if last:
        s = json.loads(last["summary"])
        c = s["counts"]
        items = "".join(
            f"<li><b>{e(k)}</b> {link(rel, rel) if k != 'duplicate' else e(rel)}"
            f"{' — ' + e(n) if n else ''}</li>"
            for k, rel, n in s["changes"] if k in ("new", "updated", "duplicate"))
        latest = (f"<p>Last sync {fmt_time(last['finished'])}: {c.get('new', 0)} new, "
                  f"{c.get('updated', 0)} updated, {c.get('duplicate', 0)} duplicates skipped, "
                  f"{c.get('waiting', 0)} waiting for your OK, {c.get('failed', 0)} failed.</p>" + (f"<ul class='chg'>{items}</ul>" if items else ""))

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>UIT LMS files</title>
<style>
:root{{--bg:#fafaf8;--fg:#1d1d1b;--mut:#6b6b66;--line:#e4e3de;--acc:#1f5fbf}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191918;--fg:#ecebe6;--mut:#9c9b95;--line:#33322f;--acc:#7aa7ff}}}}
body{{font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--fg);margin:0;padding:24px 28px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 8px}}
.mut{{color:var(--mut)}} a{{color:var(--acc);text-decoration:none}} a:hover{{text-decoration:underline}}
input{{font:inherit;padding:6px 10px;border:1px solid var(--line);border-radius:6px;background:transparent;color:inherit;width:280px}}
select{{font:inherit;padding:6px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:inherit}}
table{{border-collapse:collapse;width:100%;margin-top:8px}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{cursor:pointer;user-select:none;font-weight:600;white-space:nowrap}} th:hover{{color:var(--acc)}}
td:nth-child(5),td:nth-child(6){{white-space:nowrap;font-variant-numeric:tabular-nums}}
.tag,.st{{font-size:12px;padding:1px 7px;border-radius:10px;border:1px solid var(--line)}}
.lectures{{color:#2b6cb0}} .tutorials{{color:#2f855a}} .assignments{{color:#b7791f}}
.tests{{color:#9b2c9b}} .reference-books{{color:#8a5a2b}} .warn{{color:#c05621}}
.closed{{color:var(--mut)}} .soon{{color:#c53030;font-weight:600}} .open{{color:#2f855a}}
.chg{{max-height:180px;overflow:auto;margin:4px 0;padding-left:20px}}
</style></head><body>
<h1>UIT LMS files</h1>
<div class="mut">Generated {fmt_time(now)} by UIT LMS Downloader {APP_VERSION} · {len(files)} files tracked</div>
{latest}
{waiting}
<h2>Assignments</h2>
<table id="at"><thead><tr><th>Course</th><th>Assignment</th><th>Opens</th><th>Due</th><th>Status</th></tr></thead>
<tbody>{''.join(arows) or '<tr><td colspan=5 class=mut>No assignments yet</td></tr>'}</tbody></table>
<h2>Tests &amp; quizzes</h2>
<table id="tt"><thead><tr><th>Course</th><th>Test / quiz</th><th>Opens</th><th>Closes</th><th>Time limit</th><th>Status</th></tr></thead>
<tbody>{''.join(trows) or '<tr><td colspan=6 class=mut>No tests or quizzes yet</td></tr>'}</tbody></table>
<h2>Files</h2>
<input id="q" placeholder="Search course, file, week…">
<select id="cat"><option value="">All types</option><option>Lectures</option><option>Tutorials</option>
<option>Assignments</option><option>Tests</option><option>Reference Books</option><option>Others</option></select>
<table id="ft"><thead><tr><th>Course</th><th>Type</th><th>Week</th><th>File</th>
<th>Uploaded</th><th>Last changed</th><th>Size</th><th>Note</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>Reference books &amp; links</h2>
<table id="lt"><thead><tr><th>Course</th><th>Week</th><th>Type</th><th>Link (source)</th></tr></thead>
<tbody>{''.join(lrows) or '<tr><td colspan=4 class=mut>No links yet</td></tr>'}</tbody></table>
<script>
function filt(){{var q=document.getElementById('q').value.toLowerCase(),c=document.getElementById('cat').value;
document.querySelectorAll('#ft tbody tr').forEach(function(r){{var t=r.textContent.toLowerCase();
r.style.display=(t.indexOf(q)>=0&&(!c||r.children[1].textContent===c))?'':'none';}});}}
document.getElementById('q').oninput=filt;document.getElementById('cat').onchange=filt;
document.querySelectorAll('table').forEach(function(tb){{tb.querySelectorAll('th').forEach(function(th,i){{
var asc=true;th.onclick=function(){{var b=tb.tBodies[0],rs=[].slice.call(b.rows);
rs.sort(function(x,y){{var a=x.children[i],c=y.children[i];if(!a||!c)return 0;
var va=a.dataset.v,vb=c.dataset.v;var r=(va!==undefined)?(va-vb):a.textContent.localeCompare(c.textContent);
return asc?r:-r;}});asc=!asc;rs.forEach(function(r){{b.appendChild(r);}});}};}});}});
</script>
<p class="mut" style="margin-top:32px">UIT LMS Downloader {APP_VERSION} · Published by {e(PUBLISHER)}, {e(PUBLISHER_ROLE)}</p>
</body></html>"""
    out = root / "index.html"
    out.write_text(page, encoding="utf-8")
    return out
