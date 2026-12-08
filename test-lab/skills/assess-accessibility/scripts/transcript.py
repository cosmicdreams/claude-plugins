#!/usr/bin/env python3
"""A text transcript of what the browser exposes to assistive technology, per sampled page-state.

    python3 transcript.py <run folder or checks folder>

Reads each evidence folder's `aria-snapshot.txt` (Playwright's ARIA snapshot of the page, the same
computation semantics.mjs uses) and `evidence.json` (landmarks, headings, links, live regions and the
interaction trace) and writes `transcript.txt` and `transcript.json` beside them. Without a snapshot
(a run made before it was kept) the outline is built from evidence.json alone and says so.

This is not a recording of a screen reader. Every transcript carries LABEL.
"""
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

LABEL = "What the browser exposes to assistive technology; not recorded from a screen reader."
SPOKEN_LABEL = "Simulated reading of the page's accessibility data, not recorded from a screen reader."

LANDMARKS = {"banner", "navigation", "main", "contentinfo", "complementary", "search", "region", "form"}
FORM_ROLES = {"textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "slider", "spinbutton", "listbox"}
TEXT_ROLES = {"text", "paragraph", "strong", "emphasis", "listitem", "cell", "code", "time", "blockquote", "caption",
              "generic", "mark", "deletion", "insertion", "subscript", "superscript", "term", "definition"}
STATES = ("checked", "disabled", "expanded", "pressed", "selected", "required", "invalid")
HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
TAG_LANDMARK = {"header": "banner", "nav": "navigation", "main": "main", "footer": "contentinfo",
                "aside": "complementary", "section": "region", "form": "form"}

_LINE = re.compile(r'^(?P<indent> *)- (?P<body>.*)$')
_ROLE = re.compile(r'^(?P<role>[\w/-]+)(?: (?P<name>"(?:[^"\\]|\\.)*"))?(?P<attrs>(?: \[[^\]]*\])*)(?P<rest>:.*|:)?$')


def parse_snapshot(text):
    """Playwright's ARIA snapshot (YAML-like) as a list of nodes in reading order, each with its depth."""
    nodes = []
    for raw in (text or "").splitlines():
        m = _LINE.match(raw)
        if not m:
            continue
        body = m["body"]
        # YAML quotes a whole line that holds a colon: - 'button "Terminal: A"'.
        quoted = re.match(r"^'(.*)'(:?)$", body)
        if quoted:
            body = quoted[1].replace("''", "'") + quoted[2]
        depth = len(m["indent"]) // 2
        if body.startswith("/"):
            prop, _, value = body.partition(":")
            if nodes and prop == "/url":
                nodes[-1]["url"] = value.strip()
            continue
        r = _ROLE.match(body)
        if not r:
            nodes.append({"role": "text", "name": "", "value": body.strip(), "attrs": {}, "depth": depth})
            continue
        attrs = {}
        for a in re.findall(r"\[([^\]]*)\]", r["attrs"] or ""):
            k, _, v = a.partition("=")
            attrs[k.strip()] = v.strip() or True
        rest = _clean((r["rest"] or "")[1:]) if r["rest"] else ""
        name = ""
        if r["name"]:
            try:
                name = json.loads(r["name"])
            except ValueError:
                name = r["name"][1:-1]
        name = _clean(name)
        nodes.append({"role": r["role"], "name": name, "value": rest, "attrs": attrs, "depth": depth})
    return nodes


def _clean(text):
    """One line of text, without icon-font and other invisible characters a screen reader does not speak."""
    return " ".join("".join(c for c in str(text or "") if unicodedata.category(c) not in ("Co", "Cf", "Cc")).split())


def _words(text, limit=200):
    return _clean(text)[:limit]


def _fallback(evidence):
    """The same node list from evidence.json alone, in the order of the lists it keeps."""
    nodes = []
    for lm in evidence.get("landmarks") or []:
        role = lm.get("role") or TAG_LANDMARK.get(lm.get("tag"))
        if role in LANDMARKS:
            nodes.append({"role": role, "name": _words(lm.get("name")), "value": "", "attrs": {}, "depth": 0})
    for h in evidence.get("headings") or []:
        nodes.append({"role": "heading", "name": _words(h.get("text")), "value": "", "depth": 1,
                      "attrs": {"level": str(h.get("level") or "")}})
    for link in evidence.get("links") or []:
        nodes.append({"role": "link", "name": _words(link.get("name") or link.get("text")), "value": "", "depth": 1,
                      "attrs": {}, "url": link.get("href") or ""})
    for c in evidence.get("repeatedComponents") or []:
        role = ("button" if c.get("tag") == "button" or c.get("role") == "button"
                else "combobox" if c.get("tag") == "select" else "textbox" if c.get("tag") in ("input", "textarea") else None)
        if role:
            nodes.append({"role": role, "name": _words(c.get("label")), "value": "", "attrs": {}, "depth": 1})
    return nodes


def _step_text(trace, step):
    if not step or step > len(trace or []):
        return "the page loaded"
    entry = (trace[step - 1] or {}).get("step") or {}
    for action, value in entry.items():
        if isinstance(value, dict):
            return (f"fill {value.get('selector')} with \"{value.get('value')}\"" if action == "fill"
                    else f"press {value.get('key')} in {value.get('selector')}")
        return f"{action} {value}"
    return f"step {step}"


def live_events(evidence):
    """Text that changed inside a live region (announced) or after an interaction outside one (silent)."""
    status, trace = evidence.get("status") or {}, evidence.get("stateTrace") or []
    announced = [{"kind": "announced", "step": c.get("step") or 0, "after": _step_text(trace, c.get("step") or 0),
                  "region": c.get("role") or (f"aria-live={c.get('live')}" if c.get("live") else "live region"),
                  "text": _words(c.get("text"))} for c in status.get("changes") or [] if _words(c.get("text"))]
    heard = {e["text"].lower() for e in announced}
    groups = {}
    for s in status.get("silent") or []:
        if s.get("step") and s.get("visible") and _words(s.get("text")).lower() not in heard:
            groups.setdefault(s["step"], []).append(s)
    # Results usually arrive as several blocks at once: one event per step, naming the first and how many.
    silent = [{"kind": "silent", "step": step, "after": _step_text(trace, step), "blocks": len(items),
               "element": f"{items[0].get('tag')}#{items[0]['id']}" if items[0].get("id") else items[0].get("tag"),
               "text": _words(items[0].get("text"), 120)} for step, items in sorted(groups.items())]
    return announced, silent


def build(snapshot, evidence, identity=None):
    """The transcript document from an ARIA snapshot (text or None) and an evidence.json dict."""
    nodes = parse_snapshot(snapshot) if snapshot else []
    from_snapshot = bool(nodes)
    if not from_snapshot:
        nodes = _fallback(evidence)
    landmarks = [{"role": n["role"], "name": n["name"]} for n in nodes
                 if n["role"] in LANDMARKS and (n["role"] not in ("region", "form") or n["name"])]
    headings = [{"level": int(n["attrs"]["level"]) if str(n["attrs"].get("level", "")).isdigit() else None, "name": n["name"]}
                for n in nodes if n["role"] == "heading"]
    skipped, previous = [], None
    for h in headings:
        if previous and h["level"] and h["level"] > previous["level"] + 1:
            skipped.append({"from": previous["level"], "to": h["level"], "heading": h["name"]})
        if h["level"]:
            previous = h
    link_nodes = [n for n in nodes if n["role"] == "link"]
    by_name = {}
    for n in link_nodes:
        if n["name"]:
            by_name.setdefault(n["name"].lower(), {"name": n["name"], "count": 0, "targets": set()})
            by_name[n["name"].lower()]["count"] += 1
            by_name[n["name"].lower()]["targets"].add(n.get("url", ""))
    duplicates = sorted(({"name": d["name"], "count": d["count"], "targets": len(d["targets"])}
                         for d in by_name.values() if len(d["targets"]) > 1), key=lambda d: (-d["count"], d["name"]))
    controls = [{"role": n["role"], "name": n["name"], "value": n["value"],
                 "states": sorted(k for k in n["attrs"] if k in STATES)} for n in nodes if n["role"] in FORM_ROLES]
    buttons = [n for n in nodes if n["role"] == "button"]
    announced, silent = live_events(evidence)
    after_load = [e for e in announced if e["step"] > 0]
    regions = [{"role": r.get("role"), "live": r.get("live"), "text": _words(r.get("text"))}
               for r in (evidence.get("status") or {}).get("regions") or []]
    leads = {}
    if skipped:
        shown = "; ".join(f"h{s['from']} to h{s['to']} before \"{s['heading']}\"" for s in skipped[:3])
        text = (f"The heading outline skips a level ({shown}): a lead for a person to check that the structure "
                "shown matches the markup")
        leads["1.3.1"] = leads["2.4.6"] = [text]
    status_leads = []
    if after_load:
        status_leads.append("A live region changed after an interaction: a proposed pass lead for 4.1.3, "
                            "which a person confirms is the right message")
    if silent:
        status_leads.append("Text appeared after an interaction with no live region: a lead for 4.1.3, a person decides")
    if status_leads:
        leads["4.1.3"] = status_leads
    doc = {
        "label": LABEL,
        **(identity or {}),
        "source": "aria-snapshot" if from_snapshot else "evidence.json only (no ARIA snapshot was kept)",
        "title": evidence.get("title") or "",
        "landmarks": landmarks,
        "headings": {"items": headings, "skipped_levels": skipped,
                     "h1": sum(h["level"] == 1 for h in headings)},
        "links": {"count": len(link_nodes), "empty": sum(not n["name"] for n in link_nodes),
                  "duplicate_names": duplicates},
        "controls": controls,
        "buttons": {"count": len(buttons), "unnamed": sum(not b["name"] for b in buttons)},
        "live": {"regions": regions, "events": announced + silent,
                 "announced_after_interaction": len(after_load), "silent_after_interaction": len(silent)},
        "leads": leads,
    }
    doc["reading_order"] = reading_order(nodes) if from_snapshot else []
    return doc


def _state_words(node):
    return [{"expanded": "expanded", "pressed": "pressed", "checked": "checked", "selected": "selected",
             "disabled": "disabled", "required": "required", "invalid": "invalid"}[k] for k in STATES if k in node["attrs"]]


def reading_order(nodes):
    """One line per thing a screen reader would reach, in order."""
    lines, owners = [], []
    for n in nodes:
        role, name, value = n["role"], n["name"], n["value"]
        # Text inside a link, button or heading repeats the name the control already speaks.
        while owners and owners[-1][0] >= n["depth"]:
            owners.pop()
        if role in TEXT_ROLES and owners and _words(value or name) in owners[-1][1]:
            continue
        if role in ("link", "button", "heading", "tab", "menuitem") and name:
            owners.append((n["depth"], name))
        states = ", ".join(_state_words(n))
        tail = (", " + states) if states else ""
        if role in LANDMARKS:
            if role in ("region", "form") and not name:
                continue
            lines.append(f"{role} landmark" + (f", {name}" if name else ""))
        elif role == "heading":
            lines.append(f"heading level {n['attrs'].get('level', '?')}, {name or '(no name)'}")
        elif role == "link":
            lines.append(f"link, {name or '(no name)'}")
        elif role == "button":
            lines.append(f"button, {name or '(no name)'}{tail}")
        elif role in FORM_ROLES:
            lines.append(f"{role}, {name or '(no name)'}" + (f", value {_words(value, 80)}" if value else "") + tail)
        elif role == "img":
            lines.append(f"image, {name or '(no name)'}")
        elif role in ("alert", "status", "log"):
            lines.append(f"{role}, {_words(value or name)}" if (value or name) else f"{role}, empty")
        elif role in ("list", "table", "grid", "tablist", "menu", "dialog"):
            lines.append(role + (f", {name}" if name else ""))
        elif role in ("tab", "menuitem", "option", "columnheader", "rowheader"):
            lines.append(f"{role.replace('columnheader', 'column header').replace('rowheader', 'row header')}, "
                         f"{name or _words(value) or '(no name)'}{tail}")
        elif role in TEXT_ROLES and (value or name):
            lines.append(_words(value or name))
        elif role not in TEXT_ROLES and role not in ("row", "rowgroup", "separator", "group") and (name or value):
            lines.append(f"{role}, {_words(name or value)}")
    return lines


def render_text(doc):
    out = [doc["label"].upper(), "", ]
    where = " ".join(x for x in (doc.get("page"), f"[{doc['state']}]" if doc.get("state") else "",
                                 f"in {doc['browser']}" if doc.get("browser") else "") if x)
    if where:
        out.append(f"Page: {where}")
    out.append(f"Page title: {doc['title'] or '(none)'}")
    if doc["source"] != "aria-snapshot":
        out.append(f"Built from: {doc['source']}")
    lm = doc["landmarks"]
    out.append(f"Landmarks ({len(lm)}): " + ("; ".join(l["role"] + (f' "{l["name"]}"' if l["name"] else "") for l in lm) or "none"))
    h = doc["headings"]
    out.append(f"Headings ({len(h['items'])}, {h['h1']} at level 1):" + ("" if h["items"] else " none"))
    out += [f"  {'  ' * max((x['level'] or 1) - 1, 0)}h{x['level']} {x['name'] or '(no name)'}" for x in h["items"][:60]]
    if len(h["items"]) > 60:
        out.append(f"  and {len(h['items']) - 60} more in transcript.json")
    out += [f"  Skipped level: h{s['from']} to h{s['to']} before \"{s['heading']}\" (a lead for 1.3.1 and 2.4.6)"
            for s in h["skipped_levels"]]
    lk = doc["links"]
    out.append(f"Links: {lk['count']}; with no name: {lk['empty']}; same name, different targets: "
               + ("; ".join(f"\"{d['name']}\" x{d['count']} ({d['targets']} targets)" for d in lk["duplicate_names"][:10]) or "none"))
    out.append(f"Buttons: {doc['buttons']['count']}; with no name: {doc['buttons']['unnamed']}")
    out.append(f"Form controls ({len(doc['controls'])}):" + ("" if doc["controls"] else " none"))
    out += [f"  {c['role']}, {c['name'] or '(no name)'}" + (", " + ", ".join(c["states"]) if c["states"] else "")
            for c in doc["controls"][:40]]
    live = doc["live"]
    out.append(f"Live regions on the page ({len(live['regions'])}):" + ("" if live["regions"] else " none"))
    out += [f"  {r['role'] or 'aria-live=' + str(r['live'])}: {r['text'][:80] or '(empty)'}" for r in live["regions"][:10]]
    after = [e for e in live["events"] if e["step"] > 0]
    out.append("Changes after an interaction:" + ("" if after else " none observed"))
    for e in after:
        if e["kind"] == "announced":
            out.append(f"  After {e['after']}: \"{e['text'][:120]}\" changed in {e['region']}: announced "
                       "(4.1.3 proposed pass lead)")
        else:
            more = f" and {e['blocks'] - 1} more blocks" if e.get("blocks", 1) > 1 else ""
            out.append(f"  After {e['after']}: \"{e['text'][:120]}\"{more} appeared in {e['element']} with no live region: "
                       "not announced (4.1.3 lead, a person decides)")
    if doc["reading_order"]:
        out += ["", "Reading order:"] + [f"  {line}" for line in doc["reading_order"]]
    return "\n".join(out) + "\n"


def _trim(text, limit=60):
    """The start of a text, cut at a word."""
    text = _clean(text)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."


def speech_text(doc, limit=8):
    """What the audio version speaks: the label, then the summary a listener can follow, never the whole page."""
    parts = [SPOKEN_LABEL, f"Page title: {doc['title'] or 'none'}."]
    lm = doc["landmarks"]
    if lm:
        parts.append("Landmarks: " + ", ".join(l["role"] + (f" {l['name']}" if l["name"] else "") for l in lm[:limit]) + ".")
    items = doc["headings"]["items"]
    if items:
        # Repeated headings (one per card) are said once, with the number of headings in all.
        seen, said = set(), []
        for x in items:
            if (x["level"], x["name"]) not in seen:
                seen.add((x["level"], x["name"]))
                said.append(x)
        parts.append(f"{len(items)} headings.")
        parts += [f"Heading level {x['level']}: {x['name'].rstrip(':')}." for x in said[:limit]]
        if len(said) > limit:
            parts.append(f"And {len(said) - limit} more different heading{'s' if len(said) - limit != 1 else ''}.")
    for s in doc["headings"]["skipped_levels"][:3]:
        parts.append(f"The outline skips from level {s['from']} to level {s['to']} before {s['heading']}.")
    lk = doc["links"]
    parts.append(f"{lk['count']} links, {lk['empty']} with no name.")
    if doc["controls"]:
        parts.append("Form controls:")
        parts += [f"{c['role']}, {c['name'] or 'no name'}." for c in doc["controls"][:limit]]
    for e in [e for e in doc["live"]["events"] if e["step"] > 0][:5]:
        more = f", and {e['blocks'] - 1} more blocks" if e.get("blocks", 1) > 1 else ""
        parts.append(f"After {e['after']}, " + (f"a live region announced {_trim(e['text'])}." if e["kind"] == "announced"
                     else f"new text appeared starting {_trim(e['text'])}{more}, with no live region to announce it."))
    return "\n".join(parts) + "\n"


def write_folder(folder, identity=None):
    """Write transcript.txt and transcript.json into one evidence folder; None when it holds no evidence.json."""
    folder = Path(folder)
    ev = folder / "evidence.json"
    if not ev.is_file():
        return None
    snap = folder / "aria-snapshot.txt"
    doc = build(snap.read_text() if snap.is_file() else None, json.loads(ev.read_text()), identity)
    (folder / "transcript.txt").write_text(render_text(doc))
    (folder / "transcript.json").write_text(json.dumps(doc, indent=1) + "\n")
    return doc


def write_all(checks_dir):
    """Every page-state's transcript, from the folders run-meta.json lists; returns the index entries."""
    checks_dir = Path(checks_dir)
    meta = json.loads((checks_dir / "run-meta.json").read_text())
    done = []
    for c in meta.get("coverage", []):
        if not c.get("folder"):
            continue
        identity = {"page": c.get("page"), "state": c.get("state"), "browser": c.get("browser"), "template": c.get("template")}
        doc = write_folder(checks_dir / c["folder"], identity)
        if doc:
            done.append({**identity, "folder": c["folder"], "txt": f"{c['folder']}/transcript.txt",
                         "json": f"{c['folder']}/transcript.json"})
    return done


def attach(report, checks_dir, out):
    """Index the written transcripts in report["transcripts"], and give the 1.3.1, 2.4.6 and 4.1.3 rows their
    links and the heading-outline lead. Nothing here changes a status: a transcript is evidence for a person."""
    checks_dir, out = Path(checks_dir), Path(out)
    meta = json.loads((checks_dir / "run-meta.json").read_text()) if (checks_dir / "run-meta.json").is_file() else {}
    items = []
    for c in meta.get("coverage", []):
        path = checks_dir / (c.get("folder") or "_") / "transcript.json"
        if not path.is_file():
            continue
        doc = json.loads(path.read_text())
        rel = lambda name: os.path.relpath(path.parent / name, out)  # noqa: E731
        items.append({"page": c.get("page"), "state": c.get("state"), "browser": c.get("browser"),
                      "template": c.get("template"), "txt": rel("transcript.txt"), "json": rel("transcript.json"),
                      "skipped_heading_levels": len(doc["headings"]["skipped_levels"]),
                      "announced": doc["live"]["announced_after_interaction"],
                      "silent": doc["live"]["silent_after_interaction"]})
    report["transcripts"] = {"label": LABEL, "items": items}
    if not items:
        return

    def pick(flag):
        ranked = sorted(items, key=lambda i: (not flag(i), i["browser"] != "chromium", i["page"] or "", i["state"] or ""))
        return [{"label": f"{i['page']}" + (f" ({i['state']})" if i["state"] else ""), "txt": i["txt"]} for i in ranked[:3]]

    rows = {r["id"]: r for r in report["criteria"]}
    outline = pick(lambda i: i["skipped_heading_levels"])
    live = pick(lambda i: i["announced"] or i["silent"])
    if "1.3.1" in rows:
        rows["1.3.1"]["transcripts"] = outline
    if "4.1.3" in rows:
        rows["4.1.3"]["transcripts"] = live
    skipping = {(i["page"], i["state"]) for i in items if i["skipped_heading_levels"]}
    if skipping:
        lead = (f"The heading outline skips a level on {len(skipping)} sampled page-state{'s' if len(skipping) != 1 else ''}: "
                "a lead for a person to check that the structure shown matches the markup (see the transcripts)")
        for cid in ("1.3.1", "2.4.6"):
            if cid in rows:
                rows[cid]["leads"] = rows[cid]["leads"] + [lead]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        sys.exit(__doc__)
    root = Path(argv[0])
    checks = root / "checks" if (root / "checks" / "run-meta.json").is_file() else root
    if not (checks / "run-meta.json").is_file():
        sys.exit(f"transcript: no run-meta.json in {checks}")
    done = write_all(checks)
    print(f"wrote {len(done)} transcripts under {checks}")


if __name__ == "__main__":
    main()
