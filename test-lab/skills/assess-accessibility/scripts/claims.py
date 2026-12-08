"""The claim ledger: every number or fact the report prints in its key places is a typed claim.

A claim is {id, text, kind, value, source, where}. The renderer takes the text it prints from the
claim, so the report cannot say something its claim does not. `verify(report, run)` evaluates each
claim's source afresh, from the lists in report.json and from the run's own data (the crawled URLs,
the raw axe rows, the browser-check rows, the Jira findings), never from the printed value, and
returns the claims that do not match. assess.py refuses to write a report with a mismatch.

Kinds: count, verdict, universal ("axe ran on every one"), jira, browser.

A source is a small query:
  {"count": how, "of": ref, "where": {field: value}, "key": field}
    how: items (list length), distinct (distinct values of key, or of the items), distinct_pages
    (distinct paths once the query string and a " (state)" suffix are dropped), variants (distinct
    paths with a query string), sum (sum of key), sum_len (sum of the lengths of key). A key that
    gives lists is flattened.
    ref: a dotted path into report.json, with [field=value] selecting one list item, or run.<name>
    for run data. where: field equals value; {"has": x} means the field is a list containing x;
    "!null" means present and "!empty" non-empty; {"not_in": [a, b]} means any other value. On run.violations, "maps_to" keeps the raw axe
    rows that bear on that criterion and "not_set_aside" drops the rows of causes set aside as false
    positives.
  {"verdict": "criteria"}         the verdict the criterion statuses give
  {"all": "axe_ran"}              axe ran on every crawled URL
  {"browsers": "one_selected" | "all_items", "page": path, "role": role}
                                  browsers whose ARIA snapshot reads show that of a widget
"""
import re
from urllib.parse import urlsplit

STEP = re.compile(r"([A-Za-z_]+)(?:\[([A-Za-z_.]+)=([^\]]*)\])?")


class Ledger:
    """Claims in the order the report makes them. A claim made twice with the same id keeps one entry."""

    def __init__(self):
        self.by_id = {}

    def add(self, cid, value, source, where, kind="count", text=None):
        text = str(value) if text is None else text
        self.by_id[cid] = {"id": cid, "text": text, "kind": kind, "value": value, "source": source, "where": where}
        return text

    def count(self, cid, value, source, where, word=None, kind="count"):
        """A count's printed text: '7' or, with a word, '7 pages'."""
        import assess
        return self.add(cid, value, source, where, kind, assess.n(value, word) if word else str(value))

    @property
    def claims(self):
        return list(self.by_id.values())


def _path(url):
    if "://" in url:
        parts = urlsplit(url)
        url = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return re.sub(r" \([^()]*\)$", "", url)


def _get(obj, field):
    for part in field.split("."):
        obj = obj.get(part) if isinstance(obj, dict) else None
    return obj


def resolve(ref, report, run):
    obj = {"run": run or {}, **report}
    for step in re.findall(r"[^.\[]+(?:\[[^\]]*\])?", ref):
        m = STEP.fullmatch(step)
        if not m:
            raise ValueError(f"bad reference {ref}")
        obj = obj.get(m[1]) if isinstance(obj, dict) else None
        if m[2]:
            obj = next((x for x in obj or [] if str(_get(x, m[2])) == m[3]), None)
        if obj is None:
            raise LookupError(f"{ref}: nothing at {step}")
    return obj


def _keep(item, where):
    for field, want in (where or {}).items():
        got = _get(item, field) if isinstance(item, dict) else None
        if isinstance(want, dict) and "has" in want:
            if want["has"] not in (got or []):
                return False
        elif isinstance(want, dict) and "not_in" in want:
            if got in want["not_in"]:
                return False
        elif want == "!null":
            if got is None:
                return False
        elif want == "!empty":
            if not got:
                return False
        elif got != want:
            return False
    return True


def evaluate(source, report, run):
    if "verdict" in source:
        st = [r["status"] for r in report["criteria"]]
        return ("Does not conform" if "not_compliant" in st else
                "Conformance not established" if {"proposed", "needs_manual_check"} & set(st) else "Conforms")
    if "all" in source:
        return set(run["urls"]) <= set(run["axe_ran"])
    if "browsers" in source:
        return _widget(source, run["check_rows"])
    items = resolve(source["of"], report, run)
    items = [x for x in items if _keep(x, source.get("where"))]
    if "maps_to" in source:
        import assess
        items = [x for x in items if source["maps_to"] in assess.mapped(x)]
    if source.get("not_set_aside"):
        import issues
        aside = {(r, t) for a in report.get("suppressed_causes") or [] for r in a.get("rules") or []
                 for t in str(a.get("target") or "").split("; ")}
        items = [x for x in items if (x["rule"], issues.normalize(x.get("location") or x.get("html") or "")) not in aside]
    how, key = source["count"], source.get("key")
    if how == "items":
        return len(items)
    if how == "sum":
        return sum(_get(x, key) or 0 for x in items)
    if how == "sum_len":
        return sum(len(_get(x, key) or []) for x in items)
    vals = [tuple(_get(x, k) for k in key) if isinstance(key, list) else _get(x, key) for x in items] if key else items
    if any(isinstance(v, list) for v in vals):
        vals = [y for v in vals for y in v or []]
    if how == "distinct":
        return len(set(vals))
    if how == "distinct_pages":
        return len({_path(v).split("?", 1)[0] for v in vals})
    if how == "variants":
        return len({p for p in map(_path, vals) if "?" in p})
    raise ValueError(f"unknown count {how}")


def _widget(source, rows):
    """Browsers whose reads of the widget's items on the page show exactly one selected item
    (one_selected) or every item the fullest browser shows (all_items). Each row reads one item."""
    item = re.compile(r'^- ' + re.escape(source["role"]) + r' "([^"]*)"(.*)$')
    seen = {}
    for row in rows:
        if row.get("check") != "control-name-role-state" or row.get("page") != source["page"] or row.get("state"):
            continue
        import assess
        m = item.match(str(assess._spec(row).get("snapshot") or "").strip())
        if m:
            seen.setdefault(row.get("browser"), {})[m[1]] = "[selected]" in m[2]
    if source["browsers"] == "one_selected":
        return sorted(b for b, v in seen.items() if sum(v.values()) == 1)
    most = max((len(v) for v in seen.values()), default=0)
    return sorted(b for b, v in seen.items() if len(v) == most)


def verify(report, run):
    """Claims whose source, evaluated afresh, does not give the claimed value, as messages."""
    bad = []
    for c in report.get("claims", []):
        try:
            got = evaluate(c["source"], report, run)
        except (LookupError, KeyError, TypeError, ValueError) as e:
            bad.append(f"{c['id']} ({c['where']}): cannot evaluate its source: {e}")
            continue
        if got != c["value"]:
            bad.append(f"{c['id']} ({c['where']}): the report says {c['value']!r} (\"{c['text']}\"), the data gives {got!r}")
        elif c["kind"] in ("count", "jira") and str(c["value"]) not in c["text"]:
            bad.append(f"{c['id']} ({c['where']}): text \"{c['text']}\" does not state {c['value']}")
    return bad


def tally(report):
    out = {}
    for c in report.get("claims", []):
        out[c["kind"]] = out.get(c["kind"], 0) + 1
    return out
