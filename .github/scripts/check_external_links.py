#!/usr/bin/env python3
"""Weekly check: do the links to OTHER websites still work?

This is kept apart from the pull request checks on purpose. Another site being
slow or down for an hour should never block a change to ours. It runs once a
week and only reports links that are clearly gone (for example "page not
found"), after trying each one three times.

Run it locally from the repo root with:

    python3 .github/scripts/check_external_links.py
"""
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import check_site  # reuses the page reader from the main checks

# Some sites answer "page not found" to anything that does not look like a normal browser,
# so the check introduces itself the way a browser would.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9,nl;q=0.8",
}
# Answers that mean "the site is there but does not like automated visitors". Not a broken link.
FINE_ANYWAY = {401, 403, 405, 429, 999}
# Addresses that are loaded by the browser, not visited by people.
SKIP = ("https://static.cloudflareinsights.com/", "https://schema.org")


def load_skip_list():
    """Extra addresses to skip, from .github/external-links-skip.txt."""
    path = os.path.join(os.path.dirname(__file__), "..", "external-links-skip.txt")
    if not os.path.isfile(path):
        return ()
    with open(path, encoding="utf-8") as f:
        return tuple(line.strip() for line in f if line.strip() and not line.startswith("#"))


def fetch(url):
    """Returns (ok, detail)."""
    last = ""
    for attempt in range(3):
        if attempt:
            time.sleep(10 * attempt)
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return True, str(resp.status)
        except urllib.error.HTTPError as e:
            if e.code in FINE_ANYWAY:
                return True, f"{e.code} (blocks automated visitors, treated as fine)"
            last = f"the site answered with error {e.code}"
            if e.code in (404, 410):
                break  # page not found: no point retrying
        except Exception as e:  # timeouts, DNS failures and so on
            last = f"could not connect ({e.__class__.__name__}: {e})"
    return False, last


def main():
    found = {}  # url -> first place it appears
    for page in check_site.find_pages():
        p = check_site.Page(page)
        with open(os.path.join(check_site.ROOT, page), encoding="utf-8") as f:
            p.feed(f.read())
        for line, attr, value in p.links:
            value = value.strip()
            if re.match(r"https?://", value) and attr == "href":
                found.setdefault(value.split("#")[0], f"{page} (line {line})")
    llms = os.path.join(check_site.ROOT, "llms.txt")
    if os.path.isfile(llms):
        for n, text in enumerate(open(llms, encoding="utf-8").read().splitlines(), 1):
            for url in re.findall(r"\]\((https?://[^)\s]+)\)", text):
                found.setdefault(url.split("#")[0], f"llms.txt (line {n})")

    broken = []
    by_hand = load_skip_list()
    for url, where in sorted(found.items()):
        if url.startswith(SKIP):
            continue
        if by_hand and url.startswith(by_hand):
            print(f"skipped {url}  [on the skip list, check by hand]")
            continue
        ok, detail = fetch(url)
        print(f"{'ok    ' if ok else 'BROKEN'}  {url}  [{detail}]")
        if not ok:
            broken.append((url, where, detail))

    if broken:
        print(f"\n{len(broken)} link(s) need a look:\n")
        for url, where, detail in broken:
            print(f"  - {url}\n    used in {where}: {detail}")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error::{url} (used in {where}): {detail}")
        return 1
    print(f"\nAll {len(found)} links to other websites work.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
