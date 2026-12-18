"""Discover HTML pages and documents on a guarded DDEV origin."""
import argparse
import concurrent.futures
import json
import re
import socket
import ssl
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import ddev_guard  # noqa: E402

QUERY_LIMIT = 48
DOWNLOAD = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|csv|rtf|od[stp]|zip|gz|ics)$", re.I)
ASSET = re.compile(r"\.(?:css|js|mjs|jpe?g|png|gif|svg|ico|webp|avif|woff2?|ttf|mp[34]|webm|wav|vtt)$", re.I)
SKIP = re.compile(
    r"^/(?:admin|user|logout|update|cron|batch|system|node/add|session|jsonapi|rest)(?:/|$)"
    r"|^/media/oembed(?:/|$)"
    r"|^/(?:saml|oauth|openid|oidc)[^/]*(?:/|$)"
    r"|^/[^/]+-(?:login|logout|event-update)(?:/|$)"
    r"|/(?:login|logout|edit|delete|update|callback)(?:/|$)", re.I
)
TRACKING = re.compile(r"^(?:utm_.*|gclid|fbclid|msclkid)$", re.I)
ERROR_PATH = re.compile(r"/(?:403|404|access-denied|page-not-found)(?:/|$)", re.I)


class LocalRedirects(HTTPRedirectHandler):
    def __init__(self, target):
        self.target = target

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        path = unquote(urlsplit(newurl).path)
        if not same_origin(newurl, self.target) or SKIP.search(path) or DOWNLOAD.search(path):
            raise HTTPError(req.full_url, code, "off-site or excluded redirect", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def same_origin(url, target):
    try:
        p = urlsplit(url)
        base = urlsplit(target.primary_url)
        return target.allows(url) and p.scheme == base.scheme and p.netloc.lower() == base.netloc.lower()
    except ValueError:
        return False


def page_url(raw, base, target, *, sitemap=False):
    """Rewrite sitemap locs only. Links and redirects must already be local."""
    try:
        p = urlsplit(urljoin(base, raw.strip()))
        if p.scheme not in ("http", "https") or p.username or p.password:
            return None
        if sitemap:
            local = urlsplit(target.primary_url)
            p = p._replace(scheme=local.scheme, netloc=local.netloc)
        url = p.geturl()
        if not same_origin(url, target):
            return None
    except ValueError:
        return None
    path = p.path or "/"
    if SKIP.search(unquote(path)) or ASSET.search(unquote(path)):
        return None
    pairs = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not TRACKING.fullmatch(k)]
    pagers = [v for k, v in pairs if k == "page" or re.fullmatch(r"page\[\d+\]", k)]
    if any(v != "1" for v in pagers):
        return None
    return urlunsplit((p.scheme, p.netloc.lower(), path, urlencode(sorted(pairs, key=lambda pair: pair[0])), ""))


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.forms = []
        self.form = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("a", "area") and attrs.get("href"):
            self.links.append((attrs["href"], "download" in attrs))
        if tag == "form" and (attrs.get("method") or "get").lower() == "get":
            self.form = {"action": attrs.get("action") or "", "search": attrs.get("role") == "search",
                         "fields": [], "hidden": []}
        if tag == "input" and self.form and attrs.get("name") and "disabled" not in attrs:
            kind = (attrs.get("type") or "text").lower()
            name = attrs["name"]
            self.form["search"] |= kind == "search"
            if kind == "search" or (kind == "text" and name.lower() in {"q", "keys", "keyword", "search", "query"}):
                self.form["fields"].insert(0, name)
            elif kind == "text":
                self.form["fields"].append(name)
            elif kind == "hidden" and attrs.get("value") and name not in {"form_id", "form_token", "form_build_id"}:
                self.form["hidden"].append((name, attrs["value"]))

    def handle_endtag(self, tag):
        if tag == "form" and self.form:
            form = self.form
            if form["fields"] and (form["search"] or "search" in form["action"].lower()
                                   or form["fields"][0].lower() in {"q", "keys", "keyword", "search", "query"}):
                self.forms.append((form["action"], form["fields"][0], form["hidden"]))
            self.form = None


def drupal_inventory(target):
    script = (HERE / "inventory.php").read_text().removeprefix("<?php")
    result = subprocess.run(
        ["ddev", "drush", "--uri=" + target.primary_url, "php:script", "-"],
        cwd=target.approot, input=script, capture_output=True, text=True, timeout=180,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"Drush exited {result.returncode}")
    return json.loads(result.stdout)


def discover(target, out, *, sample="parking", use_drupal=True, workers=6):
    # Ignore environment proxies, require loopback, and validate all redirect destinations.
    host = urlsplit(target.primary_url).hostname
    addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    if not addresses or any(not (a.startswith("127.") or a == "::1") for a in addresses):
        raise ddev_guard.GuardError(f"Discovery requires a loopback DDEV origin: {host}", 3)
    opener = build_opener(ProxyHandler({}), LocalRedirects(target),
                          HTTPSHandler(context=ssl._create_unverified_context()))

    def fetch(url):
        ddev_guard.check_url(url, target)
        try:
            with opener.open(url, timeout=45) as response:
                mime = response.headers.get_content_type()
                body = ""
                if mime in ("text/html", "application/xhtml+xml", "application/xml", "text/xml"):
                    body = response.read().decode(response.headers.get_content_charset() or "utf-8", "replace")
                if "attachment" in response.headers.get("Content-Disposition", "").lower():
                    mime = "application/octet-stream"
                return response.geturl(), response.status, mime, body
        except HTTPError as err:
            err.close()
            return url, err.code, "", ""
        except (OSError, URLError) as err:
            return url, None, "", str(err)

    sources = defaultdict(set)
    pending = []
    pages, documents, rejected = {}, {}, {}
    limited = set()
    states = defaultdict(int)
    warnings = []

    def add(raw, base, source, *, sitemap=False, download=False):
        url = page_url(raw, base, target, sitemap=sitemap)
        if not url:
            return
        p = urlsplit(url)
        if download or DOWNLOAD.search(unquote(p.path)):
            documents.setdefault(url, {"type": "link", "sources": []})
            if source not in documents[url]["sources"]:
                documents[url]["sources"].append(source)
            return
        if not sources[url]:
            if p.query and states[p.path] >= QUERY_LIMIT:
                limited.add(url)
                del sources[url]
                return
            states[p.path] += bool(p.query)
            pending.append(url)
        sources[url].add(source)

    add(target.primary_url, target.primary_url, "origin")
    sitemaps = [urljoin(target.primary_url, "/sitemap.xml")]
    seen_sitemaps = set()
    while sitemaps:
        sitemap = sitemaps.pop(0)
        if sitemap in seen_sitemaps:
            continue
        seen_sitemaps.add(sitemap)
        _, status, _, body = fetch(sitemap)
        if status != 200:
            continue
        try:
            xml = ET.fromstring(body)
        except ET.ParseError:
            continue
        if xml.tag.rsplit("}", 1)[-1] == "sitemapindex":
            for loc in xml.findall("./{*}sitemap/{*}loc"):
                child = page_url(loc.text or "", sitemap, target, sitemap=True)
                if child and child != sitemap:
                    sitemaps.append(child)
        else:
            for loc in xml.findall("./{*}url/{*}loc"):
                add(loc.text or "", sitemap, "sitemap:" + sitemap, sitemap=True)

    if use_drupal and target.project_type.startswith("drupal"):
        try:
            for candidate in drupal_inventory(target):
                add(candidate["path"], target.primary_url, candidate["source"])
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as err:
            warnings.append(f"Drupal inventory unavailable: {err}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        cursor = 0
        while cursor < len(pending):
            batch = pending[cursor:cursor + 128]
            cursor += len(batch)
            for url, (final, status, mime, body) in zip(batch, pool.map(fetch, batch)):
                if status != 200:
                    rejected[url] = {"status": status, "reason": body if status is None else "HTTP response"}
                    continue
                if final != url:
                    add(final, url, "redirect:" + url)
                    rejected[url] = {"status": status, "reason": "redirect", "target": final}
                    continue
                if mime not in ("text/html", "application/xhtml+xml"):
                    documents[url] = {"type": mime, "sources": sorted(sources[url])}
                    continue
                if ERROR_PATH.search(unquote(urlsplit(url).path)):
                    rejected[url] = {"status": status, "reason": "error path"}
                    continue
                pages[url] = {"status": status}
                parser = Links()
                parser.feed(body)
                for link, download in parser.links:
                    add(link, url, "link:" + url, download=download)
                for action, field, hidden in parser.forms:
                    form = urlsplit(urljoin(url, action))
                    query = parse_qsl(form.query) + hidden + [(field, sample)]
                    add(form._replace(query=urlencode(query)).geturl(), url, "search-form:" + url)

    for url, page in pages.items():
        page["sources"] = sorted(sources[url])
    for url, page in rejected.items():
        page["sources"] = sorted(sources[url])
    out.mkdir(parents=True, exist_ok=True)
    crawl_list = out / "crawl-list.txt"
    crawl_list.write_text("".join(f"{url}\n" for url in sorted(pages)))
    (out / "documents.json").write_text(json.dumps(documents, indent=1))
    (out / "discovery.json").write_text(json.dumps({
        "pages": pages, "excluded": rejected, "query_limit": QUERY_LIMIT,
        "query_urls_over_limit": len(limited), "warnings": warnings,
    }, indent=1))
    return crawl_list, len(pages), warnings


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--search-sample", default="parking")
    parser.add_argument("--no-drupal-inventory", action="store_true")
    args = parser.parse_args()
    target = ddev_guard.resolve(args.project, start=False)
    path, count, warnings = discover(target, args.out, sample=args.search_sample,
                                     use_drupal=not args.no_drupal_inventory)
    print(f"{count} HTML pages -> {path}", *warnings, sep="\n")
