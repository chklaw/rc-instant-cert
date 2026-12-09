# RC Instant Cert Reader

Daily static page of Royal Caribbean casino instant-certificate sailings.

- `scrape.py` reads the current and next month's offer PDFs (`YYMMS.pdf`, Singapore time), keeps offer codes of 3,000 points or fewer, and keeps sailings departing from Asia, Australia or New Zealand.
- `template.html` is the page; the scraper embeds the data into it to make `index.html`.
- `.github/workflows/pages.yml` runs the scraper on Sunday and Wednesday at 8 AM Singapore time (00:00 UTC), and on manual dispatch, then deploys the page to GitHub Pages.

Run locally:

```
pip install -r requirements.txt
python scrape.py --out index.html --json data.json
```
