# Balance Lab website

Static site for [balance-lab.nl](https://balance-lab.nl), hosted on GitHub Pages from the `main` branch.

- `index.html`: landing page
- `how-we-use-ai/`: how we use AI (red lines and commitments)
- `who-we-work-with/`: the areas we work in
- `the-ops-table/`: The Ops Table, the free monthly roundtable (not in the main nav yet)
- `privacy/`: privacy notice (linked from the Ops Table sign-up form)
- `assets/`: favicon and photos
- `CNAME`: the custom domain

Brand source of truth: the Balance Lab brand kit in Figma.

## Visitor tracking

The site uses [Cloudflare Web Analytics](https://www.cloudflare.com/web-analytics/) (free). It sets no cookies and stores no personal data, so no cookie banner is needed. The snippet sits just before `</body>` on every page. Any new page needs the same snippet. Stats are in the Cloudflare dashboard under Analytics & Logs, then Web Analytics.

## Automated checks

Every pull request runs a set of checks (`.github/workflows/site-checks.yml`) and shows a green tick or a red cross before merging. They look for:

- links between our own pages, images and files that point at nothing, including "jump to section" links
- untidy HTML, such as a tag that is never closed or an id used twice
- pages missing the basics: title, description, canonical address, share image, image alt text, or the visitor-tracking snippet
- broken structured data for search engines, and FAQ questions that differ between the page and the structured data
- `sitemap.xml`, `robots.txt` and `llms.txt` falling out of step with the pages (a new page must be added to `sitemap.xml`)

Links to other websites are checked separately once a week (`.github/workflows/external-links.yml`), so another site being down never blocks a change here.

Three more things run alongside:

- **Accessibility (warning only)** (`.github/workflows/accessibility.yml`): opens each page in a browser and lists accessibility problems in the check's Summary. It never blocks merging.
- **Daily live site watch** (`.github/workflows/live-site.yml`): visits balance-lab.nl every morning and emails the repository owner if a page is down, the secure connection is about to run out, or the contact form is gone.
- **Automatic updates** (`.github/dependabot.yml`): once a month GitHub opens a small pull request if a building block used by the checks has a new version.

To run the checks yourself: `python3 .github/scripts/check_site.py`
