#!/usr/bin/env python3
"""Scrape Royal Caribbean casino instant-certificate sailings into a static webpage.

Usage:  python3 scrape.py [--out index.html] [--json data.json] [--today YYYY-MM-DD]

- Works out the current and next month's offer PDFs (YYMM + 'S', e.g. 2612S, 2701S)
  using Singapore time.
- Reads each main PDF, finds every offer-code link and its points requirement.
- Keeps offer codes needing MAX_POINTS or fewer, downloads each code's sailings PDF.
- Keeps sailings whose departure port is in Asia, Australia or New Zealand.
- Writes one static HTML page (data embedded) plus an optional JSON dump.
Needs: pdfplumber (pip install pdfplumber).
"""
import argparse, datetime as dt, html, io, json, re, sys, urllib.error, urllib.request
from zoneinfo import ZoneInfo

import pdfplumber

BASE = "https://www.royalcaribbean.com/content/dam/royal/resources/pdf/casino/offers/"
MAX_POINTS = 3000
TZ = ZoneInfo("Asia/Singapore")
UA = {"User-Agent": "Mozilla/5.0 (compatible; sailings-reader/1.0)"}

# Countries / territories that count as Asia, Australia or New Zealand.
# Matched against the last comma-separated part of the departure port,
# or the whole port for city-states such as "Singapore".
REGION = {
    # East Asia
    "china", "hong kong", "macau", "taiwan", "japan", "south korea", "korea", "mongolia",
    # Southeast Asia
    "singapore", "malaysia", "thailand", "vietnam", "viet nam", "philippines", "indonesia",
    "cambodia", "laos", "myanmar", "brunei", "timor-leste", "east timor",
    # South Asia
    "india", "sri lanka", "maldives", "bangladesh", "pakistan", "nepal", "bhutan",
    # Middle East / West Asia (geographically Asia)
    "united arab emirates", "uae", "qatar", "oman", "bahrain", "kuwait", "saudi arabia",
    "jordan", "israel", "turkey", "türkiye",
    # Central Asia
    "kazakhstan", "uzbekistan",
    # Oceania asked for
    "australia", "new zealand",
}

PORT, DATE = "Departure Port", "Sail Date"
COLUMNS = ["Offer Code", "Ship", "Departure Port", "Sail Date", "Itinerary",
           "Offer", "Offer Type", "Next Cruise Bonus", "Next Cruise OBC"]


def fetch(url):
    """Return bytes of a PDF, or None if it isn't published (404 / HTML page)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise
    return data if data[:5] == b"%PDF-" else None


def month_names(today):
    cur = today.replace(day=1)
    nxt = (cur + dt.timedelta(days=32)).replace(day=1)
    return [(d, d.strftime("%y%m") + "S") for d in (cur, nxt)]


def offer_codes(pdf_bytes):
    """[(code, points, url)] from the main monthly PDF."""
    out = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for pg in pdf.pages:
            words = pg.extract_words()
            pts = []  # (x_center, top, points)
            for i, w in enumerate(words[1:], 1):
                if w["text"].lower().startswith("point") and re.fullmatch(r"[\d,]+", words[i - 1]["text"]):
                    n = words[i - 1]
                    pts.append(((n["x0"] + w["x1"]) / 2, n["top"], int(n["text"].replace(",", ""))))
            for a in pg.annots or []:
                uri = a.get("uri") or ""
                m = re.search(r"/([^/]+)\.pdf$", uri)
                if not m:
                    continue
                cx = (a["x0"] + a["x1"]) / 2
                cands = [(abs(p[1] - a["bottom"]) + abs(p[0] - cx), p[2]) for p in pts if p[1] >= a["top"] - 2]
                points = min(cands)[1] if cands else None
                out.append((m.group(1), points, uri))
    return out


def tax_note(text):
    m = re.search(r"JUST PAY BETWEEN .*? IN TAXES AND FEES", text or "")
    return m.group(0).capitalize() if m else ""


# Header spellings seen in the PDFs that mean one of COLUMNS.
HEADER_ALIASES = {"next cruise bonus offer": "Offer"}  # 1,200-pt code has no bonus column


# Departure ports the PDFs spell more than one way -> one name on the page.
PORT_ALIASES = {"tokyo (yokohama), japan": "Tokyo, Japan"}


def norm_header(h):
    h = re.sub(r"\s+", " ", (h or "")).strip()
    return HEADER_ALIASES.get(h.lower(), h)


def sailings(pdf_bytes, code):
    """Rows as dicts keyed by column name. Columns differ between codes, so map by header."""
    rows, note = [], ""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for pg in pdf.pages:
            note = note or tax_note(pg.extract_text())
            for t in pg.extract_tables():
                header = None
                for r in t:
                    cells = [re.sub(r"\s+", " ", c or "").strip() for c in r]
                    if cells and cells[0] == "Offer Code":
                        header = [norm_header(c) for c in cells]
                    elif header and cells and cells[0] == code:
                        row = {h: v for h, v in zip(header, cells) if h}
                        if PORT in row:
                            row[PORT] = PORT_ALIASES.get(row[PORT].lower(), row[PORT])
                        rows.append(row)
    return rows, note


def in_region(port):
    p = port.lower().strip()
    return p in REGION or p.rsplit(",", 1)[-1].strip() in REGION


def sail_key(row):
    try:
        return dt.datetime.strptime(row.get(DATE, ""), "%B %d, %Y")
    except ValueError:
        return dt.datetime.max


def scrape(today):
    months = []
    for first, name in month_names(today):
        entry = {"name": name, "label": first.strftime("%B %Y"), "url": BASE + name + ".pdf",
                 "available": False, "tiers": []}
        main = fetch(entry["url"])
        if main:
            entry["available"] = True
            for code, points, url in offer_codes(main):
                if points is None or points > MAX_POINTS:
                    continue
                data = fetch(url)
                rows, note = sailings(data, code) if data else ([], "")
                kept = sorted((r for r in rows if in_region(r.get(PORT, ""))), key=sail_key)
                entry["tiers"].append({"code": code, "points": points, "url": url, "note": note,
                                       "total": len(rows), "rows": kept})
                print(f"{code}: {points} pts, {len(kept)}/{len(rows)} sailings kept", file=sys.stderr)
            entry["tiers"].sort(key=lambda t: t["points"])  # lowest tier first
        else:
            print(f"{name}: not published yet", file=sys.stderr)
        months.append(entry)
    # Fixed column order, plus any new column a PDF introduces; rows become lists.
    cols = list(COLUMNS)
    for m in months:
        for t in m["tiers"]:
            for r in t["rows"]:
                cols += [k for k in r if k not in cols]
    for m in months:
        for t in m["tiers"]:
            t["rows"] = [[r.get(c, "") for c in cols] for r in t["rows"]]
    return {"generated": dt.datetime.now(TZ).strftime("%d %b %Y, %H:%M SGT"),
            "columns": cols, "months": months}


def render(data, template_path):
    tpl = open(template_path, encoding="utf-8").read()
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return tpl.replace("/*__DATA__*/null", blob)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="index.html")
    ap.add_argument("--json")
    ap.add_argument("--template", default=__file__.rsplit("/", 1)[0] + "/template.html")
    ap.add_argument("--today", help="YYYY-MM-DD, defaults to today in Singapore")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.datetime.now(TZ).date()
    d = scrape(today)
    if a.json:
        json.dump(d, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(a.out, "w", encoding="utf-8").write(render(d, a.template))
    print("wrote", a.out, file=sys.stderr)
