"""Tests for test-lab:assess-accessibility's document checks (documents.py, pdf_check.py) and the
Documents section of the report. Standard library only: the PDF tests need uv and pikepdf and skip
without them."""
import contextlib
import functools
import http.server
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_assess_accessibility as T  # noqa: E402
from test_accessibility_judgment import JudgeFixture  # noqa: E402

import assess  # noqa: E402
import claims  # noqa: E402
import documents  # noqa: E402
import guide  # noqa: E402
import guide_answers  # noqa: E402

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
WP = 'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
CORE = ('<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">{}</cp:coreProperties>')


def docx(path, title="", lang="en-US", alt=None, heading=True):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("docProps/core.xml", CORE.format(f"<dc:title>{title}</dc:title>" if title else ""))
        z.writestr("word/styles.xml", f'<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>'
                   + (f'<w:lang w:val="{lang}"/>' if lang else "") + '</w:rPr></w:rPrDefault></w:docDefaults>'
                   '<w:style w:styleId="Heading1"><w:name w:val="heading 1"/></w:style></w:styles>')
        drawing = (f'<w:drawing><wp:inline><wp:docPr id="1" name="Picture 1"{f" descr={chr(34)}{alt}{chr(34)}" if alt else ""}/>'
                   '</wp:inline></w:drawing>') if alt is not None else ""
        z.writestr("word/document.xml", f'<w:document {W} {WP}><w:body>'
                   + ('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr></w:p>' if heading else "")
                   + f'<w:p><w:r>{drawing}<w:t>Body</w:t></w:r></w:p></w:body></w:document>')


def xlsx(path, title="Fares", sheets=("Sheet1",), table=False):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("docProps/core.xml", CORE.format(f"<dc:title>{title}</dc:title>"))
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets>'
                   + "".join(f'<sheet name="{s}" sheetId="{i}"/>' for i, s in enumerate(sheets, 1)) + "</sheets></workbook>")
        if table:
            z.writestr("xl/tables/table1.xml", "<table/>")


def pdf(path, tagged=True, title="Annual report", lang="en-US", figure_alt=False, text=True):
    """A one-page PDF built by hand: optionally tagged, with a title, language and one Figure."""
    stream = b"BT /F1 12 Tf 72 720 Td (Hello) Tj ET" if text else b"0 0 1 rg 0 0 10 10 re f"
    cat = b"/Type /Catalog /Pages 2 0 R"
    if tagged:
        cat += b" /MarkInfo << /Marked true >> /StructTreeRoot 6 0 R"
    if lang:
        cat += b" /Lang (" + lang.encode() + b")"
    if title:
        cat += b" /ViewerPreferences << /DisplayDocTitle true >>"
    alt = b" /Alt (A chart)" if figure_alt else b""
    objs = [b"<< " + cat + b" >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /StructTreeRoot /K [7 0 R 8 0 R] >>",
            b"<< /Type /StructElem /S /H1 /P 6 0 R >>",
            b"<< /Type /StructElem /S /Figure /P 6 0 R" + alt + b" >>",
            b"<< /Title (" + title.encode() + b") >>"]
    out, offsets = bytearray(b"%PDF-1.7\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {len(objs)} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    Path(path).write_bytes(bytes(out))


@functools.lru_cache(maxsize=None)
def pikepdf_runs():
    if not documents.UV:
        return False
    p = subprocess.run([documents.UV, "run", "--quiet", "--script", str(documents.HERE / "pdf_check.py")],
                       capture_output=True, text=True)
    return p.returncode == 0


def result(results, url_end):
    return next(i for i in results if any(u.endswith(url_end) for u in i["urls"]))


class OfficeChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_docx_title_language_alt_and_headings(self):
        bad, good = self.dir / "bad.docx", self.dir / "good.docx"
        docx(bad, title="", lang="", alt="", heading=False)
        docx(good, title="Noise report", alt="Runway map")
        b, g = documents.check_docx(bad), documents.check_docx(good)
        self.assertEqual({k: v["result"] for k, v in b.items()},
                         {"title": "fail", "lang": "fail", "image-alt": "fail", "headings": "lead"})
        self.assertEqual({k: v["result"] for k, v in g.items()},
                         {"title": "pass", "lang": "pass", "image-alt": "pass", "headings": "pass"})
        self.assertEqual(b["image-alt"]["detail"], "1 of 1 images have no alternative text")

    def test_xlsx_default_sheet_names_and_missing_tables_are_leads(self):
        path = self.dir / "fares.xlsx"
        xlsx(path, sheets=("Sheet1", "Fares"))
        res = documents.check_xlsx(path)
        self.assertEqual(res["title"]["result"], "pass")
        self.assertEqual(res["lang"]["result"], "fail")
        self.assertEqual(res["sheet-names"], {"result": "lead", "detail": "1 of 2 sheets have default names"})
        self.assertEqual(res["table-headers"]["result"], "lead")
        self.assertEqual(res["image-alt"]["result"], "n/a")
        item = documents.finish({"results": res})
        self.assertEqual(item["failures"], ["lang"])
        self.assertEqual(item["leads"], ["sheet-names", "table-headers"])
        self.assertEqual(item["failed_criteria"], ["3.1.1"])

    def test_type_comes_from_the_bytes_not_the_address(self):
        (self.dir / "a").write_bytes(b"%PDF-1.4\n...")
        docx(self.dir / "b")
        (self.dir / "c").write_text("[]")
        self.assertEqual(documents.kind(self.dir / "a", "https://x/download?id=1"), "pdf")
        self.assertEqual(documents.kind(self.dir / "b", "https://x/file.bin"), "docx")
        self.assertEqual(documents.kind(self.dir / "c", "https://x/feed", "application/json"), "json")


@unittest.skipUnless(pikepdf_runs(), "needs uv and pikepdf")
class PdfChecks(unittest.TestCase):
    def test_tagged_and_untagged_pdfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = str(Path(tmp) / "good.pdf"), str(Path(tmp) / "bad.pdf")
            pdf(good, figure_alt=True)
            pdf(bad, tagged=False, title="", lang="")
            got = documents.check_pdfs([good, bad], workers=2)
        g, b = got[good]["results"], got[bad]["results"]
        self.assertEqual({k: g[k]["result"] for k in ("untagged", "title", "lang", "image-alt", "headings", "encrypted")},
                         {"untagged": "pass", "title": "pass", "lang": "pass", "image-alt": "pass", "headings": "pass",
                          "encrypted": "n/a"})
        self.assertEqual({k: b[k]["result"] for k in ("untagged", "title", "lang", "image-alt")},
                         {"untagged": "fail", "title": "fail", "lang": "fail", "image-alt": "n/a"})
        self.assertEqual(b["untagged"]["detail"], "no structure tree")

    def test_figure_without_alt_fails_and_title_needs_display_doc_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "f.pdf")
            pdf(path)
            raw = Path(path).read_bytes().replace(b"/DisplayDocTitle true", b"/DisplayDocTitle false")
            Path(path).write_bytes(raw)
            res = documents.check_pdfs([path], workers=1)[path]["results"]
        self.assertEqual(res["image-alt"], {"result": "fail", "detail": "1 of 1 Figure elements have no Alt"})
        self.assertEqual(res["title"]["result"], "fail")
        self.assertIn("DisplayDocTitle", res["title"]["detail"])


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        if self.path == "/away.docx":
            self.send_response(302)
            self.send_header("Location", "https://www.example.org/file.docx")
            self.end_headers()
            return
        if self.path == "/moved.docx":
            self.send_response(301)
            self.send_header("Location", "/files/a.docx")
            self.end_headers()
            return
        super().do_GET()


class FetchAndCheck(unittest.TestCase):
    """check() against a loopback server: same-origin redirects only, one result per unique file, nothing dropped."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "site"
        (root / "files").mkdir(parents=True)
        docx(root / "files" / "a.docx", title="A")
        shutil.copy(root / "files" / "a.docx", root / "files" / "copy.docx")
        xlsx(root / "files" / "b.xlsx")
        (root / "rss.xml").write_text("<rss/>")
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                      functools.partial(Handler, directory=str(root)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}/"
        self.target = documents.ddev_guard.Target(name="demo", approot="", primary_url=self.origin,
                                                  hosts=["127.0.0.1"])
        self.run = Path(self.tmp.name) / "run"
        (self.run / "discovery").mkdir(parents=True)
        urls = ["files/a.docx", "files/copy.docx", "moved.docx", "files/b.xlsx", "rss.xml", "missing.pdf", "away.docx"]
        (self.run / "discovery" / "documents.json").write_text(json.dumps(
            {self.origin + u: {"type": "link", "sources": []} for u in urls}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_every_url_has_a_result_and_identical_files_count_once(self):
        doc = documents.check(self.run, self.target, workers=2, log=lambda *_: None)
        res = doc["results"]
        self.assertEqual(sum(len(i["urls"]) for i in res), 7)
        a = result(res, "a.docx")
        self.assertEqual(sorted(u.rsplit("/", 1)[-1] for u in a["urls"]), ["a.docx", "copy.docx", "moved.docx"])
        self.assertTrue((self.run / a["file"]).is_file())
        self.assertTrue(a["file"].endswith(".docx"))
        self.assertEqual(result(res, "rss.xml")["reason"], "not checked: xml")
        self.assertEqual(result(res, "missing.pdf")["status"], "fetch_failed")
        away = result(res, "away.docx")
        self.assertEqual(away["status"], "fetch_failed")
        self.assertIn("refused redirect off the DDEV origin", away["reason"])
        self.assertEqual(doc["unique_files"], 3)
        self.assertEqual(json.loads((self.run / "documents.json").read_text())["results"], res)

    def test_refuses_a_url_off_the_origin(self):
        sha, _, _, err = documents.fetch("https://www.example.org/x.pdf", self.target, None, self.run)
        self.assertIsNone(sha)
        self.assertTrue(err.startswith("refused"))
        handler = documents.SameOrigin(self.target)
        with self.assertRaises(HTTPError) as caught:
            handler.redirect_request(Request(self.origin + "x"), io.BytesIO(), 302, "Found", {}, "https://evil.example/x")
        caught.exception.close()

    def test_second_run_reuses_the_cache(self):
        documents.check(self.run, self.target, workers=2, log=lambda *_: None)
        self.server.shutdown()
        self.server.server_close()  # nothing answers now: every checked file must come from the cache
        doc = documents.check(self.run, self.target, workers=2, log=lambda *_: None)
        self.assertEqual(result(doc["results"], "b.xlsx")["status"], "checked")


def results_fixture():
    """documents.json for a run: two failing PDFs, one clean docx, one lead-only xlsx and one JSON file."""
    def item(i, t, failures=(), leads=(), status="checked"):
        res = {k: {"result": "fail", "detail": f"{k} detail"} for k in failures}
        res.update({k: {"result": "lead", "detail": f"{k} detail"} for k in leads})
        return documents.finish({"id": f"doc-{i:012d}", "sha256": f"{i:064d}", "urls": [f"https://x/f{i}.{t}"],
                                 "type": t, "file": f"documents/{i:064d}.{t}", "status": status, "results": res,
                                 **({"reason": f"not checked: {t}"} if status != "checked" else {})})
    results = [item(1, "pdf", ["untagged", "title"], ["headings"]), item(2, "pdf", ["title", "lang"]),
               item(3, "docx"), item(4, "xlsx", leads=["sheet-names"]), item(5, "json", status="not_checked")]
    return {"limit": documents.LIMIT, "veraPDF": False, "urls": 5, "unique_files": 5, "results": results}


class Summary(unittest.TestCase):
    def test_one_cause_per_check_with_leads_apart(self):
        s = documents.summary(results_fixture())
        self.assertEqual((s["checked"], s["with_failures"], s["not_checked"]), (4, 2, 1))
        by = {c["check"]: c for c in s["causes"]}
        self.assertEqual(by["title"]["documents_affected"], 2)
        self.assertEqual(by["untagged"]["severity"], "High")
        self.assertEqual(by["title"]["severity"], "Medium")
        self.assertTrue(by["headings"]["lead"])
        self.assertTrue(by["sheet-names"]["lead"])
        self.assertEqual(s["not_checked_reasons"], {"not checked: json": 1})

    def test_sample_is_stratified_by_failing_check(self):
        s = documents.sample(results_fixture()["results"])
        self.assertEqual([x["check"] for x in s], ["untagged", "title"])
        self.assertEqual(len({x["id"] for x in s}), len(s))
        many = documents.sample([documents.finish({"id": f"d{i}", "sha256": str(i), "urls": [f"u{i}"], "type": "pdf",
                                                   "results": {"title": {"result": "fail", "detail": ""}}})
                                 for i in range(30)])
        self.assertEqual(len(many), documents.SAMPLE)


class ReportDocuments(JudgeFixture):
    def render_with(self, doc):
        (self.run_dir / "documents.json").write_text(json.dumps(doc))
        with contextlib.redirect_stdout(io.StringIO()):
            assess.main(json.loads((self.run_dir / "assess-args.json").read_text()))
        return self.report(), (self.run_dir / "report.html").read_text()

    def test_documents_section_coverage_line_and_leads_without_changing_the_board(self):
        before = {r["id"]: r["status"] for r in self.report()["criteria"]}
        report, page = self.render_with(results_fixture())
        self.assertEqual({r["id"]: r["status"] for r in report["criteria"]}, before)
        self.assertIn("<strong>4 documents</strong> checked, 2 with failures (from 5 URLs; 1 not checked", page)
        self.assertNotIn("not assessed", page)
        self.assertIn('id="docs-h">Documents</h2>', page)
        self.assertIn("PDF is not tagged: 1 document (1 pdf)", page)
        self.assertIn("No document title shown: 2 documents (2 pdf)", page)
        self.assertIn("The board covers the web pages", page)
        row = {r["id"]: r for r in report["criteria"]}["2.4.2"]
        self.assertIn("2 documents fail this; see Documents", row["leads"])
        self.assertEqual(report["documents"]["with_failures"], 2)
        docs = {**report, "claims": [c for c in report["claims"] if "documents" in c["id"]]}
        self.assertGreater(len(docs["claims"]), 10)
        self.assertFalse(claims.verify(docs, {"document_results": results_fixture()["results"]}))
        self.assertIn("documents.untagged", {c["id"] for c in report["claims"]})

    def test_a_dropped_url_fails_the_claims_and_writes_nothing(self):
        doc = results_fixture()
        doc["urls"] = 6  # discovery listed six addresses; the results cover five
        (self.run_dir / "report.html").unlink()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            self.render_with(doc)
        self.assertIn("documents.urls", err.getvalue())
        self.assertFalse((self.run_dir / "report.html").exists())

    def test_guide_lists_the_sample_and_answers_go_to_documents_review(self):
        report, _ = self.render_with(results_fixture())
        html = (self.run_dir / guide.FILE).read_text()
        ids = [d["id"] for d in report["documents"]["sample"]]
        for did in ids:
            self.assertEqual(html.count(f'id="p-{did}"'), 1)
        self.assertIn("Check the document checker", html)
        answers = {"format": guide.FORMAT, "site": "demo", "reviewer": "Pat Expert", "date": "2026-12-08",
                   "criteria": {}, "precision": {ids[0]: {"verdict": "true_positive", "note": "Acrobat agrees"}}}
        path = Path(T.TMP.name) / "answers.json"
        path.write_text(json.dumps(answers))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            guide_answers.main([str(path), str(self.run_dir), "--no-apply"])
        rows = json.loads((self.run_dir / "judgment" / "documents-review.json").read_text())
        self.assertEqual([(r["id"], r["verdict"], r["classified_by"]) for r in rows], [(ids[0], "true_positive", "Pat Expert")])
        self.assertFalse((self.run_dir / "judgment" / "precision.json").exists()
                         and ids[0] in (self.run_dir / "judgment" / "precision.json").read_text())


if __name__ == "__main__":
    unittest.main()
