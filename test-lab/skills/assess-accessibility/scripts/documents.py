#!/usr/bin/env python3
"""Check every document discovery found: fetch it from the local DDEV origin, de-duplicate by hash, check it.

  documents.py <run folder> [--project <ddev project root, default .>] [--workers 6] [--refetch]

Reads <run>/discovery/documents.json, fetches each URL from the DDEV origin only (redirects are followed
on the same origin only), caches each file once by SHA-256 under <run>/documents/, and writes
<run>/documents.json: one result per unique file with every URL that served it. PDFs get veraPDF
(PDF/UA-1) when `verapdf` is on PATH, as a lead, and always the built-in structural check (pdf_check.py,
pikepdf through `uv run`). docx and xlsx get standard-library checks. Anything else is listed as
"not checked" with its type. This is an automated structural check, not a full PDF/UA audit.
`assess.py --run <run>` then adds the Documents section to the report.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import ddev_guard  # noqa: E402

LIMIT = "automated structural check, not a full PDF/UA audit"
MAX_BYTES = 200 * 1024 * 1024
SAMPLE = 10
UV = shutil.which("uv") or shutil.which("uv", path="/opt/homebrew/bin:/usr/local/bin")
# One cause per check. A "lead" result is reported under the check but is not a failure.
CHECKS = {
    "untagged": {"title": "PDF is not tagged", "criteria": ["1.3.1"], "severity": "High",
                 "consequence": "Screen readers get no structure: headings, lists, tables and reading order are lost"},
    "no-text": {"title": "No extractable text", "criteria": ["1.1.1", "1.4.5"], "severity": "High",
                "consequence": "The document is an image of text, likely scanned, so a screen reader reads nothing"},
    "encrypted": {"title": "Encryption blocks assistive technology", "criteria": ["4.1.2"], "severity": "High",
                  "consequence": "Assistive technology is not allowed to read the content"},
    "image-alt": {"title": "Images without alternative text", "criteria": ["1.1.1"], "severity": "Medium",
                  "consequence": "Images have no text alternative, so their content is lost to screen reader users"},
    "title": {"title": "No document title shown", "criteria": ["2.4.2"], "severity": "Medium",
              "consequence": "The window or tab shows a file name instead of a title that says what the document is"},
    "lang": {"title": "No document language", "criteria": ["3.1.1"], "severity": "Medium",
             "consequence": "Screen readers cannot pick the right voice and pronunciation"},
    "form-field-name": {"title": "Form fields without names", "criteria": ["4.1.2", "3.3.2"], "severity": "Medium",
                        "consequence": "Screen readers announce form fields without saying what to enter"},
    "headings": {"title": "No headings", "criteria": ["1.3.1", "2.4.6"], "severity": "Low", "lead": True,
                 "consequence": "No heading structure was found; long documents are hard to navigate (a lead to check)"},
    "sheet-names": {"title": "Default sheet names", "criteria": ["2.4.6"], "severity": "Low", "lead": True,
                    "consequence": "Sheets keep names such as Sheet1 that do not say what they hold (a lead to check)"},
    "table-headers": {"title": "No defined tables", "criteria": ["1.3.1"], "severity": "Low", "lead": True,
                      "consequence": "No sheet defines a table with a header row, so header cells may not be announced (a lead to check)"},
    "pdfua": {"title": "PDF/UA-1 rules failed (veraPDF)", "criteria": ["1.3.1"], "severity": "Low", "lead": True,
              "consequence": "veraPDF reports PDF/UA-1 rule failures; the clauses say which (a lead to check)"},
}
NS = {"dc": "http://purl.org/dc/elements/1.1/",
      "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
      "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
      "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
      "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
DECORATIVE = re.compile(rb"decorative[^>]*val=\"1\"")


class SameOrigin(HTTPRedirectHandler):
    def __init__(self, target):
        self.target = target

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not same_origin(newurl, self.target):
            raise HTTPError(req.full_url, code, f"refused redirect off the DDEV origin to {newurl}", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def same_origin(url, target):
    try:
        p, base = urlsplit(url), urlsplit(target.primary_url)
        return target.allows(url) and p.scheme == base.scheme and p.netloc.lower() == base.netloc.lower()
    except ValueError:
        return False


def opener(target):
    """No environment proxies, a loopback origin, and redirects on the same origin only."""
    host = urlsplit(target.primary_url).hostname
    addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    if not addresses or any(not (a.startswith("127.") or a == "::1") for a in addresses):
        raise ddev_guard.GuardError(f"documents: the DDEV origin is not loopback: {host}", 3)
    return build_opener(ProxyHandler({}), SameOrigin(target), HTTPSHandler(context=ssl._create_unverified_context()))


def fetch(url, target, op, store, tries=2):
    """(sha256, content type, bytes, error) after saving the file once under store/<sha256>. A network
    error (not an HTTP status) is tried once more: name lookups of the DDEV host can fail under load."""
    for _ in range(tries - 1):
        got = _fetch(url, target, op, store)
        if not got[3] or got[3].startswith(("HTTP", "refused", "larger")):
            return got
    return _fetch(url, target, op, store)


def _fetch(url, target, op, store):
    if not same_origin(url, target):
        return None, None, 0, "refused: not on the DDEV origin"
    ddev_guard.check_url(url, target)
    h, size = hashlib.sha256(), 0
    fd, tmp = tempfile.mkstemp(dir=store, prefix=".part-")
    try:
        with os.fdopen(fd, "wb") as f, op.open(url, timeout=120) as resp:
            if not same_origin(resp.geturl(), target):
                return None, None, 0, f"refused: ended off the DDEV origin at {resp.geturl()}"
            mime = resp.headers.get_content_type()
            while chunk := resp.read(1 << 20):
                size += len(chunk)
                if size > MAX_BYTES:
                    return None, mime, size, f"larger than {MAX_BYTES // (1 << 20)} MB"
                h.update(chunk)
                f.write(chunk)
        sha = h.hexdigest()
        dest = store / sha
        if dest.exists() or any(store.glob(sha + ".*")):
            os.unlink(tmp)
        else:
            os.replace(tmp, dest)
        return sha, mime, size, None
    except HTTPError as e:
        e.close()
        return None, None, 0, f"HTTP {e.code}" + (f": {e.msg}" if e.code in (301, 302, 303, 307, 308) else "")
    except (OSError, URLError) as e:
        return None, None, 0, str(getattr(e, "reason", e))[:200]
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def kind(path, url="", mime=""):
    """pdf, docx, xlsx, pptx, or the file's other type: from its bytes first, then its name and content type."""
    head = Path(path).read_bytes()[:1024]
    if b"%PDF-" in head:
        return "pdf"
    if head.startswith(b"PK\x03\x04") and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
        for part, name in (("word/document.xml", "docx"), ("xl/workbook.xml", "xlsx"), ("ppt/presentation.xml", "pptx")):
            if part in names:
                return name
        return "zip"
    ext = Path(unquote(urlsplit(url).path)).suffix.lower().lstrip(".")
    return ext or (mime.split("/")[-1] if mime else "unknown")


def r(result, detail=""):
    return {"result": result, "detail": detail}


def _xml(z, name):
    try:
        return ET.fromstring(z.read(name))
    except (KeyError, ET.ParseError):
        return None


def _core(z):
    core = _xml(z, "docProps/core.xml")
    title = (core.findtext("dc:title", "", NS) if core is not None else "").strip()
    lang = (core.findtext("dc:language", "", NS) if core is not None else "").strip()
    return title, lang


def _images(z, prefix, tag):
    """(images, images without descr) in the drawing parts under prefix; decorative images are fine."""
    total = missing = 0
    for name in z.namelist():
        if not name.startswith(prefix) or not name.endswith(".xml"):
            continue
        raw = z.read(name)
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            continue
        for el in root.iter(tag):
            total += 1
            decorative = any(DECORATIVE.search(ET.tostring(x)) for x in el.iter())
            missing += not (el.get("descr") or "").strip() and not decorative
    return total, missing


def _alt(total, missing):
    return (r("n/a", "no images") if not total else
            r("fail", f"{missing} of {total} images have no alternative text") if missing else
            r("pass", f"{total} images, all with alternative text"))


def check_docx(path):
    with zipfile.ZipFile(path) as z:
        title, lang = _core(z)
        if not lang:
            for part in ("word/styles.xml", "word/document.xml"):
                root = _xml(z, part)
                el = next(root.iter(f"{{{NS['w']}}}lang"), None) if root is not None else None
                if el is not None and (lang := el.get(f"{{{NS['w']}}}val") or el.get(f"{{{NS['w']}}}bidi") or ""):
                    break
        total, missing = _images(z, "word/", f"{{{NS['wp']}}}docPr")
        styles = _xml(z, "word/styles.xml")
        val = f"{{{NS['w']}}}val"
        names = {s.get(f"{{{NS['w']}}}styleId"): next((x.get(val) for x in s.iter(f"{{{NS['w']}}}name")), "")
                 for s in (styles.iter(f"{{{NS['w']}}}style") if styles is not None else [])}
        doc = _xml(z, "word/document.xml")
        used = {p.get(f"{{{NS['w']}}}val") for p in (doc.iter(f"{{{NS['w']}}}pStyle") if doc is not None else [])}
        headings = sorted({names.get(u) or u for u in used if re.fullmatch(r"(?i)heading ?\d|title", names.get(u) or u or "")})
    return {"title": r("pass", title[:80]) if title else r("fail", "no title in the document properties"),
            "lang": r("pass", lang) if lang else r("fail", "no language set"),
            "image-alt": _alt(total, missing),
            "headings": r("pass", ", ".join(headings)) if headings else r("lead", "no Heading or Title styles used")}


def check_xlsx(path):
    with zipfile.ZipFile(path) as z:
        title, lang = _core(z)
        total, missing = _images(z, "xl/drawings/", f"{{{NS['xdr']}}}cNvPr")
        book = _xml(z, "xl/workbook.xml")
        sheets = [s.get("name") or "" for s in (book.iter(f"{{{NS['s']}}}sheet") if book is not None else [])]
        tables = [n for n in z.namelist() if n.startswith("xl/tables/") and n.endswith(".xml")]
    default = [s for s in sheets if re.fullmatch(r"Sheet\d+", s)]
    return {"title": r("pass", title[:80]) if title else r("fail", "no title in the document properties"),
            "lang": r("pass", lang) if lang else r("fail", "no language set"),
            "image-alt": _alt(total, missing),
            "sheet-names": r("lead", f"{len(default)} of {len(sheets)} sheets have default names") if default
            else r("pass", ", ".join(sheets)[:120]),
            "table-headers": r("pass", f"{len(tables)} defined tables") if tables
            else r("lead", "no sheet defines a table with a header row")}


def pdf_checker():
    """How PDFs are checked here: the built-in check needs uv (it runs pdf_check.py with pikepdf)."""
    return {"verapdf": shutil.which("verapdf"), "builtin": UV}


def check_pdfs(paths, workers=4):
    """{path: results or {"error": ...}} from pdf_check.py, in parallel batches."""
    if not paths:
        return {}
    if not UV:
        return {p: {"error": "uv is not installed, so the built-in PDF check cannot run"} for p in paths}
    chunks = [paths[i::workers] for i in range(workers) if paths[i::workers]]

    def run(chunk):
        p = subprocess.run([UV, "run", "--quiet", "--script", str(HERE / "pdf_check.py"), *chunk],
                           capture_output=True, text=True)
        got = {}
        for line in p.stdout.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            got[row["file"]] = row
        for c in chunk:
            got.setdefault(c, {"error": (p.stderr.strip() or "pdf_check.py gave no result")[-300:]})
        return got
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(chunks)) as pool:
        for got in pool.map(run, chunks):
            out.update(got)
    return out


def verapdf(path):
    """A lead from veraPDF's PDF/UA-1 validation, or None when veraPDF is not installed."""
    exe = shutil.which("verapdf")
    if not exe:
        return None
    p = subprocess.run([exe, "--flavour", "ua1", "--format", "json", str(path)], capture_output=True, text=True)
    m = re.search(r'"(?:isCompliant|compliant)"\s*:\s*(true|false)', p.stdout)
    if not m:
        return r("n/a", "veraPDF gave no result")
    if m[1] == "true":
        return r("pass", "PDF/UA-1 compliant")
    clauses = sorted(set(re.findall(r'"clause"\s*:\s*"([^"]+)"', p.stdout)))
    return r("lead", "failed clauses " + ", ".join(clauses[:12]))


def finish(item):
    res = item.get("results") or {}
    item["failures"] = sorted(k for k, v in res.items() if v["result"] == "fail")
    item["leads"] = sorted(k for k, v in res.items() if v["result"] == "lead")
    item["failed_criteria"] = sorted({c for k in item["failures"] for c in CHECKS[k]["criteria"]})
    return item


def check(run, target, *, workers=6, refetch=False, log=print):
    """Fetch, de-duplicate and check every document in <run>/discovery/documents.json; write <run>/documents.json."""
    run = Path(run)
    found = json.loads((run / "discovery" / "documents.json").read_text())
    store = run / "documents"
    store.mkdir(exist_ok=True)
    earlier = {} if refetch else {u: d for d in (_load(run / "documents.json") or {}).get("results", [])
                                  if d.get("file") and (run / d["file"]).is_file() for u in d["urls"]}
    op = opener(target)
    fetched = {}

    def one(url):
        if url in earlier:
            d = earlier[url]
            return url, (d["sha256"], d.get("content_type"), d.get("bytes"), None)
        return url, fetch(url, target, op, store)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for url, res in pool.map(one, sorted(found)):
            fetched[url] = res
    by_hash, failed = defaultdict(list), []
    for url, (sha, mime, size, err) in fetched.items():
        if sha:
            by_hash[sha].append((url, mime, size))
        else:
            failed.append({"id": "doc-url-" + hashlib.sha256(url.encode()).hexdigest()[:12], "sha256": None,
                           "urls": [url], "type": kind_from_url(url), "status": "fetch_failed", "reason": err,
                           "results": {}})
    items = []
    for sha, rows in sorted(by_hash.items()):
        urls = sorted(u for u, _, _ in rows)
        path = next(iter(sorted(store.glob(sha + ".*"))), store / sha)
        t = kind(path, urls[0], rows[0][1] or "")
        if path.name == sha and re.fullmatch(r"[a-z0-9]{1,5}", t):
            path = path.rename(store / f"{sha}.{t}")  # an extension, so the file opens from the report
        items.append({"id": f"doc-{sha[:12]}", "sha256": sha, "urls": urls, "type": t, "content_type": rows[0][1],
                      "bytes": rows[0][2], "file": f"documents/{path.name}", "status": "checked", "results": {}})
    pdfs = check_pdfs([str(run / i["file"]) for i in items if i["type"] == "pdf"])
    for i in items:
        try:
            if i["type"] == "pdf":
                got = pdfs[str(run / i["file"])]
                if "error" in got:
                    i.update(status="not_checked", reason=f"PDF could not be checked: {got['error']}")
                    continue
                i["results"], i["checker"] = got["results"], f"built-in structural check (pikepdf {got.get('pikepdf')})"
                if (v := verapdf(run / i["file"])) is not None:
                    i["results"]["pdfua"] = v
            elif i["type"] in ("docx", "xlsx"):
                i["results"] = (check_docx if i["type"] == "docx" else check_xlsx)(run / i["file"])
                i["checker"] = "built-in structural check (Office Open XML)"
            else:
                i.update(status="not_checked", reason=f"not checked: {i['type']}")
        except (zipfile.BadZipFile, KeyError, OSError, ValueError) as e:
            i.update(status="not_checked", reason=f"could not be read: {e}"[:200])
    results = [finish(i) for i in items + failed]
    missing = set(found) - {u for i in results for u in i["urls"]}
    if missing:  # every discovered URL has a result; never drop one silently
        raise RuntimeError(f"documents: {len(missing)} discovered URLs have no result, including {sorted(missing)[0]}")
    doc = {"limit": LIMIT, "veraPDF": bool(shutil.which("verapdf")), "urls": len(found),
           "unique_files": len(by_hash), "results": results}
    (run / "documents.json").write_text(json.dumps(doc, indent=1))
    log(f"documents: {len(found)} URLs, {len(fetched) - len(failed)} fetched, {len(by_hash)} unique files, "
        f"{sum(i['status'] == 'checked' for i in results)} checked, "
        f"{sum(bool(i['failures']) for i in results)} with failures -> {run / 'documents.json'}")
    return doc


def kind_from_url(url):
    return Path(unquote(urlsplit(url).path)).suffix.lower().lstrip(".") or "unknown"


def _load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def sample(results, size=SAMPLE):
    """Up to `size` documents with failures, stratified by failing check: one per check in turn, in a fixed
    order of file hash, so a person can say whether the checker was right."""
    by_check = {k: sorted((i for i in results if k in i.get("failures", [])), key=lambda i: i["sha256"] or "")
                for k in CHECKS}
    picked, seen = [], set()
    while len(picked) < size and any(by_check.values()):
        for k in CHECKS:
            while by_check[k] and by_check[k][0]["id"] in seen:
                by_check[k].pop(0)
            if by_check[k] and len(picked) < size:
                i = by_check[k].pop(0)
                seen.add(i["id"])
                picked.append({"id": i["id"], "type": i["type"], "url": i["urls"][0], "file": i.get("file"),
                               "check": k, "failures": {f: i["results"][f]["detail"] for f in i["failures"]}})
    return picked


def summary(doc):
    """What report.json says about documents: counts, one cause per check, not-checked reasons, the sample."""
    results = doc["results"]
    checked = [i for i in results if i["status"] == "checked"]
    causes = []
    for k, spec in CHECKS.items():
        hit = [i for i in checked if k in (i["leads"] if spec.get("lead") else i["failures"])]
        if not hit:
            continue
        causes.append({"id": f"doc-{k}", "source": "document", "check": k, "title": spec["title"],
                       "consequence": spec["consequence"], "criteria": spec["criteria"],
                       "severity": spec["severity"], "lead": bool(spec.get("lead")),
                       "types": dict(Counter(i["type"] for i in hit)),
                       "documents": [{"id": i["id"], "type": i["type"], "urls": i["urls"], "file": i.get("file"),
                                      "detail": i["results"][k]["detail"]} for i in hit],
                       "documents_affected": len(hit)})
    unchecked = Counter(i.get("reason") or i["status"] for i in results if i["status"] != "checked")
    return {"limit": doc.get("limit", LIMIT), "urls": doc["urls"], "unique_files": doc.get("unique_files"),
            "checked": len(checked), "with_failures": sum(bool(i["failures"]) for i in checked),
            "not_checked": sum(i["status"] != "checked" for i in results),
            "not_checked_reasons": dict(unchecked.most_common()),
            "types": dict(Counter(i["type"] for i in checked)), "veraPDF": doc.get("veraPDF", False),
            "causes": causes, "sample": sample(results)}


def attach(report, doc):
    """Put the documents' summary in report.json and a lead under each criterion the documents fail.
    The criteria's statuses are left as the web pages decided them."""
    if not doc:
        return
    report["documents"] = s = summary(doc)
    report["coverage"]["documents_checked"] = s["checked"]
    for row in report["criteria"]:
        k = sum(row["id"] in i.get("failed_criteria", []) for i in doc["results"])
        row["documents_failing"] = k
        if k:
            row["leads"] = list(row.get("leads") or []) + [f"{k} {'document fails' if k == 1 else 'documents fail'} "
                                                           "this; see Documents"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--project", default=".", help="DDEV project root (default: the current folder)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--refetch", action="store_true", help="fetch every URL again instead of reusing the cache")
    a = ap.parse_args(argv)
    run = Path(a.run).expanduser().resolve()
    if not (run / "discovery" / "documents.json").is_file():
        sys.exit(f"documents: {run}/discovery/documents.json is missing")
    try:
        target = ddev_guard.resolve(a.project, start=False)
        doc = check(run, target, workers=a.workers, refetch=a.refetch)
    except (ddev_guard.GuardError, RuntimeError) as e:
        sys.exit(str(e))
    s = summary(doc)
    print(f"types checked: {s['types']}; not checked: {s['not_checked_reasons']}")
    for c in s["causes"]:
        print(f"  {c['check']}: {c['documents_affected']} {'leads' if c['lead'] else 'failing'} {c['types']}")


if __name__ == "__main__":
    main()
