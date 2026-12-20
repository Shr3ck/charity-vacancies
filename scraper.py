#!/usr/bin/env python3
"""Charity vacancy scraper.

Opens each vacancies page in sites.yaml with a real (headless) Chromium,
collects the links whose text looks like a shop/store manager role, and
writes them to output/latest.json (plus a dated copy).

No AI is involved here: the output is plain structured data that the daily
Claude task reads and verifies.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import yaml
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"

# A link is kept if its text matches INCLUDE and doesn't match EXCLUDE.
INCLUDE = re.compile(
    r"(shop|store|retail|charity shop)\s*(assistant\s*|deputy\s*)?manager|"
    r"(assistant|deputy)\s*(shop|store|retail)?\s*manager",
    re.I,
)
EXCLUDE = re.compile(r"area|regional|district|head of|volunteer|warehouse", re.I)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

# Some sites label every job link "View this job" / "Find out more" and put the
# real title in a heading inside the same job card. For such links, use the
# heading of the nearest enclosing card instead of the button text.
GENERIC_LINK_TEXT = (
    r"^(view (this )?(job|vacancy|role|details)|find out more|read more|"
    r"more (info|details)|learn more|see more|details)$"
)

LINKS_JS = """(els, generic) => {
  const isGeneric = t => new RegExp(generic, 'i').test(t.trim());
  return els.map(e => {
    let text = e.innerText.trim();
    const href = e.getAttribute('href') || '';
    if (isGeneric(text)) {
      // Walk up to the nearest ancestor that has a heading. Only trust it if
      // that ancestor holds no other job's button (i.e. it's this job's card).
      let n = e.parentElement;
      for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
        const h = n.querySelector('h1,h2,h3,h4,h5,h6');
        if (!h) continue;
        const others = [...n.querySelectorAll('a')].filter(a =>
          a !== e && isGeneric(a.innerText) && (a.getAttribute('href') || '') !== href);
        if (others.length === 0) text = h.innerText.trim();
        break;
      }
    }
    return {text, href};
  });
}"""


def scrape_site(page, site):
    """Return (status, jobs) for one site. Never raises."""
    try:
        page.goto(site["url"], wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(3000)  # let JS-built job lists render
        links = page.eval_on_selector_all(
            site.get("link_selector", "a"), LINKS_JS, GENERIC_LINK_TEXT
        )
    except Exception as exc:  # timeout, DNS, blocked, etc.
        return f"error: {type(exc).__name__}", []

    if not links:
        # A real vacancies page always has links; none means blocked or layout changed.
        return "no_links_check_page", []

    jobs, seen = [], set()
    for link in links:
        text = " ".join(link["text"].split())[:200]
        if not text or not INCLUDE.search(text) or EXCLUDE.search(text):
            continue
        url = urljoin(site["url"], link["href"])
        if not url.startswith("https://") or url in seen:
            continue
        seen.add(url)
        jobs.append({"title": text, "url": url})
    return "ok", jobs


def main():
    sites = yaml.safe_load((BASE / "sites.yaml").read_text())["sites"]
    now = datetime.now(timezone.utc)
    result = {"scrapedAt": now.isoformat(timespec="seconds"), "sites": []}

    with sync_playwright() as p:
        # On Kali, Playwright's bundled browser may lack libraries; set
        # CHROMIUM_PATH=/usr/bin/chromium to use the apt-installed one instead.
        chromium_path = os.environ.get("CHROMIUM_PATH")
        browser = p.chromium.launch(executable_path=chromium_path or None)
        context = browser.new_context(user_agent=USER_AGENT, locale="en-GB")
        page = context.new_page()
        for site in sites:
            if not site.get("url"):
                continue  # placeholder still to be filled in
            status, jobs = scrape_site(page, site)
            result["sites"].append(
                {"name": site["name"], "page": site["url"], "status": status, "jobs": jobs}
            )
            print(f"{site['name']:<40} {status:<25} {len(jobs)} job(s)")
        browser.close()

    OUT.mkdir(exist_ok=True)
    text = json.dumps(result, indent=2, ensure_ascii=False)
    (OUT / "latest.json").write_text(text)
    (OUT / f"{now:%Y-%m-%d}.json").write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
