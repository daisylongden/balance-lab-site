#!/usr/bin/env python3
"""Checks for the Balance Lab website. Runs on every pull request.

It uses only Python's standard library, so there is nothing to install or
keep up to date. Run it locally from the repo root with:

    python3 .github/scripts/check_site.py

What it checks, on every page:
  1. Links between our own pages, images, fonts and files point at something
     that exists, including "jump to section" links (#faq and so on).
  2. The HTML is tidy: tags are closed in the right order, no id is used twice.
  3. Each page has the basics for search and sharing: a title, a description,
     a canonical address that matches the page, a share image that exists,
     a language, alt text on images, and the visitor-tracking snippet.
  4. The structured data for search engines is valid, and the FAQ questions in
     it match the questions shown on the page.
  5. sitemap.xml, robots.txt and llms.txt are in step with the pages.

Links to other websites are NOT checked here, because other sites being slow
or down should not block a change. A separate weekly check covers those.
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SITE = "https://balance-lab.nl"
SITE_HOSTS = {"balance-lab.nl", "www.balance-lab.nl"}
ANALYTICS = "static.cloudflareinsights.com/beacon.min.js"

# Tags that must always be closed. Used for the "tidy HTML" check.
MUST_CLOSE = {
    "html", "head", "body", "title", "div", "section", "article", "main", "header", "footer",
    "nav", "aside", "a", "span", "strong", "em", "b", "i", "small", "details", "summary",
    "ul", "ol", "dl", "table", "h1", "h2", "h3", "h4", "h5", "h6", "button", "form",
    "label", "select", "textarea", "figure", "figcaption", "blockquote", "svg", "script",
    "style", "dialog", "fieldset", "legend", "picture", "video", "iframe",
}

problems = []


def problem(where, message):
    problems.append(f"{where}: {message}")


class Page(HTMLParser):
    def __init__(self, rel):
        super().__init__(convert_charrefs=True)
        self.rel = rel
        self.ids = {}
        self.links = []          # (line, attribute, value)
        self.lang = None
        self.title = ""
        self.meta = {}
        self.canonical = None
        self.jsonld = []         # (line, text)
        self.summaries = []      # visible FAQ questions inside the #faq section
        self.scripts_src = []
        self.stack = []          # (tag, line)
        self._capture = None
        self._buf = []
        self._faq_depth = None

    def where(self, line=None):
        return f"{self.rel} (line {line or self.getpos()[0]})"

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        line = self.getpos()[0]
        if tag in MUST_CLOSE:
            self.stack.append((tag, line))
        if "id" in a and a["id"]:
            if a["id"] in self.ids:
                problem(self.where(), f'the id "{a["id"]}" is used twice (first on line {self.ids[a["id"]]}). Each id must be unique.')
            else:
                self.ids[a["id"]] = line
            if a["id"] == "faq":
                self._faq_depth = len(self.stack)
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "meta":
            key = a.get("name") or a.get("property")
            if key:
                self.meta[key] = a.get("content") or ""
        if tag == "link" and "canonical" in (a.get("rel") or "").split():
            self.canonical = a.get("href")
        for attr in ("href", "src", "poster", "action"):
            if a.get(attr) is not None and not (tag == "link" and a.get("rel") == "canonical"):
                self.links.append((line, attr, a[attr]))
        if a.get("srcset"):
            for part in a["srcset"].split(","):
                if part.strip():
                    self.links.append((line, "srcset", part.strip().split()[0]))
        if tag == "img" and "alt" not in a:
            problem(self.where(), f'image {a.get("src", "")} has no alt text. Add alt="..." (or alt="" if it is purely decorative).')
        if tag == "a" and a.get("target") == "_blank" and "noopener" not in (a.get("rel") or ""):
            problem(self.where(), f'link to {a.get("href", "")} opens in a new tab without rel="noopener".')
        if tag == "script":
            if a.get("src"):
                self.scripts_src.append(a["src"])
            if (a.get("type") or "").lower() == "application/ld+json":
                self._capture, self._buf, self._cap_line = "jsonld", [], line
        elif tag == "title" and not self.title:
            self._capture, self._buf = "title", []
        elif tag == "summary" and self._faq_depth is not None:
            self._capture, self._buf = "summary", []

    def handle_startendtag(self, tag, attrs):
        # Self-closed tags such as <path/> inside SVGs: record attributes, nothing to close.
        before = len(self.stack)
        self.handle_starttag(tag, attrs)
        del self.stack[before:]

    def handle_endtag(self, tag):
        if self._capture == "jsonld" and tag == "script":
            self.jsonld.append((self._cap_line, "".join(self._buf)))
            self._capture = None
        elif self._capture == "title" and tag == "title":
            self.title = " ".join("".join(self._buf).split())
            self._capture = None
        elif self._capture == "summary" and tag == "summary":
            self.summaries.append(" ".join("".join(self._buf).split()))
            self._capture = None
        if tag not in MUST_CLOSE:
            return
        if not self.stack:
            problem(self.where(), f"found a closing </{tag}> with nothing open to close.")
            return
        open_tag, open_line = self.stack[-1]
        if open_tag == tag:
            self.stack.pop()
        elif any(t == tag for t, _ in self.stack):
            problem(self.where(), f"found </{tag}> but <{open_tag}> (opened on line {open_line}) has not been closed yet.")
            while self.stack and self.stack[-1][0] != tag:
                self.stack.pop()
            self.stack.pop()
        else:
            problem(self.where(), f"found a closing </{tag}> that was never opened.")
        if self._faq_depth is not None and len(self.stack) < self._faq_depth:
            self._faq_depth = None

    def handle_data(self, data):
        if self._capture:
            self._buf.append(data)

    def finish(self):
        self.close()
        for tag, line in self.stack:
            problem(self.where(line), f"<{tag}> is opened here but never closed.")


def find_pages():
    pages = []
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
        for name in files:
            if name.endswith(".html"):
                pages.append(os.path.relpath(os.path.join(folder, name), ROOT).replace(os.sep, "/"))
    return sorted(pages)


def url_path_for(rel):
    """index.html -> /, privacy/index.html -> /privacy/"""
    if rel == "index.html":
        return "/"
    if rel.endswith("/index.html"):
        return "/" + rel[: -len("index.html")]
    return "/" + rel


def resolve(url_path):
    """Turn a site path such as /privacy/ into the file that serves it, or None."""
    path = unquote(url_path)
    full = os.path.normpath(os.path.join(ROOT, path.lstrip("/")))
    if not (full == ROOT or full.startswith(ROOT + os.sep)):
        return None
    if os.path.isdir(full):
        full = os.path.join(full, "index.html")
    return full if os.path.isfile(full) else None


def check_link(page, parsed, line, attr, value):
    where = f"{page} (line {line})"
    value = value.strip()
    if not value:
        problem(where, f'empty {attr}="" attribute.')
        return
    parts = urlsplit(value)
    if parts.scheme in ("mailto", "tel", "data", "javascript", "sms"):
        return
    if parts.scheme in ("http", "https") or value.startswith("//"):
        if parts.hostname not in SITE_HOSTS:
            if parts.scheme == "http":
                problem(where, f"{value} uses http://. Use https:// so browsers do not warn visitors.")
            return  # other websites are covered by the weekly check
        path = parts.path or "/"
    elif parts.scheme:
        return
    elif parts.path.startswith("/"):
        path = parts.path
    elif parts.path:
        base = url_path_for(page)
        path = os.path.normpath(os.path.join(os.path.dirname(base) if not base.endswith("/") else base, parts.path))
        path = path.replace(os.sep, "/") + ("/" if parts.path.endswith("/") else "")
    else:
        path = url_path_for(page)  # a "#section" link on the same page
    target = resolve(path)
    if target is None:
        problem(where, f'broken link: {value} points to "{path}", which does not exist in the site.')
        return
    fragment = unquote(parts.fragment)
    if fragment and fragment != "top" and target.endswith(".html"):
        target_rel = os.path.relpath(target, ROOT).replace(os.sep, "/")
        if target_rel in parsed and fragment not in parsed[target_rel].ids:
            problem(where, f'broken section link: {value} points to "#{fragment}", but {target_rel} has no section with that id.')


def walk_json(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk_json(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk_json(v)


def check_structured_data(page, p):
    faq_questions = None
    for line, text in p.jsonld:
        where = f"{page} (line {line})"
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            problem(where, f"the structured data for search engines is not valid JSON ({e.msg}, at line {line + e.lineno - 1}). "
                           "This is often a missing comma or an unescaped quote mark.")
            continue
        top = data if isinstance(data, list) else [data]
        if not any(isinstance(d, dict) and "@context" in d for d in top):
            problem(where, 'the structured data is missing "@context": "https://schema.org".')
        for node in walk_json(data):
            if "@type" not in node and "@id" not in node and "@graph" not in node and "@context" not in node:
                continue
            for key in ("url", "logo", "image", "@id"):
                v = node.get(key)
                if isinstance(v, str) and urlsplit(v).hostname in SITE_HOSTS and resolve(urlsplit(v).path or "/") is None:
                    problem(where, f'the structured data mentions {v}, which does not exist in the site.')
            if node.get("@type") == "FAQPage":
                faq_questions = []
                for q in node.get("mainEntity") or []:
                    name = " ".join(str(q.get("name", "")).split())
                    answer = (q.get("acceptedAnswer") or {}).get("text", "")
                    if not name or not str(answer).strip():
                        problem(where, f'an FAQ entry in the structured data is missing its question or answer ("{name or "no question"}").')
                    faq_questions.append(name)
    if faq_questions is not None:
        shown = p.summaries
        for q in faq_questions:
            if q not in shown:
                problem(page, f'FAQ out of step: "{q}" is in the structured data for search engines but is not a question shown on the page.')
        for q in shown:
            if q not in faq_questions:
                problem(page, f'FAQ out of step: "{q}" is shown on the page but missing from the structured data for search engines.')


def check_basics(page, p):
    if not p.lang:
        problem(page, 'the <html> tag has no lang attribute (for example lang="en").')
    if not p.title:
        problem(page, "the page has no <title>.")
    if not p.meta.get("description", "").strip():
        problem(page, 'the page has no <meta name="description">. Search engines show this under the page title.')
    if "viewport" not in p.meta:
        problem(page, 'the page has no <meta name="viewport">, so it will not display properly on phones.')
    expected = SITE + url_path_for(page)
    if not p.canonical:
        problem(page, f'the page has no canonical address. Add <link rel="canonical" href="{expected}">.')
    elif p.canonical != expected:
        problem(page, f"the canonical address is {p.canonical} but this page lives at {expected}.")
    og_url = p.meta.get("og:url")
    if og_url and og_url != expected:
        problem(page, f"og:url is {og_url} but this page lives at {expected}.")
    image = p.meta.get("og:image")
    if not image:
        problem(page, "the page has no share image (og:image), so links shared on LinkedIn or WhatsApp will have no picture.")
    else:
        parts = urlsplit(image)
        if parts.hostname not in SITE_HOSTS:
            problem(page, f"the share image must be a full https://balance-lab.nl/... address, but it is {image}.")
        elif resolve(parts.path) is None:
            problem(page, f"the share image {image} does not exist in the site.")
    if not any(ANALYTICS in s for s in p.scripts_src):
        problem(page, "the Cloudflare visitor-tracking snippet is missing. Every page needs it just before </body> (see README).")


def check_site_files(parsed):
    indexable = {SITE + url_path_for(page) for page, p in parsed.items()
                 if "noindex" not in p.meta.get("robots", "").lower()}
    # sitemap.xml
    sitemap = os.path.join(ROOT, "sitemap.xml")
    if not os.path.isfile(sitemap):
        problem("sitemap.xml", "the file is missing.")
    else:
        try:
            locs = {(el.text or "").strip() for el in ET.parse(sitemap).iter() if el.tag.endswith("}loc") or el.tag == "loc"}
        except ET.ParseError as e:
            problem("sitemap.xml", f"the file is not valid XML ({e}).")
            locs = None
        if locs is not None:
            for loc in sorted(locs):
                parts = urlsplit(loc)
                if parts.hostname not in SITE_HOSTS or not loc.startswith(SITE + "/"):
                    problem("sitemap.xml", f"{loc} should start with {SITE}/.")
                elif resolve(parts.path) is None:
                    problem("sitemap.xml", f"{loc} is listed but that page does not exist.")
            for url in sorted(indexable - locs):
                problem("sitemap.xml", f"{url} is a page on the site but is not listed. Add it so search engines can find it.")
    # robots.txt
    robots = os.path.join(ROOT, "robots.txt")
    if not os.path.isfile(robots):
        problem("robots.txt", "the file is missing.")
    else:
        text = open(robots, encoding="utf-8").read()
        if f"Sitemap: {SITE}/sitemap.xml" not in text:
            problem("robots.txt", f'should contain the line "Sitemap: {SITE}/sitemap.xml".')
        if re.search(r"(?mi)^\s*Disallow:\s*/\s*$", text):
            problem("robots.txt", 'contains "Disallow: /", which hides the whole site from search engines.')
    # llms.txt
    llms = os.path.join(ROOT, "llms.txt")
    if os.path.isfile(llms):
        text = open(llms, encoding="utf-8").read()
        for n, line in enumerate(text.splitlines(), 1):
            for url in re.findall(r"\]\((https?://[^)\s]+)\)", line):
                parts = urlsplit(url)
                if parts.hostname in SITE_HOSTS and resolve(parts.path or "/") is None:
                    problem(f"llms.txt (line {n})", f"{url} is listed but that page does not exist.")
    # CNAME keeps the custom domain attached
    cname = os.path.join(ROOT, "CNAME")
    if not os.path.isfile(cname) or open(cname).read().strip() not in SITE_HOSTS:
        problem("CNAME", "the file is missing or changed. Without it the site drops off the balance-lab.nl address.")


def main():
    pages = find_pages()
    if not pages:
        problem("site", "no HTML pages found.")
    parsed = {}
    for page in pages:
        p = Page(page)
        with open(os.path.join(ROOT, page), encoding="utf-8") as f:
            text = f.read()
        if not text.lstrip().lower().startswith("<!doctype html"):
            problem(page, "the page should start with <!doctype html>.")
        p.feed(text)
        p.finish()
        parsed[page] = p
    for page, p in parsed.items():
        for line, attr, value in p.links:
            check_link(page, parsed, line, attr, value)
        check_basics(page, p)
        check_structured_data(page, p)
    check_site_files(parsed)

    if problems:
        print(f"Found {len(problems)} problem(s) to fix before merging:\n")
        for item in problems:
            print(f"  - {item}")
            # Shows the problem as a note on the pull request when run on GitHub.
            if os.environ.get("GITHUB_ACTIONS"):
                m = re.match(r"(\S+?)(?: \(line (\d+)\))?: (.*)", item)
                if m:
                    loc = f"file={m.group(1)}" + (f",line={m.group(2)}" if m.group(2) else "")
                    print(f"::error {loc}::{m.group(3)}")
        return 1
    print(f"All good. Checked {len(pages)} pages: links, HTML, search basics, structured data, sitemap, robots.txt and llms.txt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
