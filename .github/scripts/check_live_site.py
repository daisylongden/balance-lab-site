#!/usr/bin/env python3
"""Daily check: is the live site at balance-lab.nl up and healthy?

The pull request checks read the files in this repository. This one visits the
real website, the way a visitor would, and checks that:

  1. every page listed in the live sitemap loads
  2. robots.txt and llms.txt load
  3. the secure connection (the padlock in the browser) is valid and is not
     about to run out
  4. the www and http addresses still lead to the site
  5. the homepage still contains the contact form

Each address is tried up to four times over a few minutes, so a short blip
does not send an alert. Run it locally with:

    python3 .github/scripts/check_live_site.py
"""
import datetime
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

HOST = "balance-lab.nl"
SITE = f"https://{HOST}"
USER_AGENT = "balance-lab-site-watch (+https://balance-lab.nl)"
WAITS = [0, 20, 60, 120]  # seconds before each try
CERT_WARN_DAYS = 7
CONTACT_FORM_MARKER = "formsubmit.co/ajax/hello@balance-lab.nl"

problems = []


def get(url):
    """Returns (final_url, text) or (None, reason)."""
    reason = ""
    for wait in WAITS:
        time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.geturl(), resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            reason = f"the site answered with error {e.code}"
        except Exception as e:
            reason = f"could not connect ({e.__class__.__name__}: {e})"
    return None, reason


def check_loads(url, label=None):
    final, text = get(url)
    if final is None:
        problems.append(f"{label or url} does not load: {text}")
        print(f"PROBLEM  {url}")
        return None
    print(f"ok       {url}")
    return final, text


def check_certificate():
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((HOST, 443), timeout=30) as sock:
            with ctx.wrap_socket(sock, server_hostname=HOST) as tls:
                cert = tls.getpeercert()
        expires = datetime.datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), datetime.timezone.utc)
        days = (expires - datetime.datetime.now(datetime.timezone.utc)).days
        if days < CERT_WARN_DAYS:
            problems.append(f"the secure connection certificate runs out in {days} day(s), on {expires:%d %b %Y}. "
                            "GitHub Pages normally renews it by itself. Check Settings > Pages in the repository.")
            print(f"PROBLEM  certificate runs out in {days} days")
        else:
            print(f"ok       secure connection valid for another {days} days")
    except Exception as e:
        # A failed page load above already reports an outage. Only add this if pages load fine.
        if not problems:
            problems.append(f"could not check the secure connection certificate ({e.__class__.__name__}: {e}).")


def main():
    home = check_loads(SITE + "/", "The homepage")
    sitemap = check_loads(SITE + "/sitemap.xml", "sitemap.xml")
    check_loads(SITE + "/robots.txt", "robots.txt")
    check_loads(SITE + "/llms.txt", "llms.txt")

    if sitemap:
        for url in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", sitemap[1]):
            if url.rstrip("/") != SITE:
                check_loads(url)

    for other in (f"https://www.{HOST}/", f"http://{HOST}/"):
        result = check_loads(other, f"The address {other}")
        if result and not result[0].startswith(SITE + "/"):
            problems.append(f"{other} should lead to {SITE}/ but ends up at {result[0]}.")

    if home and CONTACT_FORM_MARKER not in home[1]:
        problems.append("the homepage no longer contains the contact form that sends to hello@balance-lab.nl.")

    check_certificate()

    if problems:
        print(f"\n{len(problems)} problem(s) with the live site:\n")
        for item in problems:
            print(f"  - {item}")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error::{item}")
        return 1
    print("\nThe live site is up and healthy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
