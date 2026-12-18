"""The expert guide: one self-contained page, expert-guide.html, that walks an accessibility expert
through everything the run left for a person, page by page, and saves their answers in the browser.

Items: every criterion with a proposed verdict to confirm and every criterion nobody decided, each
exactly once, plus a short sample of reported root causes to classify (1.5). The "Download answers"
button saves a JSON file that `guide_answers.py` turns into manual.json and judgment/precision.json.
"""
import html
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

import criteria as C
import transcript

FORMAT = "assess-accessibility-guide-answers/1"
FILE = "expert-guide.html"
TEMPLATE = Path(__file__).resolve().parent.parent / "template" / "accessibility-report.html"
# Minutes per item, for the time estimate the guide prints.
MINUTES = {"confirm": 3, "decide": 6, "precision": 2, "document": 3}
PRECISION_ITEMS = 10
VERDICTS = (("pass", "Pass"), ("fail", "Fail"), ("not_applicable", "Not applicable"), ("cant_tell", "Can't tell"))
DOCUMENT_VERDICTS = (("true_positive", "Right"), ("false_positive", "Wrong"), ("uncertain", "Unsure"))
PRECISION_VERDICTS = (("true_positive", "Real defect"), ("false_positive", "False positive"), ("uncertain", "Unsure"))
SEVERITIES = ("Critical", "High", "Medium", "Low")
# What the expert mainly uses for a criterion; items on a page are ordered by it.
MODES = {
    "keyboard": {"2.1.1", "2.1.2", "2.1.4", "2.4.1", "2.4.3", "2.4.7", "3.2.1", "3.2.2", "1.4.13"},
    "screen reader": {"1.1.1", "1.3.1", "1.3.2", "1.3.5", "2.4.4", "2.4.6", "2.5.3", "3.1.2", "3.3.1",
                      "3.3.2", "3.3.3", "4.1.2", "4.1.3"},
    "zoom and width": {"1.4.4", "1.4.10", "1.4.12", "1.3.4"},
}
MODE_ORDER = ("keyboard", "screen reader", "zoom and width", "looking and listening")
E = html.escape


def mode(cid):
    return next((m for m, ids in MODES.items() if cid in ids), "looking and listening")


def items(report):
    """The criteria the guide asks about: proposals to confirm and criteria nobody decided."""
    out = []
    for r in report["criteria"]:
        if r["status"] not in ("proposed", "needs_manual_check"):
            continue
        prop = r.get("proposal") or {}
        confirm = r["status"] == "proposed" and prop.get("proposed") not in (None, "undecided")
        out.append({"row": r, "kind": "confirm" if confirm else "decide", "prop": prop if confirm else None})
    return out


def precision_items(report, size=PRECISION_ITEMS):
    """A stratified subset of judge.precision_sample: the same rule applied to the 20-cause sample."""
    import judge
    return judge.precision_sample({"root_causes": judge.precision_sample(report)}, size)


def estimate(work, sample, docs=()):
    kinds = Counter(i["kind"] for i in work)
    total = (sum(MINUTES[k] * v for k, v in kinds.items()) + MINUTES["precision"] * len(sample)
             + MINUTES["document"] * len(docs))
    return total, kinds


def _hours(minutes):
    rounded = max(15, round(minutes / 15) * 15)
    h, m = divmod(rounded, 60)
    return " ".join(x for x in (f"{h} h" if h else "", f"{m} min" if m else "") if x)


def group_by_page(work):
    """[(path or None, [items])]: an item that names one to three pages goes with the page most
    items share, so each page is opened once; the rest are tested across the sampled pages."""
    named = [i for i in work if i["prop"] and 1 <= len(i["prop"].get("pages") or []) <= 3]
    popular = Counter(p for i in named for p in dict.fromkeys(i["prop"]["pages"]))
    groups = {}
    for i in work:
        page = (max(dict.fromkeys(i["prop"]["pages"]), key=lambda p: popular[p]) if i in named else None)
        groups.setdefault(page, []).append(i)
    key = lambda i: (MODE_ORDER.index(mode(i["row"]["id"])), [int(x) for x in i["row"]["id"].split(".")])
    pages = sorted((p for p in groups if p), key=lambda p: (-len(groups[p]), p))
    out = [(p, sorted(groups[p], key=key)) for p in pages]
    if None in groups:
        out.append((None, sorted(groups[None], key=key)))
    return out


def _origin(report):
    for r in report.get("representatives", []):
        parts = urlsplit(r.get("url") or "")
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    return ""


def _link(origin, path):
    return f'<a href="{E(origin + path)}">{E(path)}</a>' if origin else f"<code>{E(path)}</code>"


def _evidence(paths, out):
    shots, files = [], []
    for p in paths or []:
        name = Path(p).name
        where = " / ".join(Path(p).parts[-4:-1])
        if p.endswith(".png"):
            shots.append(f'<li><a href="{E(p)}"><img src="{E(p)}" alt="Evidence image {E(name)} ({E(where)})" '
                         f'loading="lazy"></a></li>')
        else:
            files.append(f'<li><a href="{E(p)}">{E(p)}</a></li>')
    html_ = ""
    if shots:
        html_ += f'<ul class="shots">{"".join(shots)}</ul>'
    if files:
        html_ += f'<ul class="files">{"".join(files)}</ul>'
    return html_


def _rows(cid, check_rows):
    """Failing browser-check rows for an automated proposal, one per check and page, with elements."""
    by = {}
    for r in check_rows:
        if r.get("criterion") == cid and r.get("result") == "fail":
            try:
                ev = json.loads(r.get("evidence") or "{}")
            except (TypeError, ValueError):
                ev = {}
            text = ev.get("element") or ev.get("text") or ev.get("name") or "" if isinstance(ev, dict) else ""
            entry = by.setdefault((r["check"], r["page"]), {"browsers": set(), "elements": []})
            entry["browsers"].add(r.get("browser"))
            text = " ".join(str(text).split())[:60]
            if text and text not in entry["elements"]:
                entry["elements"].append(text)
    return sorted(by.items())


def _fill(cid, kind):
    radios = "".join(
        f'<label class="opt"><input type="radio" name="v-{cid}" value="{v}" data-item="{cid}" data-field="verdict"> {E(t)}</label>'
        for v, t in VERDICTS)
    sev = "".join(f'<option value="{s}">{s}</option>' for s in SEVERITIES)
    return f"""<fieldset class="fill">
<legend>Your result for {cid}</legend>
<div class="opts">{radios}</div>
<div class="sev" data-sev="{cid}" hidden><label for="s-{cid}">Severity of the failure</label>
<select id="s-{cid}" data-item="{cid}" data-field="severity"><option value="">Choose</option>{sev}</select></div>
<label for="n-{cid}">Note: what you checked and found</label>
<textarea id="n-{cid}" rows="2" data-item="{cid}" data-field="note"></textarea>
</fieldset>"""


def _item(i, origin, out, check_rows, guide):
    r, prop = i["row"], i["prop"]
    cid = r["id"]
    intent, rule = guide[cid][0], guide[cid][1]
    understanding = r["url"].replace("/TR/WCAG21/#", "/WAI/WCAG21/Understanding/") + ".html"
    steps = (prop or {}).get("confirm_steps") or [s.strip() for s in (r.get("manual_steps") or "").split(";") if s.strip()]
    parts = [f'<article class="item" id="c-{cid}" data-kind="{i["kind"]}" data-proposed="{E((prop or {}).get("proposed", ""))}">',
             f'<h4>{cid} {E(r["name"])} <span class="lvl">Level {r["level"]}</span></h4>',
             f'<p class="kind">{"Confirm or override the tool’s proposal" if prop else "Nobody has decided this yet"}'
             f' · uses: {mode(cid)} · <a href="{E(understanding)}">Understanding {cid}</a></p>',
             f"<h5>What to test and why</h5><p>{E(intent)}</p>",
             "<h5>Steps</h5><ol>" + "".join(f"<li>{E(s)}</li>" for s in steps) + "</ol>",
             f"<h5>What pass and fail look like</h5><p>{E(rule)}</p>"]
    if prop:
        source = ("a browser check" if prop.get("source") == "automated" else "a model reviewing the screenshots and data")
        verdict = {"fail": "fail", "pass": "pass", "not_applicable": "not applicable"}[prop["proposed"]]
        parts.append(f'<h5>What the tool proposed</h5><p class="prop"><strong>{verdict}</strong>, '
                     f'{E(prop.get("confidence", ""))} confidence, from {source}. {E(prop.get("rationale", ""))}</p>')
        if prop.get("element"):
            parts.append(f'<p>Element: {E(prop["element"])}</p>')
        pages = prop.get("pages") or []
        if pages:
            shown = pages[:6]
            parts.append("<p>Pages: " + ", ".join(_link(origin, p) for p in shown)
                         + (f" and {len(pages) - len(shown)} more" if len(pages) > len(shown) else "") + "</p>")
        if prop.get("states"):
            parts.append(f'<p>Scripted states: {E(", ".join(prop["states"][:6]))}</p>')
        ev = _evidence(prop.get("evidence"), out)
        if ev:
            parts.append("<h5>The tool’s evidence</h5>" + ev)
        if prop.get("source") == "automated":
            rows = _rows(cid, check_rows)
            if rows:
                lis = "".join(
                    f'<li><label><input type="checkbox" data-item="{cid}" data-field="fp" '
                    f'data-check="{E(check)}" data-page="{E(page)}"> {E(check)} on {_link(origin, page)}'
                    f' ({E(", ".join(sorted(b for b in v["browsers"] if b)))})'
                    + (f': {E("; ".join(v["elements"][:3]))}' if v["elements"] else "") + "</label></li>"
                    for (check, page), v in rows)
                parts.append(f'<details class="fp"><summary>{len(rows)} failing check and page pairs; tick any that are '
                             f'false positives</summary><ul>{lis}</ul></details>')
    if r.get("leads"):
        parts.append("<h5>Leads from the tool</h5><ul>" + "".join(f"<li>{E(x)}</li>" for x in r["leads"][:8]) + "</ul>")
    if r.get("transcripts"):
        parts.append('<p class="muted">Transcripts, ' + E(transcript.LABEL.rstrip(".")) + ": " +
                     ", ".join(f'<a href="{E(x["txt"])}">{E(x["label"])}</a>' for x in r["transcripts"]) + ".</p>")
    if (out / "judgment" / f"{cid}.md").is_file():
        parts.append(f'<p class="muted">Everything the tool captured: <a href="judgment/{cid}.md">judgment/{cid}.md</a></p>')
    parts.append(_fill(cid, i["kind"]))
    parts.append("</article>")
    return "\n".join(parts)


def _precision(c, origin, model):
    cid = c["id"]
    radios = "".join(
        f'<label class="opt"><input type="radio" name="p-{E(cid)}" value="{v}" data-precision="{E(cid)}" '
        f'data-field="verdict"> {E(t)}</label>' for v, t in PRECISION_VERDICTS)
    pages = c.get("pages") or []
    said = model.get(cid)
    return f"""<article class="item" id="p-{E(cid)}">
<h3 class="ph">{E(c["title"])}</h3>
<p class="kind">{E(c["severity"])} · {E(c["source"])} · {E(c["rule"])} · <code>{E(cid)}</code></p>
{f'<p class="muted">Tool confidence: {E(c["confidence"])} ({E(c.get("confidence_reason") or "")})</p>' if c.get("confidence") else ""}
<p>{E(c.get("consequence") or "")}</p>
<p>First page: {_link(origin, pages[0]) if pages else "none"}{f" and {len(pages) - 1} more" if len(pages) > 1 else ""}
{f" · element: <code>{E(str(c['sample'])[:120])}</code>" if c.get("sample") else ""}</p>
{_evidence(c.get("evidence"), None)}
{f'<p class="muted">Classified earlier by {"the model" if said.get("classified_by") in (None, "", "model") else E(said["classified_by"])} as {E(said.get("verdict", "").replace("_", " "))}. {E(said.get("note") or "")}</p>' if said else ""}
<fieldset class="fill"><legend>Is this a real defect?</legend><div class="opts">{radios}</div>
<label for="pn-{E(cid)}">Note</label><textarea id="pn-{E(cid)}" rows="2" data-precision="{E(cid)}" data-field="note"></textarea>
</fieldset></article>"""


def _document(d):
    """One sampled document: open the local copy and say whether each failure the checker reported is right."""
    did = d["id"]
    radios = "".join(
        f'<label class="opt"><input type="radio" name="p-{E(did)}" value="{v}" data-precision="{E(did)}" '
        f'data-field="verdict"> {E(t)}</label>' for v, t in DOCUMENT_VERDICTS)
    fails = "".join(f"<li><strong>{E(k)}</strong>: {E(v)}</li>" for k, v in d["failures"].items())
    return f"""<article class="item" id="p-{E(did)}">
<h3 class="ph">{E(unquote(Path(urlsplit(d["url"]).path).name) or d["url"])}</h3>
<p class="kind">{E(d["type"])} · sampled for <code>{E(d["check"])}</code> · <code>{E(did)}</code></p>
<p>Open the <a href="{E(d["file"] or d["url"])}">local copy</a> (found at <code>{E(d["url"])}</code>) in Acrobat or the file's own application. The checker reported:</p>
<ul>{fails}</ul>
<p class="muted">In Acrobat, File, Properties shows the title, language and whether the file is tagged; the Tags panel shows the structure and each figure's alternative text; Accessibility, Full Check reads the rest.</p>
<fieldset class="fill"><legend>Is the checker right about every failure listed?</legend><div class="opts">{radios}</div>
<label for="pn-{E(did)}">Note: which failure is wrong, if any</label><textarea id="pn-{E(did)}" rows="2" data-precision="{E(did)}" data-field="note"></textarea>
</fieldset></article>"""


def _tokens():
    text = TEMPLATE.read_text()
    m = re.search(r":root \{.*?\n\}", text, re.S)
    return m[0] if m else ""


CSS = """
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
html { scroll-padding-top: 64px; }
body { background: var(--color-surface); color: var(--color-text); font-family: var(--font-sans);
  font-size: 1rem; line-height: 1.55; }
a { color: var(--color-secondary); text-underline-offset: 2px; overflow-wrap: anywhere; }
:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
code { font-family: var(--font-mono); font-size: 0.9em; overflow-wrap: anywhere; }
.skip { position: absolute; left: var(--space-md); top: -100px; background: var(--color-surface);
  color: var(--color-primary); padding: var(--space-sm) var(--space-md); z-index: 20; font-weight: 600; }
.skip:focus { top: var(--space-md); }
.page { max-width: 8.5in; margin: 0 auto; }
header { background: var(--color-primary); color: #FFFFFF; padding: var(--space-xl) var(--space-xxl); }
header h1 { font-size: 2rem; line-height: 1.15; margin: 0 0 var(--space-sm); overflow-wrap: anywhere; }
header p { margin: 0; }
main { padding: var(--space-lg) var(--space-xxl) var(--space-xxl); }
h2 { font-size: var(--font-h2-size); color: var(--color-primary); margin: var(--space-xl) 0 var(--space-md); }
h3 { font-size: var(--font-h3-size); margin: var(--space-xl) 0 var(--space-sm); color: var(--color-text-strong);
  border-bottom: 2px solid var(--color-primary); padding-bottom: var(--space-xs); overflow-wrap: anywhere; }
h4, h3.ph { font-size: 1.0625rem; border: 0; padding: 0; margin: 0 0 var(--space-xs); color: var(--color-text-strong); }
h5 { font-size: var(--font-body-sm-size); text-transform: uppercase; letter-spacing: var(--font-label-tracking);
  color: var(--color-text-soft); margin: var(--space-md) 0 var(--space-xs); }
.muted, .kind { color: var(--color-text-muted); font-size: var(--font-body-sm-size); }
.lvl { font-weight: 400; color: var(--color-text-muted); font-size: var(--font-body-sm-size); }
.box { background: var(--color-tint-blue); border-radius: var(--rounded-md); padding: var(--space-md) var(--space-lg); }
.who { display: flex; flex-wrap: wrap; gap: var(--space-md); margin: var(--space-md) 0; }
.who label, .fill label { display: block; font-weight: 600; font-size: var(--font-body-sm-size); }
input[type=text], input[type=date], textarea, select { font: inherit; padding: var(--space-xs) var(--space-sm);
  border: 1px solid var(--color-text-muted); border-radius: var(--rounded-sm); max-width: 100%; }
textarea { width: 100%; }
.item { overflow-wrap: anywhere; border: 1px solid var(--color-border); border-radius: var(--rounded-md); padding: var(--space-md) var(--space-lg);
  margin: 0 0 var(--space-md); }
.item[data-done="true"] { border-left: 6px solid var(--status-pass); }
.prop { background: var(--color-surface-alt); padding: var(--space-sm) var(--space-md); border-radius: var(--rounded-sm); }
.fill { border: 0; border-top: 1px solid var(--color-border); margin: var(--space-md) 0 0; padding: var(--space-md) 0 0; min-width: 0; }
.fill legend { font-weight: 600; padding: 0; }
.opts { display: flex; flex-wrap: wrap; gap: var(--space-xs) var(--space-md); margin: var(--space-sm) 0; }
.opt { font-weight: 400 !important; font-size: 1rem !important; display: inline-flex !important; gap: var(--space-xs); align-items: center; }
.sev { margin: 0 0 var(--space-sm); }
.shots { list-style: none; padding: 0; display: flex; flex-wrap: wrap; gap: var(--space-sm); }
.shots img { display: block; max-width: 160px; max-height: 120px; border: 1px solid var(--color-border); }
.files { font-size: var(--font-body-sm-size); }
.fp ul { font-size: var(--font-body-sm-size); padding-left: var(--space-md); list-style: none; }
.pages { font-size: var(--font-body-sm-size); }
.bar { position: sticky; top: 0; z-index: 10; background: var(--color-surface); border-bottom: 1px solid var(--color-border);
  padding: var(--space-sm) var(--space-xxl); display: flex; flex-wrap: wrap; gap: var(--space-sm) var(--space-lg); align-items: center; }
.bar p { margin: 0; }
button { font: inherit; font-weight: 600; background: var(--color-primary); color: #FFFFFF; border: 0;
  border-radius: var(--rounded-sm); padding: var(--space-sm) var(--space-md); cursor: pointer; }
@media (max-width: 640px) {
  header, main, .bar { padding-left: var(--space-md); padding-right: var(--space-md); }
  .item { padding: var(--space-md); }
}
@page { size: Letter portrait; margin: 0.6in; }
@media print {
  html { font-size: 12px; }
  .bar, .skip, button { display: none !important; }
  header { background: none; color: var(--color-text-strong); padding: 0 0 var(--space-md); }
  main { padding: 0; }
  .item { break-inside: avoid; }
  h2, h3, h4, h5 { break-after: avoid; }
}
"""

SCRIPT = r"""
(function () {
  var KEY = document.body.dataset.key;
  var state = {reviewer: "", date: "", criteria: {}, precision: {}};
  try { var saved = JSON.parse(localStorage.getItem(KEY) || "null"); if (saved) state = saved; } catch (e) {}
  state.criteria = state.criteria || {}; state.precision = state.precision || {};
  function save() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} progress(); }
  function slot(el) {
    if (el.dataset.item) return state.criteria[el.dataset.item] = state.criteria[el.dataset.item] || {};
    return state.precision[el.dataset.precision] = state.precision[el.dataset.precision] || {};
  }
  function sev(cid) {
    var box = document.querySelector('[data-sev="' + cid + '"]');
    if (box) box.hidden = !(state.criteria[cid] && state.criteria[cid].verdict === "fail");
  }
  function progress() {
    var items = document.querySelectorAll("article.item"), done = 0;
    items.forEach(function (a) {
      var id = a.id.slice(2), s = a.id[0] === "c" ? state.criteria[id] : state.precision[id];
      var ok = !!(s && s.verdict); a.dataset.done = ok; if (ok) done++;
    });
    document.getElementById("done").textContent = done + " of " + items.length + " answered";
  }
  document.getElementById("reviewer").value = state.reviewer || "";
  document.getElementById("date").value = state.date || new Date().toISOString().slice(0, 10);
  state.date = document.getElementById("date").value;
  ["reviewer", "date"].forEach(function (k) {
    document.getElementById(k).addEventListener("input", function (e) { state[k] = e.target.value; save(); });
  });
  document.querySelectorAll("[data-field]").forEach(function (el) {
    var s = el.dataset.item ? state.criteria[el.dataset.item] : state.precision[el.dataset.precision];
    if (s) {
      if (el.type === "radio") el.checked = s[el.dataset.field] === el.value;
      else if (el.type === "checkbox") el.checked = (s.false_positives || []).some(function (f) {
        return f.check === el.dataset.check && f.page === el.dataset.page; });
      else el.value = s[el.dataset.field] || "";
    }
    el.addEventListener(el.tagName === "TEXTAREA" ? "input" : "change", function () {
      var s = slot(el);
      if (el.type === "checkbox") {
        s.false_positives = (s.false_positives || []).filter(function (f) {
          return !(f.check === el.dataset.check && f.page === el.dataset.page); });
        if (el.checked) s.false_positives.push({check: el.dataset.check, page: el.dataset.page});
      } else s[el.dataset.field] = el.value;
      if (el.dataset.item) sev(el.dataset.item);
      save();
    });
    if (el.dataset.item) sev(el.dataset.item);
  });
  document.querySelectorAll("article[data-kind]").forEach(function (a) {
    var s = state.criteria[a.id.slice(2)]; if (s) s.proposed = a.dataset.proposed || null;
  });
  document.getElementById("download").addEventListener("click", function () {
    document.querySelectorAll("article[data-kind]").forEach(function (a) {
      var s = state.criteria[a.id.slice(2)]; if (s) s.proposed = a.dataset.proposed || null; });
    var out = {format: document.body.dataset.format, site: document.body.dataset.site,
               run_date: document.body.dataset.run, reviewer: state.reviewer, date: state.date,
               criteria: state.criteria, precision: state.precision};
    var blob = new Blob([JSON.stringify(out, null, 1)], {type: "application/json"});
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = "answers.json";
    document.body.appendChild(a); a.click(); a.remove();
  });
  window.addEventListener("beforeprint", function () {
    document.querySelectorAll("details").forEach(function (d) { d.open = true; }); });
  progress();
})();
"""


def render(report, out, check_rows=(), precision=()):
    """The guide's HTML. `out` is the run folder; evidence links are relative to it."""
    import judge
    out = Path(out)
    work = items(report)
    # The causes the tool trusts least come first: they are the likeliest false positives.
    rank = {"low": 0, "medium": 1, "high": 2}
    sample = sorted(precision_items(report), key=lambda c: rank.get(c.get("confidence"), 1))
    docs = (report.get("documents") or {}).get("sample") or []
    minutes, kinds = estimate(work, sample, docs)
    origin = _origin(report)
    model = {p["id"]: p for p in precision or [] if p.get("id")}
    groups = group_by_page(work)
    reps = report.get("representatives", [])
    toc, body = [], []
    for n, (page, group) in enumerate(groups, 1):
        anchor = f"g-{n}"
        if page:
            title = f"Page {n}: {page}"
            intro = f"<p>Open {_link(origin, page)} once and work through these {len(group)} checks on it.</p>"
        else:
            title = f"Page {n}: across the sampled pages"
            intro = ("<p>These checks apply to the whole site. Open each page below once and run every check in this "
                     "section on it before moving on; the tool sampled one or two pages per template.</p>"
                     '<ul class="pages">' + "".join(
                         f"<li>{E(r['template'])}: {_link(origin, r['path'])}</li>" for r in reps) + "</ul>")
        toc.append(f'<li><a href="#{anchor}">{E(title)}</a> ({len(group)})</li>')
        body.append(f'<section aria-labelledby="{anchor}"><h3 id="{anchor}">{E(title)}</h3>{intro}'
                    + "".join(_item(i, origin, out, check_rows, judge.GUIDE) for i in group) + "</section>")
    prec = "".join(_precision(c, origin, model) for c in sample)
    site, run_date = report.get("site", ""), report.get("run_date", "")
    key = f"a11y-guide:{site}:{run_date}"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Accessibility review guide</title>
<style>
{_tokens()}
{CSS}
</style>
</head>
<body data-key="{E(key)}" data-format="{FORMAT}" data-site="{E(site)}" data-run="{E(run_date)}">
<a class="skip" href="#main">Skip to the guide</a>
<div class="page">
<header>
<h1>Accessibility review guide: {E(site)}</h1>
<p>WCAG 2.1 Level AA · run of {E(run_date)} · {len(work)} criteria and {len(sample)} findings to check</p>
</header>
<div class="bar" role="region" aria-label="Progress">
<p id="done" aria-live="polite">0 of {len(work) + len(sample) + len(docs)} answered</p>
<button type="button" id="download">Download answers</button>
</div>
<main id="main">
<h2>How to use this guide</h2>
<div class="box">
<p>An automated tool tested this site. It decided what it could and left the rest for a person: {kinds['confirm']} criteria where it proposes a verdict that you confirm or override, and {kinds['decide']} it could not decide. At the end, {len(sample)} of the tool's findings ask whether they are real defects.</p>
<p><strong>Time:</strong> about {_hours(minutes)}, at {MINUTES['confirm']} minutes per proposal, {MINUTES['decide']} per open criterion, {MINUTES['precision']} per finding{f" and {MINUTES['document']} per document" if docs else ""}.</p>
<p><strong>You need:</strong> a desktop browser (Chrome, Firefox or Safari); a screen reader, VoiceOver on a Mac (Command+F5) or NVDA on Windows; browser zoom (Command or Ctrl and +) to reach 200%; the browser's responsive mode to set a 320 pixel wide window; optionally a colour contrast picker.</p>
<p><strong>The links</strong> open the local copy of the site the tool tested; it must be running on this computer. Evidence images open from the run folder, so keep this file in it.</p>
<p><strong>How it works:</strong> the work is grouped by page, so open each page once and answer every check under it. For each check, read what to test, follow the steps, compare with what pass and fail look like, and record Pass, Fail, Not applicable or Can't tell, with a note. Give a severity for each fail. Your answers save in this browser as you go. When you finish, or to hand over part way, press <strong>Download answers</strong> and send the file to whoever ran the tool; they run <code>guide_answers.py</code> to add it to the report.</p>
</div>
<div class="who">
<div><label for="reviewer">Your name</label><input type="text" id="reviewer" autocomplete="name"></div>
<div><label for="date">Date of review</label><input type="date" id="date"></div>
</div>
<h2>Pages</h2>
<ol>{"".join(toc)}<li><a href="#precision">Check the tool's findings</a> ({len(sample)})</li>{f'<li><a href="#documents">Check the document checker</a> ({len(docs)})</li>' if docs else ""}</ol>
{"".join(body)}
<section aria-labelledby="precision"><h2 id="precision">Check the tool's findings</h2>
<p>These {len(sample)} defects the tool reported were picked at random across its sources, and are listed with the ones the tool trusts least first. For each, open the page, find the element and say whether it is a real defect. Your answers tell the client how far to trust the rest of the list; a false positive is set aside from the report.</p>
{prec}</section>
{f'''<section aria-labelledby="documents"><h2 id="documents">Check the document checker</h2>
<p>The tool checked every linked document. These {len(docs)} failed at least one check and were picked one per kind of failure in turn. For each, open the file and say whether the checker was right. This measures the checker's accuracy only; the report lists every document either way.</p>
{"".join(_document(d) for d in docs)}</section>''' if docs else ""}
</main>
</div>
<script>{SCRIPT}</script>
</body>
</html>
"""


def write(report, out, check_rows=(), precision=()):
    path = Path(out) / FILE
    path.write_text(render(report, out, check_rows, precision))
    return path
