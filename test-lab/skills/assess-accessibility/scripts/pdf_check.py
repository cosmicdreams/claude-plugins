# /// script
# requires-python = ">=3.10"
# dependencies = ["pikepdf>=9"]
# ///
"""Structural accessibility checks of PDF files, one JSON line per file on standard output.

  uv run --script pdf_check.py <file.pdf> ...

documents.py runs it; it is not a full PDF/UA audit. Each line is {"file", "pikepdf", "results":
{check: {"result": "pass" | "fail" | "lead" | "n/a", "detail"}}} or {"file", "error"}. Checks:
untagged (StructTreeRoot and MarkInfo Marked), title (a title and DisplayDocTitle), lang (/Lang),
image-alt (Figure elements without Alt or ActualText), no-text (pdftotext extracts nothing),
encrypted (accessibility extraction forbidden, or a password needed to open), form-field-name
(terminal form fields without TU) and headings (a lead when a tagged file has no H or H1-H6).
"""
import json
import re
import shutil
import subprocess
import sys

import pikepdf

WALK_LIMIT = 300_000
PDFTOTEXT = shutil.which("pdftotext") or shutil.which("pdftotext", path="/opt/homebrew/bin:/usr/local/bin")


def r(result, detail=""):
    return {"result": result, "detail": detail}


def _name(node, rolemap):
    s = str(node.get("/S") or "")
    for _ in range(5):
        mapped = rolemap.get(s)
        if mapped is None or str(mapped) == s:
            break
        s = str(mapped)
    return s


def structure(root):
    """(figures, figures without Alt or ActualText, headings, elements) in the structure tree."""
    rolemap = {str(k): v for k, v in (root.get("/RoleMap") or {}).items()}
    stack, seen = [root.get("/K")], set()
    figures = missing = headings = elements = 0
    while stack and elements < WALK_LIMIT:
        k = stack.pop()
        if isinstance(k, pikepdf.Array):
            stack.extend(k)
            continue
        if not isinstance(k, pikepdf.Dictionary) or "/S" not in k:
            continue
        if k.is_indirect:
            if k.objgen in seen:
                continue
            seen.add(k.objgen)
        elements += 1
        s = _name(k, rolemap)
        if s == "/Figure":
            figures += 1
            missing += "/Alt" not in k and "/ActualText" not in k
        elif re.fullmatch(r"/H[1-6]?", s):
            headings += 1
        stack.append(k.get("/K"))
    return figures, missing, headings, elements


def fields(acro):
    """Terminal form fields and how many lack a /TU (the name assistive technology reads)."""
    total = unnamed = 0
    stack, seen = list(acro.get("/Fields") or []), set()
    while stack:
        f = stack.pop()
        if not isinstance(f, pikepdf.Dictionary):
            continue
        if f.is_indirect:
            if f.objgen in seen:
                continue
            seen.add(f.objgen)
        kids = [k for k in (f.get("/Kids") or []) if isinstance(k, pikepdf.Dictionary) and "/T" in k]
        if kids:
            stack.extend(kids)
            continue
        if str(f.get("/FT") or "") == "/Btn" and int(f.get("/Ff") or 0) & (1 << 16):
            continue  # push buttons carry their own caption
        total += 1
        unnamed += not str(f.get("/TU") or "").strip()
    return total, unnamed


def text_chars(path):
    if not PDFTOTEXT:
        return None
    try:
        p = subprocess.run([PDFTOTEXT, "-q", "-enc", "UTF-8", path, "-"], capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        return None
    return len(re.sub(r"\s+", "", p.stdout.decode("utf-8", "replace")))


def check(path):
    out = {}
    try:
        pdf = pikepdf.open(path)
    except pikepdf.PasswordError:
        return {"encrypted": r("fail", "a password is needed to open it")}
    with pdf:
        root = pdf.Root
        st = root.get("/StructTreeRoot")
        marked = bool((root.get("/MarkInfo") or {}).get("/Marked", False))
        if st is not None and marked:
            out["untagged"] = r("pass")
        else:
            out["untagged"] = r("fail", "no structure tree" if st is None else "MarkInfo Marked is not true")
        title = str(pdf.docinfo.get("/Title") or "").strip() if pdf.trailer.get("/Info") is not None else ""
        if not title:
            try:
                with pdf.open_metadata() as meta:
                    title = str(meta.get("dc:title") or "").strip()
            except Exception:  # noqa: BLE001 - broken XMP is the same as none
                title = ""
        shown = bool((root.get("/ViewerPreferences") or {}).get("/DisplayDocTitle", False))
        out["title"] = (r("fail", "no document title") if not title else
                        r("fail", f"title \"{title[:80]}\" is not shown: DisplayDocTitle is not set") if not shown else
                        r("pass", title[:80]))
        lang = str(root.get("/Lang") or "").strip()
        out["lang"] = r("pass", lang) if lang else r("fail", "no /Lang in the document catalog")
        if st is not None:
            figures, missing, headings, elements = structure(st)
            out["image-alt"] = (r("n/a", "no Figure elements") if not figures else
                                r("fail", f"{missing} of {figures} Figure elements have no Alt") if missing else
                                r("pass", f"{figures} Figure elements, all with Alt"))
            out["headings"] = (r("pass", f"{headings} heading elements") if headings else
                               r("lead", f"no heading elements among {elements} structure elements"))
        else:
            out["image-alt"] = r("n/a", "untagged")
            out["headings"] = r("n/a", "untagged")
        if pdf.is_encrypted and not pdf.allow.accessibility:
            out["encrypted"] = r("fail", "encryption forbids extraction for accessibility")
        else:
            out["encrypted"] = r("pass" if pdf.is_encrypted else "n/a", "encrypted, accessibility extraction allowed"
                                 if pdf.is_encrypted else "not encrypted")
        acro = root.get("/AcroForm")
        total, unnamed = fields(acro) if acro is not None else (0, 0)
        out["form-field-name"] = (r("n/a", "no form fields") if not total else
                                  r("fail", f"{unnamed} of {total} form fields have no TU name") if unnamed else
                                  r("pass", f"{total} form fields, all named"))
        pages = len(pdf.pages)
    chars = text_chars(path)
    out["no-text"] = (r("n/a", "pdftotext unavailable") if chars is None else
                      r("fail", f"no extractable text on {pages} page{'' if pages == 1 else 's'}; likely a scanned image") if chars == 0 else
                      r("pass", f"{chars} characters of text"))
    return out


def main(paths):
    for path in paths:
        try:
            line = {"file": path, "pikepdf": pikepdf.__version__, "results": check(path)}
        except Exception as e:  # noqa: BLE001 - one broken file must not stop the rest
            line = {"file": path, "error": f"{type(e).__name__}: {e}"[:300]}
        print(json.dumps(line), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
